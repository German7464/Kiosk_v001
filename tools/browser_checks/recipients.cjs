const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");
const { enter } = require("./management.cjs");

async function main() {
    await enter();
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const browser = await openTab();
    const { run, send, open, saveImage } = browser;
    const mobile = process.argv.includes("mobile");
    const ready = expression => wait(async () => {
        try { return await run(expression); } catch { return false; }
    });
    const checkWidth = async () => assert.equal(await run("document.documentElement.scrollWidth <= innerWidth"), true);
    try {
        if (mobile) {
            await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, mobile: true, deviceScaleFactor: 1 });
        }
        await run(`
            document.querySelector('[name=username]').value = "staff";
            document.querySelector('[name=password]').value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            document.querySelector('form').requestSubmit();
        `, true);
        await ready("location.pathname === '/admin/posts' && !!document.querySelector('.admin-events-panel')");
        assert.equal(await run("document.querySelectorAll('.admin-event-card').length"), 0);
        await open(origin + "/admin/posts/create", "document.querySelector('[data-screen-count]')?.textContent === '2'");
        assert.equal(await run("document.body.innerText.includes('Служебное помещение') || !!document.querySelector('[data-shared]')"), false);
        await run("document.querySelector('[data-recipients]').scrollIntoView({block:'center'})");
        await checkWidth();
        assert.ok(await run(`(() => {
            const preview = document.querySelector('[data-editor-preview]');
            const range = document.createRange();
            range.selectNodeContents(preview);
            return range.getClientRects().length === 1;
        })()`));
        await saveImage("recipients");
        await run(`
            document.querySelector('[name=screens][value=tv]').click();
            const field = document.querySelector('[name=short_description]');
            field.value = 'Пример для ТВ';
            field.dispatchEvent(new Event('input', { bubbles: true }));
            document.querySelector('[data-editor-preview]').click();
        `);
        await ready("document.querySelector('[data-admin-preview-modal][open]')?.dataset.screen === 'tv'");
        await ready("!!document.querySelector('[data-admin-preview-modal] iframe').contentDocument?.querySelector('[data-preview-snapshot]')");
        await saveImage("tv-first-preview");
        await run(`
            document.querySelector('[data-admin-preview-modal]').close();
            document.querySelector('[name=screens][value=both]').click();
        `);
        for (const [value, expected] of [["none", "0"], ["windows", "1"], ["android", "1"], ["group-1", "2"]]) {
            await run(`(() => {
                const picker = document.querySelector('[data-screen-preset]');
                picker.value = '${value}';
                picker.dispatchEvent(new Event('change', { bubbles: true }));
            })()`);
            assert.equal(await run("document.querySelector('[data-screen-count]').textContent"), expected);
            assert.equal(await run("document.querySelector('[data-publish-button]').disabled"), expected === "0");
        }
        await run(`
            const text = document.querySelector('[name=short_description]');
            text.value = 'Закрытый показ';
            text.dispatchEvent(new Event('input', { bubbles: true }));
            document.querySelector('[data-publish-button]').click();
        `, true);
        await ready("location.pathname === '/admin/posts/6/edit' && document.querySelector('[data-screen-count]')?.textContent === '2'");
        assert.deepEqual(await run("fetch('/api/display').then(r=>r.json()).then(data=>data.events)"), []);
        await open(origin + "/admin/posts", "!!document.querySelector('.admin-event-card')");
        assert.equal(await run("document.querySelectorAll('.admin-event-card').length"), 1);
        assert.match(await run("document.querySelector('.publication-badges a').textContent"), /0 \/ 2/);
        await run("document.querySelector('.publication-badges a').click()", true);
        await ready("document.querySelectorAll('[data-screen]').length === 2");
        await checkWidth();
        await saveImage("delivery");
        assert.equal(await run("document.querySelectorAll('.screen-directory form').length"), 0);
        console.log(JSON.stringify({ mobile, group: 2, public: 0, stored: 1, pending: 2 }));
    } finally { browser.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
