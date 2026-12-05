const assert = require("node:assert/strict");
const { writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const mobile = process.argv.includes("mobile");
const width = mobile ? 390 : 1280;
const height = mobile ? 844 : 900;
const trackAudio = `
    window.testAudio = [];
    window.testPauses = 0;
    const playAudio = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function (...args) {
        if (!window.testAudio.includes(this)) window.testAudio.push(this);
        return playAudio.apply(this, args);
    };
    const pauseAudio = HTMLMediaElement.prototype.pause;
    HTMLMediaElement.prototype.pause = function (...args) {
        if (window.testAudio.includes(this) && !this.paused) window.testPauses += 1;
        return pauseAudio.apply(this, args);
    };
`;

async function setViewport(tab, screenWidth, screenHeight, touch = false) {
    await tab.send("Emulation.setDeviceMetricsOverride",
        { width: screenWidth, height: screenHeight, deviceScaleFactor: 1, mobile: touch });
    if (touch) await tab.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 2 });
}

function node(selector) {
    return "document.querySelector(" + JSON.stringify(selector) + ")";
}

async function field(tab, selector, value, event = "input") {
    await tab.run(`(() => {
        const element = ${node(selector)};
        element.value = ${JSON.stringify(value)};
        element.dispatchEvent(new Event(${JSON.stringify(event)}, { bubbles: true }));
    })()`);
}

async function click(tab, selector, touch = false) {
    if (!touch) return tab.run(`${node(selector)}.click()`, true);
    await tab.send("Page.bringToFront");
    const point = await tab.run(`(() => {
        const element = ${node(selector)};
        element.scrollIntoView({block: "center"});
        const rect = element.getBoundingClientRect();
        return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
    })()`);
    await tab.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [point] });
    await tab.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
}

async function snapshot(tab, name) {
    await tab.send("Page.bringToFront");
    await tab.run(`Promise.all([document.fonts.ready, ...[...document.images].filter(image => !image.hidden && image.currentSrc)
        .map(image => image.decode().catch(() => {}))]).then(() => new Promise(resolve => setTimeout(resolve, 450)))`);
    await tab.saveImage(name);
}

async function observeAudio(tab) {
    return tab.run(`window.testAudio[0] && ({
        instances: window.testAudio.length, pauses: window.testPauses,
        position: window.testAudio[0].currentTime, paused: window.testAudio[0].paused,
        frame: document.querySelector('.story-position')?.textContent || (typeof slide === "number" ? slide : null),
        photo: document.querySelector('.story-progress')?.parentElement.querySelector('.photo-front:not([hidden])')?.src,
        ready: window.testAudio[0].readyState
    })`);
}

