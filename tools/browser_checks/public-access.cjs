const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openTab, wait } = require("./cdp.cjs");

async function main() {
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const withheld = JSON.parse(fs.readFileSync(path.join(process.env.KIOSK_BROWSER_RUN_DIR, "withheld.json")));
    const tab = await openTab();
    try {
        await tab.open(origin + "/tv", "!!document.querySelector('[data-tv-image] img')?.naturalWidth");
        await wait(() => tab.run("document.querySelector('[data-tv-description]').textContent.includes('Пост с фото')"));
        assert.deepEqual(await tab.run("tvEvents.map(item => item.id)"), [1, 5]);
        await tab.saveImage("shared-tv");
        await tab.open(origin + "/kiosk", "!!document.querySelector('[data-kiosk-home]')");
        const prompt = "!!document.querySelector('[data-open-admin], [data-kiosk-credentials], input[type=password]')";
        assert.equal(await tab.run(prompt), false);
        await tab.run("document.querySelector('.primary-action').click()", true);
        await wait(async () => {
            try { return await tab.run("!!document.querySelector('[data-event-card] img')?.naturalWidth"); }
            catch { return false; }
        });
        assert.equal(await tab.run(prompt), false);
        assert.deepEqual(await tab.run("allEvents.map(item => item.id)"), [1]);
        await tab.run("document.querySelector('[data-open-tags]').click()", true);
        await wait(() => tab.run("document.querySelector('[data-tags-modal]').open"));
        assert.deepEqual(await tab.run("Array.from(document.querySelectorAll('[data-all-tags] button'), b => b.textContent)"), ["Label 1"]);
        await tab.saveImage("shared-kiosk-tags");
        await tab.run("document.querySelector('[data-all-tags] button').click()", true);
        assert.equal(await tab.run("selectedTagId"), "1");
        const traffic = await tab.run("performance.getEntriesByType('resource').map(e => new URL(e.name).pathname)");
        assert.equal(traffic.some(url => withheld.includes(url) || url === "/api/display/diagnostics"), false);
        const denied = ["/preview", "/admin/login", "/admin/diagnostics", "/admin/posts/3/preview/tv",
            "/api/events/2", "/api/events/3", "/api/events/4", ...withheld];
        const results = await tab.run(`Promise.all(${JSON.stringify(denied)}.map(url => fetch(url).then(r => r.status)))`);
        assert.deepEqual(results, denied.map(() => 404));
        console.log(JSON.stringify({ tv: [1, 5], kiosk: [1], tag: 1, withheld: results }));
    } finally { tab.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
