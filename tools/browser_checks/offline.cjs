const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

async function display(tab, mode) {
    async function command(name) {
        const response = await fetch(process.env.KIOSK_EDITOR_ORIGIN + "/" + mode + "/" + name, {
            method: "POST", headers: { Authorization: process.env.KIOSK_EDITOR_TEST_PASSWORD },
            signal: AbortSignal.timeout(6000),
        });
        assert.equal(response.status, 200);
        return response.json();
    }

    const tv = mode === "tv";
    const story = tv ? "tvStory" : "kioskStory";
    const button = tv ? "[data-tv-fullscreen]" : "[data-repeat-post]";
    const { entry } = await command("open");
    await tab.send("Page.navigate", { url: entry });
    await wait(() => tab.run(`location.pathname === '/${mode}' && document.readyState === 'complete'`));
    const origin = new URL(entry).origin;
    if (!tv) {
        await wait(() => tab.run("Boolean(document.querySelector('[data-kiosk-home] .primary-action'))"));
        await tab.run("document.querySelector('.primary-action').click()");
        await wait(() => tab.run("location.pathname === '/kiosk/feed' && document.readyState === 'complete'"));
    }
    const documentId = await tab.run("performance.timeOrigin");
    const ready = await wait(async () => {
        const state = await tab.run(`${story}?.snapshot()`);
        return state?.image.state === "loaded" && state.audio.state === "playing" && state.elapsed > 300 && state;
    });
    assert.equal(ready.audio.volume, 0.37);
    assert.equal(ready.total, 2);
    assert.equal(await tab.run("document.documentElement.lang"), "ru");
    assert.equal(await tab.run("document.querySelector('.story-frame-caption').innerText"), "Первый");
    await tab.run(`window.firstStory = ${story}; void 0`);
    const applied = async generation => {
        const receipt = await command("applied");
        return receipt.generation === generation && receipt.post === 3;
    };
    await wait(() => applied(1), 6);
    await tab.saveImage(mode + "-offline");
    await command("pages");
    await wait(() => tab.run("document.documentElement.dataset.webVersion === '1.0.0-light.17'"), 15);
    assert.equal(await tab.run("performance.timeOrigin"), documentId);
    assert.ok(await tab.run(`window.firstStory === ${story}`));
    const style = await tab.run(`getComputedStyle(document.querySelector('${button}')).borderTopLeftRadius`);
    assert.equal(style, "17px");
    if (tv) {
        assert.ok(await tab.run(`[".tv-status", "[data-tv-fullscreen]"].every(selector =>
            !document.querySelector(selector).getClientRects().length) && !!document.querySelector(".tv-system-name").innerText`));
        await tab.saveImage("tv-offline-updated");
    }
    await wait(() => applied(2), 12);
    if (!tv) {
        await tab.run("document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }))");
        assert.ok(await tab.run("playbackPaused()"));
    }
    const withdrawn = Date.now();
    await command("withdraw");
    await wait(() => tab.run(tv ? "!tvStory && !tvEvents.length && !tvEmptyState.hidden" :
        "!kioskStory && !events.length && eventCard.contains(emptyState)"), 4);
    const removed = Date.now() - withdrawn;
    const resources = await tab.run("performance.getEntriesByType('resource').map(e => e.name)");
    assert.ok(resources.every(url => new URL(url).origin === origin));
    assert.ok(resources.some(url => url.endsWith(".mp3")));
    await command("revoke");
    await wait(async () => {
        try {
            return await tab.run("location.pathname === '/disconnected' && document.body.innerText.includes('отозван')");
        } catch { return false; }
    }, 4);
    console.log(JSON.stringify({ mode, volume: ready.audio.volume, style, resources: resources.length, withdrawalMs: removed }));
}

async function run() {
    const tab = await openTab();
    try {
        await tab.send("Page.enable");
        for (const mode of ["tv", "kiosk"]) await display(tab, mode);
    } catch (error) {
        console.error(await tab.run(`JSON.stringify({ path: location.pathname.split('/')[1], title: document.title,
            state: document.readyState, version: document.documentElement.dataset.webVersion,
            failures: performance.getEntriesByType('resource').filter(e => e.responseStatus >= 400)
                .map(e => [new URL(e.name).pathname, e.responseStatus]) })`).catch(() => "unavailable"));
        throw error;
    } finally { tab.disconnect(); }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