async function main() {
    const settings = await openTab();
    const home = await openTab({ newTab: true });
    const feed = await openTab({ newTab: true });
    const tv = await openTab({ newTab: true });
    const urls = { home: "/kiosk", kiosk: "/kiosk/feed", tv: "/tv", admin: "/admin/settings" };
    const settingsReady = "document.querySelector('[data-appearance-form]')?.hidden === false";
    const attr = "--theme-background";
    const rootColor = (tab, css = attr) => tab.run(`document.documentElement.style.getPropertyValue(${JSON.stringify(css)})`);
    const server = () => settings.run("fetch('/api/version').then(response => response.json())");
    const status = () => settings.run(`${node("[data-appearance-status]")}.textContent`);
    const done = prefix => wait(async () => (await status()).startsWith(prefix));
    const currentId = () => settings.run(`${node("[data-appearance-select]")}.value`);
    const cssColor = (tab, selector, property) => tab.run(`getComputedStyle(${node(selector)})[${JSON.stringify(property)}]`);
    const waitTheme = (tab, color) => wait(async () => await rootColor(tab) === color, 35);
    try {
        await setViewport(settings, width, height, mobile);
        await Promise.all([home, feed, tv].map(tab => setViewport(tab, 1280, 900)));
        await settings.open(origin + "/admin/login", "!!document.querySelector('[name=password]')");
        await settings.run(`(() => {
            document.querySelector('[name=username]').value = 'admin';
            const password = document.querySelector('[name=password]');
            password.value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            password.form.submit();
        })()`, true);
        await wait(() => settings.run("location.pathname === '/admin'"));
        await settings.open(origin + urls.admin, settingsReady);
        for (const [tab, route] of [[feed, urls.kiosk], [tv, urls.tv]]) {
            await tab.send("Page.enable");
            await tab.send("Page.addScriptToEvaluateOnNewDocument", { source: trackAudio });
            await tab.send("Page.bringToFront");
            await tab.open(origin + route, "window.testAudio?.[0]?.currentTime > 9 && !window.testAudio[0].paused");
            await wait(async () => (await observeAudio(tab))?.photo);
        }
        await home.open(origin + urls.home, "!!document.querySelector('.primary-action')");
        const before = await Promise.all([observeAudio(feed), observeAudio(tv)]);
        assert.ok(before.every(audio => audio.position > 9 && audio.ready >= 2 && !audio.paused));
        const initial = await server();
        await field(settings, "[data-appearance-select]", "dark", "change");
        assert.equal(await rootColor(settings), "#fbfcff");
        await click(settings, "[data-appearance-apply]", mobile);
        await done("Тема применена");
        await Promise.all([home, feed, tv].map(tab => waitTheme(tab, "#0b111c")));
        const after = await Promise.all([observeAudio(feed), observeAudio(tv)]);
        for (let index = 0; index < before.length; index += 1) {
            assert.equal(after[index].instances, 1);
            assert.equal(after[index].pauses, before[index].pauses);
            assert.equal(after[index].paused, false);
            assert.ok(after[index].position > before[index].position, JSON.stringify({ before, after }));
            assert.equal(after[index].frame, before[index].frame);
            assert.equal(after[index].photo, before[index].photo);
        }
        assert.equal((await server()).content_version, initial.content_version + 1);
        await snapshot(home, "dark-home");
        await feed.run("showChrome()");
        await snapshot(feed, "dark-feed");
        await snapshot(tv, "dark-tv");
        await settings.run("window.scrollTo(0,0)");
        await snapshot(settings, mobile ? "mobile-dark-editor" : "dark-admin");

        await click(settings, "[data-appearance-copy]", mobile);
        await field(settings, '[name="name"]', "Северное сияние");
        await field(settings, '[name="accent"]', "#92e8dc");
        await field(settings, '[name="button"]', "#92e8dc");
        await field(settings, '[name="background"]', "#13111f");
        await field(settings, '[name="font"]', "verdana");
        const beforeSave = await server();
        await field(settings, '[name="text"]', "#1c2940");
        await click(settings, "[data-appearance-save]", mobile);
        await done("Тема сохранена");
        assert.match(await status(), /Проверьте на предпросмотре.*Основной текст/);
        assert.equal(await settings.run(`${node('[name="text"]')}.value`), "#1c2940");
        assert.deepEqual(await server(), beforeSave);
        await field(settings, '[name="text"]', "#eff3fc");
        await click(settings, "[data-appearance-save]", mobile);
        await done("Тема сохранена");
        const custom = await currentId();
        assert.equal(custom.length, 32);
        assert.equal(await rootColor(tv), "#0b111c");
        assert.equal(await rootColor(settings), "#0b111c");

        const samples = {};
        for (const screen of Object.keys(urls)) {
            await click(settings, `label:has([name="screen"][value="${screen}"])`, mobile);
            samples[screen] = await wait(() => settings.run(`(() => {
                const frame = document.querySelector("[data-appearance-preview]");
                const doc = frame.contentDocument;
                return doc?.location.pathname.endsWith("/${screen}") &&
                    doc.documentElement.style.getPropertyValue("--theme-background") === "#13111f" && doc.title;
            })()`));
        }
        const sampleContrast = await settings.run(`(() => {
            const doc = document.querySelector("[data-appearance-preview]").contentDocument;
            const style = selector => doc.defaultView.getComputedStyle(doc.querySelector(selector));
            const focus = doc.querySelector(".admin-form input");
            focus.focus();
            return {
                text: style(".admin-panel").color, panel: style(".admin-panel").backgroundColor,
                button: style(".admin-actions button").color, buttonBackground: style(".admin-actions button").backgroundImage,
                error: style(".form-error").color, errorBackground: style(".form-error").backgroundColor,
                border: style(".admin-form input").borderColor, focus: style(".admin-form input").outlineColor
            };
        })()`);
        assert.equal(sampleContrast.text, "rgb(239, 243, 252)");
        assert.equal(sampleContrast.panel, "rgb(28, 41, 64)");
        assert.equal(sampleContrast.button, "rgb(16, 23, 40)");
        assert.match(sampleContrast.buttonBackground, /rgb\(146, 232, 220\)/);
        assert.equal(sampleContrast.error, "rgb(153, 27, 27)");
        assert.equal(sampleContrast.focus, "rgb(240, 202, 130)");
        for (const selector of ["[data-appearance-save]", "[data-appearance-apply]"]) {
            assert.ok(await settings.run(`${node(selector)}.getBoundingClientRect().height >= 44`));
        }
        await click(settings, "[data-appearance-apply]", mobile);
        await done("Тема применена");
        await Promise.all([home, feed, tv].map(tab => waitTheme(tab, "#13111f")));
        assert.equal(await cssColor(tv, ".tv-card-content", "backgroundColor"), "rgb(28, 41, 64)");
        assert.equal(await cssColor(feed, ".post-feed-version", "color"), "rgb(239, 243, 252)");
        await snapshot(home, "custom-home");
        await feed.run("showChrome()");
        await snapshot(feed, "custom-feed");
        await snapshot(tv, "custom-tv");
        await click(settings, 'label:has([name="screen"][value="home"])', mobile);
        await wait(() => settings.run(`!!document.querySelector("[data-appearance-preview]").contentDocument?.querySelector(".kiosk-home")`));
        await settings.run("window.scrollTo(0,0)");
        await snapshot(settings, mobile ? "mobile-custom-editor" : "custom-admin");
        if (mobile) {
            assert.equal(await settings.run("document.documentElement.scrollWidth <= innerWidth"), true);
            await settings.run(`${node('input[name="accent"]')}.scrollIntoView({block:"center"})`);
            await snapshot(settings, "mobile-palette");
        }

        const applied = await server();
        await field(settings, '[name="name"]', "Временное имя");
        await field(settings, '[name="background"]', "#111a27");
        await click(settings, "[data-appearance-cancel]", mobile);
        assert.equal(await settings.run(`${node('[name="name"]')}.value`), "Северное сияние");
        assert.equal(await settings.run(`${node('[name="background"]')}.value`), "#13111f");
        await field(settings, '[name="name"]', "Северное сияние · сохранено");
        await field(settings, '[name="background"]', "#111a27");
        await click(settings, "[data-appearance-save]", mobile);
        await done("Тема сохранена");
        assert.deepEqual(await server(), applied);
        await settings.open(origin + urls.admin, settingsReady);
        assert.equal(await currentId(), custom);
        assert.equal(await settings.run(`${node('[name="background"]')}.value`), "#111a27");
        assert.equal(await rootColor(settings), "#13111f");
        await click(settings, "[data-appearance-reset]", mobile);
        await done("Тема применена");
        assert.equal((await server()).appearance.standard_decor, true);
        await field(settings, "[data-appearance-select]", custom, "change");
        await click(settings, "[data-appearance-apply]", mobile);
        await done("Тема применена");
        assert.equal((await server()).appearance.palette.background, "#111a27");
        await settings.run("window.confirm = () => true");
        await click(settings, "[data-appearance-delete]", mobile);
        await done("Тема удалена");
        assert.equal((await server()).appearance.standard_decor, true);
        assert.equal(await currentId(), "classic");
        await Promise.all([home, feed, tv].map(tab => waitTheme(tab, "#fbfcff")));
        writeFileSync(join(process.env.KIOSK_BROWSER_RUN_DIR, "appearance.json"),
            JSON.stringify({ mobile, samples, sampleContrast, audioBefore: before, audioAfter: after, restored: true }, null, 2));
    } finally {
        for (const tab of [settings, home, feed, tv]) tab.disconnect();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
