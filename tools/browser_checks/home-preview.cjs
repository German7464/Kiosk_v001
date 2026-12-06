const assert = require("node:assert/strict");
const { writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const directory = process.env.KIOSK_BROWSER_RUN_DIR;
const baseline = process.argv.includes("baseline");
const settled = async win => {
    await win.document.fonts.ready;
    await new Promise(resolve => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
    await Promise.all(win.document.getAnimations().filter(animation =>
        Number.isFinite(animation.effect?.getComputedTiming().endTime)).map(animation => animation.finished.catch(() => {})));
};
const measure = win => {
    const doc = win.document;
    const box = selector => {
        const bounds = doc.querySelector(selector).getBoundingClientRect();
        return [bounds.x, bounds.y, bounds.width, bounds.height].map(value => Math.round(value * 10) / 10);
    };
    return {
        viewport: [win.innerWidth, win.innerHeight],
        scrollHeight: doc.documentElement.scrollHeight,
        brand: box(".kiosk-brand"),
        title: box("#kiosk-title"),
        description: box(".kiosk-description"),
        action: box(".primary-action"),
        styles: [...doc.styleSheets].some(sheet => sheet.href?.endsWith("kiosk_home_responsive.css")),
    };
};

async function main() {
    const settings = await openTab();
    const home = await openTab({ newTab: true });
    const iframe = "document.querySelector('[data-appearance-preview]')";
    try {
        await settings.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false });
        await settings.open(origin + "/admin/login", "!!document.querySelector('#password')");
        await settings.run(`(() => {
            const form = document.querySelector('.admin-auth form');
            form.elements.username.value = 'admin';
            form.elements.password.value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            form.requestSubmit();
        })()`, true);
        await wait(() => settings.run("location.pathname === '/admin'"));
        await settings.open(origin + "/admin/settings", `!!${iframe}?.contentDocument?.querySelector('#kiosk-title')`);
        const results = [];
        for (const [width, height] of [[360, 640], [720, 340], [570, 430], [1050, 725]]) {
            const name = `${baseline ? "before" : "after"}-${width}x${height}`;
            await settings.run(`(() => {
                const frame = ${iframe};
                Object.assign(frame.style, {boxSizing: 'content-box', width: '${width}px', height: '${height}px'});
                frame.closest('.appearance-workspace').style.gridTemplateColumns = ${JSON.stringify(width > 590 ? 'minmax(0, 1fr)' : '')};
                frame.scrollIntoView({block: 'center', inline: 'nearest'});
            })()`);
            await settings.send("Page.bringToFront");
            const sample = await settings.run(`(${settled})(${iframe}.contentWindow).then(() => (${measure})(${iframe}.contentWindow))`);
            await settings.saveImage(name + "-preview");
            await home.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
            await home.open(origin + "/kiosk", "document.readyState === 'complete'");
            await home.send("Page.bringToFront");
            const live = await home.run(`(${settled})(window).then(() => (${measure})(window))`);
            await home.saveImage(name + "-live");
            assert.deepEqual(sample.viewport, live.viewport);
            assert.deepEqual(live.viewport, [width, height]);
            if (!baseline) {
                assert.deepEqual(sample, live, name);
                assert.ok(live.action[1] + live.action[3] <= height, name);
                assert.equal(live.scrollHeight, height, name);
            }
            results.push({ name, sample, live });
        }
        if (!baseline) {
            const saved = await settings.run(`fetch('/admin/settings', {
                method: 'POST', body: new URLSearchParams({
                    csrf_token: document.querySelector('meta[name=csrf-token]').content,
                    site_title: 'Kiosk_v001', interface_language: 'ru',
                    kiosk_heading: 'ДлинноеНазвание'.repeat(16),
                    kiosk_description: 'Длинное пользовательское описание системы. '.repeat(60),
                }),
            }).then(response => response.ok)`);
            assert.ok(saved);
            await settings.open(origin + "/admin/settings", `!!${iframe}?.contentDocument?.querySelector('#kiosk-title')`);
            await settings.run(`Object.assign(${iframe}.style, {boxSizing:'content-box', width:'360px', height:'640px'})`);
            await home.send("Emulation.setDeviceMetricsOverride", { width: 360, height: 640, deviceScaleFactor: 1, mobile: false });
            await home.open(origin + "/kiosk", "document.readyState === 'complete'");
            const readLong = async (tab, windowName) => {
                await tab.send("Page.bringToFront");
                return tab.run(`(${settled})(${windowName}).then(() => {
                    const win = ${windowName};
                    const doc = win.document;
                    doc.querySelector('.primary-action').scrollIntoView({block:'center'});
                    return { ...(${measure})(win), scrollWidth: doc.documentElement.scrollWidth };
                })`);
            };
            const sample = await readLong(settings, `${iframe}.contentWindow`);
            const live = await readLong(home, "window");
            assert.deepEqual(sample, live);
            assert.ok(live.scrollHeight > 640 && live.scrollWidth <= 360);
            assert.ok(live.action[1] >= 0 && live.action[1] + live.action[3] <= 640);
            results.push({ name: "long-360x640", sample, live });
        }
        writeFileSync(join(directory, "home-layout.json"), JSON.stringify(results, null, 2));
    } finally {
        settings.disconnect();
        home.disconnect();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
