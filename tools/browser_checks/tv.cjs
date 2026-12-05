const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

async function main() {
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const tab = await openTab();
    try {
        await tab.open(origin + "/tv", "!!document.querySelector('[data-tv-image]')");
        const count = await tab.run("fetch('/api/display?screen=tv').then(r=>r.json()).then(data=>data.events.length)");
        assert.equal(count, 5);
        await wait(() => tab.run("document.querySelector('[data-tv-description]').textContent.includes('Пост с фото')"));
        await tab.saveImage("tv");
        await tab.open(origin + "/kiosk/feed", "!!document.querySelector('[data-event-card] img')");
        assert.ok(await tab.run("!!document.querySelector('[data-open-volume]')"));
        await tab.saveImage("kiosk-feed");
        console.log("TV and kiosk feed loaded the isolated playlist and rendered published media.");
    } finally { tab.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
