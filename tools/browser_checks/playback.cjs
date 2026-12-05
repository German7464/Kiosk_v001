const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

async function main() {
    const mode = process.argv[2] || "repeat";
    const route = mode.endsWith("-kiosk") ? "/kiosk/feed" : "/tv";
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const screen = route === "/tv" ? "tv" : "kiosk";
    const post = (await (await fetch(origin + "/api/display?screen=" + screen)).json()).events.find(event => event.id === 3);
    const total = post.story_slides.reduce((sum, frame) => sum + frame.duration_ms, 0);
    const clip = post.story_audio_clip;
    const tab = await openTab();
    try {
        await tab.send("Page.enable");
        await tab.send("Page.addScriptToEvaluateOnNewDocument", { source: `
            window.results = { frames:[], events:[] };
            const oldPause = HTMLMediaElement.prototype.pause;
            HTMLMediaElement.prototype.pause = function (...args) {
                if (window.results.media === this && !this.paused)
                    window.results.events.push(["pause", performance.now(), this.currentTime]);
                return oldPause.apply(this,args);
            };
            const oldPlay = HTMLMediaElement.prototype.play;
            HTMLMediaElement.prototype.play = function (...args) {
                if (window.results.media !== this) {
                    window.results.media = this;
                    window.results.events.push(["request", performance.now(), this.currentTime]);
                    for (const event of ["playing","seeked"])
                        this.addEventListener(event, () => window.results.events.push([event, performance.now(), this.currentTime]));
                }
                return oldPlay.apply(this,args);
            };
            setInterval(() => {
                const frame = [...document.querySelectorAll(".story-progress-fill")]
                    .filter(bar => bar.style.transform === "scaleX(1)").length;
                if (frame && frame > (window.results.frames.at(-1)?.[0] || 0))
                    window.results.frames.push([frame, performance.now()]);
            }, 20);
        ` });
        await tab.open(origin + route, "window.results?.frames.length > 0");
        const result = await wait(() => tab.run(`window.results.frames.length && performance.now()-window.results.frames[0][1] > ${total + 500} &&
            {frames:window.results.frames,events:window.results.events}`), 60);
        const t0 = result.frames[0][1];
        const first = result.events.find(event => event[0] === "request");
        const stopped = result.events.find(event => event[0] === "pause");
        const next = result.frames.find(([frame]) => frame === 2);
        const audible = clip.loop ? total : Math.min(total, clip.end - clip.start);
        assert.ok(first && stopped && next, JSON.stringify(result));
        assert.ok(Math.abs(first[2] - 70) < .15, JSON.stringify(result));
        assert.ok(Math.abs(next[1] - t0 - post.story_slides[0].duration_ms) < 280, JSON.stringify(result));
        assert.ok(Math.abs(stopped[1] - t0 - audible) < 280, JSON.stringify(result));
        assert.equal(result.frames.length, post.story_slides.length);
        if (clip.loop) {
            assert.ok(result.events.some(event => event[0] === "seeked" &&
                Math.abs(event[1] - t0 - 30000) < 280 && Math.abs(event[2] - 70) < .3), JSON.stringify(result));
        }
        console.log(JSON.stringify({ screen, duration: total, soundEnded: Math.round(stopped[1]-t0),
            frameChange: Math.round(next[1]-t0), repeated: clip.loop }));
    } finally { tab.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
