const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

module.exports = async function pair(control) {
    const { run, send, disconnect, saveImage } = await openTab();
    const mobile = process.argv.includes("mobile");
    const ready = expression => wait(async () => {
        try { return await run(expression); } catch { return false; }
    });
    const request = async (mode, action) => {
        const result = await fetch(control + "/_browser-test/pair/" + mode + "/" + action, {
            method: "POST",
            headers: { "X-Run": process.env.KIOSK_BROWSER_RUN_ID },
            signal: AbortSignal.timeout(6000),
        });
        assert.equal(result.status, 200);
        return result.json();
    };
    const width = async () => assert.equal(await run("document.documentElement.scrollWidth <= innerWidth"), true);
    try {
        if (mobile) {
            await send("Emulation.setDeviceMetricsOverride", { width: 360, height: 800, mobile: true, deviceScaleFactor: 1 });
        }
        await run(`
            document.querySelector('[name=username]').value = "admin";
            document.querySelector('[name=password]').value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            document.querySelector('form').requestSubmit();
        `, true);
        await ready("location.pathname === '/admin/posts' && !!document.querySelector('[href=\"/admin/screens\"]')");
        await run("document.querySelector('[href=\"/admin/screens\"]').click()", true);
        for (const mode of ["tv", "kiosk"]) {
            const ticket = await request(mode, "begin");
            await ready("!!document.querySelector('[href=\"/admin/screens/pair\"]')");
            await run("document.querySelector('[href=\"/admin/screens/pair\"]').click()", true);
            await ready("!!document.querySelector('[name=qr]')");
            await width();
            if (mode === "tv") {
                await ready("!!window.AxisPassword");
                await saveImage("pair");
                assert.equal(await run("document.querySelector('[name=code]').type"), "password");
                for (const type of ["text", "password"]) {
                    await run("document.querySelector('[data-password-toggle]').click()");
                    assert.equal(await run("document.querySelector('[name=code]').type"), type);
                }
                await run("document.querySelector('[name=code]').value = " + JSON.stringify(ticket.code));
            } else {
                await run(`(() => {
                    const input = document.querySelector('[name=qr]');
                    const transfer = new DataTransfer();
                    const bytes = Uint8Array.from(atob(${JSON.stringify(ticket.photo)}), value => value.charCodeAt(0));
                    transfer.items.add(new File([bytes], "screen.jpg", {type:"image/jpeg"}));
                    input.files = transfer.files;
                })()`);
            }
            await run("document.querySelector('[name=code]').form.requestSubmit()", true);
            await ready("!!document.querySelector('[name=review]')");
            await width();
            assert.ok(await run("document.querySelector('.workspace-form strong').innerText.replaceAll(' ', '').endsWith(" +
                                 JSON.stringify(ticket.verification) + ")"));
            const options = { name: "Display " + mode, mode, language: "de", volume: 39 };
            await run(`(() => {
                const form = document.querySelector('[name=review]').form;
                for (const [key, value] of Object.entries(${JSON.stringify(options)})) form.elements[key].value = value;
                if (form.checkValidity()) throw new Error("Missing check");
                form.elements.match.click();
                form.requestSubmit();
            })()`, true);
            await ready(`location.pathname === '/admin/screens' && document.body.innerText.includes('Display ${mode}')`);
            assert.deepEqual(await request(mode, "confirm"), options);
        }
        await width();
        await saveImage("approved");
        console.log(JSON.stringify({ mobile, typed: 1, photo: 1, approved: 2 }));
    } finally { disconnect(); }
};
