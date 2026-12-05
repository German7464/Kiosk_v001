const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

async function main() {
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const password = process.env.KIOSK_EDITOR_TEST_PASSWORD;
    const tab = await openTab();
    try {
        await tab.send("Page.navigate", { url: origin + "/admin/posts/1/edit" });
        await wait(() => tab.run("!!document.querySelector('[name=password]')"));
        await tab.run(`document.querySelector('[name=username]').value='admin';
            document.querySelector('[name=password]').value=${JSON.stringify(password)};document.querySelector('form').requestSubmit()`);
        await wait(() => tab.run("location.pathname === '/admin/posts/1/edit' && !document.querySelector('[data-frame-settings]').hidden"));
        await tab.run("document.querySelector('[data-edit-crop]').click()", true);
        await wait(() => tab.run("!!document.querySelector('.cropper-container') && document.querySelector('[data-crop-dialog]').open"));
        await tab.run("document.querySelector('[data-crop-rotate]').click()");
        await tab.run("document.querySelector('[data-crop-dialog] button[value=apply]').click()");
        await wait(() => tab.run("!document.querySelector('[data-crop-dialog]').open && /Черновик сохран[её]н/.test(document.querySelector('[data-editor-status]').textContent)"));
        await tab.send("Page.reload");
        const rotation = await wait(() => tab.run(`(() => {
            const form = document.querySelector('[data-story-editor]');
            return form && JSON.parse(form.dataset.state).frames[0].rotation;
        })()`));
        assert.equal(rotation, 90);
        await tab.saveImage("photo-editor");
        console.log("Photo crop dialog, rotation, draft and reload passed.");
    } finally { tab.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
