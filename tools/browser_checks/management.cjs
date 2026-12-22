const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

async function enter() {
    const result = await fetch(process.env.KIOSK_EDITOR_ORIGIN + "/_browser-test/entry", {
        headers: { "X-Run": process.env.KIOSK_BROWSER_RUN_ID },
        signal: AbortSignal.timeout(3000),
    });
    assert.equal(result.status, 200);
    const { entry } = await result.json();
    const origin = new URL(entry).origin;
    const browser = await openTab();
    try {
        await browser.send("Page.navigate", { url: entry });
        await wait(() => browser.run("location.pathname === '/admin/login' && !!document.querySelector('[name=password]')"));
        assert.equal(await browser.run("location.origin"), origin);
        assert.equal(await browser.run("document.cookie"), "");
        const cookies = await browser.send("Network.getCookies", { urls: [origin] });
        assert.equal(cookies.cookies.length, 1);
        assert.ok(cookies.cookies[0].name.startsWith("axis_") && cookies.cookies[0].httpOnly);
        process.env.KIOSK_EDITOR_ORIGIN = origin;
    } finally {
        browser.disconnect();
    }
}

module.exports = { enter };

if (require.main === module) {
    const control = process.env.KIOSK_EDITOR_ORIGIN;
    enter().then(() => {
        if (process.argv.includes("pair")) return require("./pairing.cjs")(control);
        if (process.argv.includes("recovery")) require("./editor-recovery.cjs");
        else require("./story.cjs");
    }).catch(error => {
        console.error(error);
        process.exitCode = 1;
    });
}
