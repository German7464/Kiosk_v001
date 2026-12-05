const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("./cdp.cjs");

const mode = process.argv[2] || "cycle";
assert.ok(["cycle", "repeat", "once", "delay", "caption", "transition", "compare"].includes(mode), `Unknown TV cycle mode: ${mode}`);
const origin = process.env.KIOSK_EDITOR_ORIGIN;
const directory = process.env.KIOSK_BROWSER_RUN_DIR;
const override = path.join(directory, "legacy-story-player.js");

function digest(body) {
    return crypto.createHash("sha256").update(body).digest("hex");
}

async function servedPlayer() {
    const response = await fetch(origin + "/static/js/story_player.js", { cache: "no-store" });
    assert.equal(response.status, 200);
    return digest(Buffer.from(await response.arrayBuffer()));
}

async function observe(tab) {
    await tab.send("Page.enable");
    await tab.send("Page.addScriptToEvaluateOnNewDocument", { source: `
        window.cycleSamples = [];
        let media;
        const nativePlay = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function (...args) {
            media = this;
            return nativePlay.apply(this, args);
        };
        setInterval(() => {
            const post = document.querySelector("[data-tv-post-status]")?.textContent.match(/ID (\\d+)/);
            if (!post) return;
            const frame = document.querySelector(".story-position")?.textContent.split("/")[0];
            window.cycleSamples.push({
                time: performance.now(), post: Number(post[1]), frame: Number(frame || 0),
                audio: media?.currentTime ?? null, paused: media?.paused ?? true, ready: Boolean(media && media.readyState >= 2 && !media.seeking),
                retainsSource: Boolean(media?.hasAttribute("src")),
            });
        }, 25);
    ` });
    await tab.open(origin + "/tv", "window.cycleSamples.some(sample => sample.post === 3 && sample.frame === 1)");
}

function entries(samples, frame) {
    return samples.filter((row, index) => row.post === 3 && row.frame === frame &&
        (samples[index - 1]?.post !== 3 || samples[index - 1]?.frame !== frame));
}

async function collect(tab, frameMarker, count, tail, timeout = 40) {
    return wait(async () => {
        const samples = await tab.run("window.cycleSamples");
        const markers = entries(samples, frameMarker);
        if (markers.length >= count && samples.at(-1).time >= markers[count - 1].time + tail) return samples;
        return null;
    }, timeout);
}

function range(samples, originTime, from, until) {
    return samples.filter(row => row.time - originTime >= from && row.time - originTime <= until);
}

function closeTo(value, expected, tolerance, label) {
    assert.ok(Math.abs(value - expected) < tolerance, `${label}: expected ${expected}, observed ${value}`);
}

function assertStart(samples, time, offset) {
    const heard = range(samples, time, Math.max(0, offset - 130), offset + 1150)
        .find(row => row.post === 3 && row.frame === 1 && row.ready && !row.paused);
    assert.ok(heard, "Expected real playback on the first frame");
    closeTo(heard.audio, 8.5 + Math.max(0, heard.time - time - offset) / 1000, .35, "Audio at cycle start");
    if (offset > 0) {
        const leadIn = range(samples, time, 150, offset - 160);
        assert.ok(leadIn.length > 10 && leadIn.every(row => row.paused), "The configured delay must be silent");
        closeTo(heard.time - time, offset, 400, "Audio delay");
    }
    return { position: Number(heard.audio.toFixed(3)), afterMs: Math.round(heard.time - time) };
}

function assertBounds(samples, finish) {
    const playing = samples.filter(row => row.post === 3 && row.ready && !row.paused);
    assert.ok(playing.length > 12);
    assert.ok(playing.every(row => row.audio >= 8.47 && row.audio <= finish + .22), "Playing audio escaped the excerpt");
}

function assertSilent(samples, time, from, until) {
    const silent = range(samples, time, from, until);
    assert.ok(silent.length >= 5 && silent.every(row => row.paused), "Expected silence after the excerpt");
}

function assertRegularCycle(samples, count = 3) {
    const first = entries(samples, 1);
    const second = entries(samples, 2);
    assert.ok(first.length >= count + 1 && second.length >= count);
    assertBounds(samples, 18.5);
    const initialAudio = assertStart(samples, first[0].time, 0);
    const starts = [];
    for (let index = 0; index < count; index++) {
        const time = first[index].time;
        closeTo(first[index + 1].time - time, 10000, 380, "Full cycle");
        closeTo(second[index].time - time, 5000, 360, "Second photo");
        if (index > 0) starts.push(assertStart(samples, time, 0));
        const before = range(samples, time, 4400, 4950).find(row => row.ready && !row.paused);
        const after = range(samples, time, 5050, 5600).find(row => row.ready && !row.paused);
        assert.ok(before && after, "Audio must continue across the second photo");
        closeTo(after.audio - before.audio, (after.time - before.time) / 1000, .28, "Audio continuity");
    }
    starts.push(assertStart(samples, first[count].time, 0));
    return { fullCycles: count, initialAudio, restartedAudio: starts,
        frames: [...first, ...second].sort((a, b) => a.time - b.time).map(row => [row.frame, Math.round(row.time - first[0].time)]) };
}

