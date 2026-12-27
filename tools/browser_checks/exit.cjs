const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { wait } = require("./cdp.cjs");

async function verify(editor, kiosk, { ready, launch, command }) {
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const sync = action => command("kiosk", action);
    let password = process.env.KIOSK_EDITOR_TEST_PASSWORD;

    async function issue() {
        await editor.send("Page.bringToFront");
        await editor.open(origin + "/admin/screens", "document.querySelector('[data-exit-issue] button')?.disabled === false");
        await editor.run(`(() => {
            const details = document.querySelector("[data-exit-issue]");
            details.open = true;
            const form = details.querySelector("form");
            form.elements.password.value = ${JSON.stringify(password)};
            form.requestSubmit();
        })()`, true);
        await ready(editor, "!!document.querySelector('[data-exit-issue] output').value || !document.querySelector('[data-exit-issue] [role=alert]').hidden");
        assert.ok(await editor.run("!document.querySelector('[data-exit-issue] [type=password]').value"));
        const code = await editor.run("document.querySelector('[data-exit-issue] output').value");
        assert.ok(/^[0-9]{4}( [0-9]{4}){3}$/.test(code));
        await editor.run("document.querySelector('[data-exit-issue]').open = false");
        await ready(editor, "!document.querySelector('[data-exit-issue] output').value");
        await sync("sync");
        await sync("sync");
        await editor.open(origin + "/admin/screens", "document.querySelector('[data-exit-issue] button')?.disabled === false");
        assert.ok(await editor.run("document.querySelector('[data-exit-issue] summary').innerText.includes('Код получен')"));
        await editor.saveImage("exit-confirmed");
        return code;
    }

    await sync("cold");
    await launch("kiosk", kiosk);
    const first = await issue();
    const replacement = randomUUID();
    await editor.open(origin + "/admin", "!!document.querySelector('[data-account-action=password]')");
    await editor.run(`(() => {
        const details = document.querySelector("[data-account-action=password]");
        details.open = true;
        const form = details.querySelector("form");
        form.elements.current_password.value = ${JSON.stringify(password)};
        form.elements.new_password.value = form.elements.confirm_password.value = ${JSON.stringify(replacement)};
        form.requestSubmit();
    })()`, true);
    await ready(editor, "location.pathname === '/admin/login' && !!document.querySelector('[name=username]')");
    assert.ok(await editor.run("fetch('/admin/posts').then(r=>new URL(r.url).pathname === '/admin/login')"));
    await kiosk.send("Page.bringToFront");
    await ready(kiosk, "kioskStory?.snapshot()?.image.state === 'loaded'");
    assert.ok(await kiosk.run("location.pathname === '/kiosk/feed'"));
    await ready(kiosk, "document.querySelector('[data-settings-panel] [data-local-exit]')?.hidden === false");
    await kiosk.run("showChrome();document.querySelector('[data-open-settings]').click()", true);
    await ready(kiosk, "document.querySelector('[data-local-exit]').getClientRects().length > 0");
    await kiosk.saveImage("feed-exit");
    await kiosk.run("document.querySelector('[data-local-exit]').click()", true);
    await wait(async () => (await sync("prompt")).requested);
    assert.deepEqual(await command("kiosk", "check", first), { outcome: "accepted" });
    await sync("sync");
    assert.deepEqual(await command("kiosk", "check", first), { outcome: "renew" });
    password = replacement;
    await editor.send("Page.bringToFront");
    await editor.open(origin + "/admin/login?renew=1", "!!document.querySelector('[name=username]')");
    await editor.run(`
        document.querySelector('[name=username]').value = "admin";
        document.querySelector('[name=password]').value = ${JSON.stringify(password)};
        document.querySelector('form').requestSubmit();
    `, true);
    await ready(editor, "location.pathname === '/admin/posts' && !!document.querySelector('.admin-events-panel')");
    const second = await issue();
    assert.ok(first !== second);
    assert.deepEqual(await sync("offline"), { error: "offline", restored: true });
    await kiosk.send("Page.bringToFront");
    const { entry } = await sync("open");
    await kiosk.send("Page.navigate", { url: entry });
    await ready(kiosk, "document.querySelector('[data-local-exit]')?.hidden === false");
    await kiosk.saveImage("offline-exit");
    await kiosk.run("document.querySelector('[data-local-exit]').click()", true);
    await wait(async () => (await sync("prompt")).requested);
    assert.equal(await kiosk.run("document.querySelectorAll('input[type=password]').length"), 0);
    assert.equal(await kiosk.run("fetch('/admin').then(r=>r.status)"), 404);
    assert.deepEqual(await command("kiosk", "check", first), { outcome: "wrong" });
    assert.deepEqual(await command("kiosk", "check", second), { outcome: "accepted" });
    assert.deepEqual(await command("kiosk", "check", second), { outcome: "renew" });
    console.log(JSON.stringify({ sessionClosed: true, playback: true, online: true, coldOffline: true, prompt: true,
        management: 404, reused: false }));
}

module.exports = { verify };
