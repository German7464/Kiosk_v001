const assert = require("node:assert/strict");
const { writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const directory = process.env.KIOSK_BROWSER_RUN_DIR;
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
        scrollWidth: doc.documentElement.scrollWidth,
        scrollHeight: doc.documentElement.scrollHeight,
        brand: box(".kiosk-brand"),
        logo: box(".system-icon-image"),
        name: box(".system-name"),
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
        await settings.open(origin + "/admin/login", "!!document.querySelector('#password')");
        await settings.run(`(() => {
            const form = document.querySelector('.admin-auth form');
            form.elements.username.value = 'admin';
            form.elements.password.value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            form.requestSubmit();
        })()`, true);
        await wait(() => settings.run("location.pathname === '/admin'"));
        const results = [];
        const settingsUrl = origin + "/admin/settings#system-settings";
        const ready = `!!${iframe}?.contentDocument?.querySelector('#kiosk-title')`;
        for (const [width, height, mobile] of [[1440, 900, false], [390, 844, true], [720, 340, false], [570, 430, false]]) {
            const name = `home-${width}x${height}`;
            const metrics = { width, height, deviceScaleFactor: 1, mobile };
            await settings.send("Emulation.setDeviceMetricsOverride", metrics);
            await settings.send("Emulation.setTouchEmulationEnabled", { enabled: mobile });
            await settings.open(settingsUrl, ready);
            await settings.send("Page.bringToFront");
            const { sample, frameBox } = await settings.run(`(${settled})(${iframe}.contentWindow).then(() => {
                const frame = ${iframe};
                const rect = frame.getBoundingClientRect();
                const viewport = frame.parentElement;
                frame.closest('.appearance-preview').scrollIntoView({block: '${height <= 430 ? "end" : "start"}'});
                return {
                    sample: (${measure})(frame.contentWindow),
                    frameBox: { width: rect.width, height: rect.height, capacity: viewport.clientWidth,
                        settingsWidth: document.documentElement.scrollWidth, hostWidth: innerWidth },
                };
            })`);
            await settings.saveImage(name + "-preview");
            await home.send("Emulation.setDeviceMetricsOverride", metrics);
            await home.open(origin + "/kiosk", "document.readyState === 'complete'");
            await home.send("Page.bringToFront");
            const live = await home.run(`(${settled})(window).then(() => (${measure})(window))`);
            await home.saveImage(name + "-live");
            assert.deepEqual(sample.viewport, live.viewport);
            assert.deepEqual(live.viewport, [width, height]);
            assert.deepEqual(sample, live, name);
            assert.ok(Math.abs(frameBox.width - frameBox.capacity) < 1, name);
            assert.ok(Math.abs(frameBox.height - frameBox.width * height / width) < 1, name);
            assert.ok(frameBox.settingsWidth <= frameBox.hostWidth, name);
            assert.ok(live.scrollWidth <= width, name);
            assert.ok(live.logo[1] >= 0 && live.action[1] + live.action[3] <= height, name);
            results.push({ name, frameBox, sample, live });
        }
        {
            const saved = await settings.run(`fetch('/admin/settings', {
                method: 'POST', body: new URLSearchParams({
                    csrf_token: document.querySelector('meta[name=csrf-token]').content,
                    site_title: 'Kiosk_v001', interface_language: 'ru',
                    kiosk_heading: 'ДлинноеНазвание'.repeat(16),
                    kiosk_description: 'Длинное пользовательское описание системы. '.repeat(60),
                }),
            }).then(response => response.ok)`);
            assert.ok(saved);
            await settings.send("Emulation.setDeviceMetricsOverride", { width: 360, height: 640, deviceScaleFactor: 1, mobile: true });
            await settings.send("Page.reload");
            await wait(() => settings.run(`${iframe}?.contentDocument?.querySelector('#kiosk-title')?.textContent.includes('ДлинноеНазвание')`));
            await home.send("Emulation.setDeviceMetricsOverride", { width: 360, height: 640, deviceScaleFactor: 1, mobile: true });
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
