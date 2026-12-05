const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab } = require("./cdp.cjs");

async function main() {
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const runId = process.env.KIOSK_BROWSER_RUN_ID;
    const tab = await openTab();
    try {
        await tab.open(origin + "/_browser-test/ready", "document.body.textContent.length > 0");
        const identity = await tab.run(`fetch("/_browser-test/ready").then(response => response.json())`);
        assert.equal(identity.run_id, runId);
        await tab.open(origin + "/tv", "!!document.querySelector('[data-display-screen=tv]')");
        const mode = process.argv[2];
        if (mode === "fail") throw new Error("Intentional browser test failure");
        if (mode === "hold") await sleep(600000);
        console.log("Verified the assigned test server and TV page.");
    } finally { tab.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
