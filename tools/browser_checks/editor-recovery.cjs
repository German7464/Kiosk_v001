const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const password = process.env.KIOSK_EDITOR_TEST_PASSWORD;
const caption = "Recovered draft · Снимок · Grüße";

async function main() {
    const { send, run, open, disconnect } = await openTab();
    const click = selector => run(`document.querySelector(${JSON.stringify(selector)}).click()`, true);
    const network = offline => send("Network.emulateNetworkConditions", {
        offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
    });
    const display = () => run("fetch('/api/display?screen=tv').then(response => response.json())");
    const retryReady = () => run("document.querySelector('[data-editor-retry]:not([hidden]):enabled') !== null");
    try {
        await send("Network.enable");
        await open(origin + "/admin/login", "!!document.querySelector('[name=password]')");
        await run(`document.querySelector('[name=username]').value = 'admin';
            document.querySelector('[name=password]').value = ${JSON.stringify(password)};
            document.querySelector('form').requestSubmit()`);
        const destination = process.env.KIOSK_BROWSER_FIXTURE === "management" ? "/admin/posts" : "/admin";
        await wait(() => run("location.pathname === " + JSON.stringify(destination)));
        await open(origin + "/admin/posts/create", "!!document.querySelector('[data-story-editor]')");
        const before = await display();
        await network(true);
        await run(`(async () => {
            const canvas = document.createElement('canvas');
            canvas.getContext('2d').fillRect(0, 0, 120, 80);
            const image = await new Promise(resolve => canvas.toBlob(resolve));
            const files = new DataTransfer();
            files.items.add(new File([image], 'recovery.png', { type: 'image/png' }));
            const text = document.querySelector('[name=short_description]');
            text.value = ${JSON.stringify(caption)};
            text.dispatchEvent(new Event('input', { bubbles: true }));
            const picker = document.querySelector('[data-photo-picker]');
            picker.files = files.files;
            picker.dispatchEvent(new Event('change'));
        })()`);
        await wait(retryReady);
        await network(false);
        await send("Page.reload");
        await wait(() => run("!!document.querySelector('[data-recovery-items] button:enabled')"));
        assert.equal(await run("document.querySelector('[name=short_description]').value"), "");
        await run(`{
            const request = window.fetch;
            sessionStorage.setItem("publishCount", "0");
            window.uploadChecked = false;
            window.fetch = async (url, options) => {
                if (url.endsWith('/publish')) {
                    sessionStorage.publishCount = Number(sessionStorage.publishCount) + 1;
                    sessionStorage.publishOperation = options.body.get('operation');
                }
                const response = await request(url, options);
                if (url.endsWith('/publish') && response.ok) {
                    throw new TypeError('Simulated lost publication reply');
                }
                if (url.includes('/result/')) {
                    if (url.endsWith('/' + sessionStorage.publishOperation)) sessionStorage.verified = response.status;
                    else window.uploadChecked = true;
                }
                return response;
            };
        }`);
        await click("[data-recovery-items] button");
        await wait(() => run("!document.querySelector('[data-recovery-items] button')"));
        assert.equal(await run("document.querySelector('[name=short_description]').value"), caption);
        const photoReady = `document.querySelector('[data-selected-photo]').naturalWidth > 0 &&
            !document.querySelector('[data-publish-button]').disabled`;
        if (!await run(photoReady)) {
            await wait(retryReady);
            await run("window.uploadChecked = false");
            await click("[data-editor-retry]");
            await wait(() => run(`window.uploadChecked || (${photoReady})`));
            if (await retryReady()) await click("[data-editor-retry]");
        }
        await wait(() => run(photoReady));
        assert.deepEqual(await display(), before);
        await click("[data-publish-button]");
        await wait(retryReady);
        assert.ok(await run("document.querySelector('[data-publish-button]').disabled"));
        const applied = await display();
        assert.equal(applied.content_version, before.content_version + 1);
        const matches = applied.events.filter(event => event.short_description === caption);
        assert.equal(matches.length, 1);
        assert.ok(matches[0].image_tv);
        await click("[data-editor-retry]");
        await wait(() => run(`location.pathname === '/admin/posts/${matches[0].id}/edit' &&
            !!document.querySelector('[data-story-editor]')`));
        assert.equal(await run("sessionStorage.verified"), "200");
        assert.equal(await run("sessionStorage.publishCount"), "1");
        assert.deepEqual(await display(), applied);
        console.log("Recovered offline text and file after reload, verified one publication after a lost reply.");
    } finally {
        disconnect();
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