async function compare(legacyPath) {
    if (!legacyPath) throw new Error("Provide the original legacy story_player.js as the second case argument.");
    const currentHash = await servedPlayer();
    const legacy = fs.readFileSync(legacyPath);
    const legacyHash = digest(legacy);
    assert.notEqual(currentHash, legacyHash);
    fs.writeFileSync(override, legacy, { flag: "wx" });
    const oldTab = await openTab();
    let freshTab;
    try {
        assert.equal(await servedPlayer(), legacyHash);
        await observe(oldTab);
        const before = await collect(oldTab, 1, 2, 1050, 24);
        const starts = entries(before, 1);
        assertStart(before, starts[0].time, 0);
        const oldAfterRestart = range(before, starts[1].time, 650, 1050).at(-1);
        assert.ok(oldAfterRestart?.paused, "Expected the old package to keep the expired audio paused");
        closeTo(oldAfterRestart.audio, 18.5, .25, "Expired audio in the old package");
        fs.renameSync(override, path.join(directory, "verified-legacy-player.js"));
        assert.equal(await servedPlayer(), currentHash);
        const stale = await collect(oldTab, 1, 3, 1050, 24);
        const staleAfterRestart = range(stale, entries(stale, 1)[2].time, 650, 1050).at(-1);
        assert.ok(staleAfterRestart?.paused, "Open tab must retain the loaded player");
        closeTo(staleAfterRestart.audio, 18.5, .25, "Expired audio in the open tab");

        freshTab = await openTab({ newTab: true });
        await freshTab.send("Page.bringToFront");
        await Promise.race([oldTab.send("Page.close").catch(() => {}), sleep(500)]);
        oldTab.disconnect();
        await observe(freshTab);
        const samples = await collect(freshTab, 1, 4, 850);
        return { legacyHash, currentHash, oldAfterRestart, staleAfterRestart, reopened: assertRegularCycle(samples) };
    } finally {
        oldTab.disconnect();
        freshTab?.disconnect();
    }
}

async function runCase() {
    const tab = await openTab();
    try {
        await observe(tab);
        if (mode === "cycle") return assertRegularCycle(await collect(tab, 1, 4, 850));
        if (mode === "transition") {
            const transition = await wait(() => tab.run("window.cycleSamples.find(row => row.post === 1 && row.paused && !row.retainsSource)"), 16);
            const samples = await tab.run("window.cycleSamples");
            const [first] = entries(samples, 1);
            closeTo(transition.time - first.time, 10000, 400, "Post transition");
            assertStart(samples, first.time, 0);
            return { post: transition.post, previousAudioStopped: true, sourceReleased: true };
        }
        const samples = await collect(tab, 1, 2, mode === "delay" ? 2800 : 850);
        const [first, next] = entries(samples, 1).map(row => row.time);
        const second = entries(samples, 2)[0].time;
        closeTo(second - first, 5000, 360, "Second photo");
        assertBounds(samples, mode === "repeat" || mode === "once" ? 11.5 : 18.5);
        if (mode === "caption") {
            closeTo(next - first, 5000 + 32 * 60000 / 130, 450, "Caption and story clocks");
            assertSilent(samples, first, 10400, next - first - 550);
            assert.ok(range(samples, first, 10400, next - first - 550).every(row => row.frame === 2));
            return { holdMs: Math.round(next - first - 10000), restartedAudio: assertStart(samples, next, 0) };
        }
        closeTo(next - first, 10000, 380, "Full cycle");
        if (mode === "once") assertSilent(samples, first, 3500, 9750);
        if (mode === "repeat") {
            for (const boundary of [3000, 6000, 9000]) {
                const before = range(samples, first, boundary - 360, boundary - 170).find(row => row.ready && !row.paused);
                const after = range(samples, first, boundary + 180, boundary + 570).find(row => row.ready && !row.paused);
                assert.ok(before?.audio > 10.8 && after?.audio < 9.35, "The same short excerpt must repeat");
            }
        }
        const offset = mode === "delay" ? 2000 : 0;
        return { initialAudio: assertStart(samples, first, offset), restartedAudio: assertStart(samples, next, offset) };
    } finally { tab.disconnect(); }
}

async function main() {
    const result = mode === "compare" ? await compare(process.argv[3]) : await runCase();
    const report = { mode, ...result };
    fs.writeFileSync(path.join(directory, "tv-cycles.json"), JSON.stringify(report, null, 2) + "\n");
    console.log(JSON.stringify(report));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
