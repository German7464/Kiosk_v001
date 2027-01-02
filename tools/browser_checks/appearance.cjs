const assert = require("node:assert/strict");
const { writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const mobile = process.argv.includes("mobile");
const width = mobile ? 390 : 1280;
const height = mobile ? 844 : 900;
const previewFrame = "[data-appearance-preview]";
const previewDocument = 'document.querySelector("[data-appearance-preview]").contentDocument';
const settingsUrl = "/admin/settings#system-settings";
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

async function openPreview(tab, screen, background) {
    await click(tab, `label:has([name="screen"][value="${screen}"])`, mobile);
    return wait(() => tab.run(`(() => {
        const frame = ${node(previewFrame)};
        const doc = frame.contentDocument;
        return !frame.hasAttribute("data-loading") && doc?.location.pathname.endsWith("/${screen}") &&
            doc.documentElement.style.getPropertyValue("--theme-background") === ${JSON.stringify(background)} && doc.title;
    })()`));
}

async function verifyAdminPreview(settings, admin) {
    const readAccount = win => {
        const doc = win.document;
        const text = selector => [...doc.querySelectorAll(selector)].map(node => node.textContent.trim());
        const nav = doc.querySelector(".workspace-nav");
        const account = doc.querySelector(".workspace-account");
        return {
            links: [...nav.querySelectorAll("a")].map(link => [link.textContent.trim(), link.getAttribute("href"), link.ariaCurrent]),
            account: text(".workspace-account-header h1, .workspace-account-header p, .workspace-account-header button, .workspace-account summary"),
            layout: [nav, account].map(node => {
                const box = node.getBoundingClientRect();
                return [Math.round(box.x), Math.round(box.y), Math.round(box.width)];
            }),
        };
    };
    const dimensions = await settings.run(`[${previewDocument}.defaultView.innerWidth, ${previewDocument}.defaultView.innerHeight]`);
    await setViewport(admin, ...dimensions, mobile);
    await admin.open(origin + "/admin", "!!document.querySelector('.workspace-account') && typeof applyAppearance === 'function'");
    const palette = await settings.run(`Object.fromEntries(
        Object.keys(JSON.parse(document.querySelector('[data-appearance-config]').textContent).themes[0].palette)
            .map(key => [key, document.querySelector('[data-appearance-form]').elements[key].value])
    )`);
    await admin.run(`applyAppearance({ palette: ${JSON.stringify(palette)}, standard_decor: false, dark: true })`);
    await admin.run("document.fonts.ready.then(() => true)");
    assert.deepEqual(await settings.run(`(${readAccount})(${previewDocument}.defaultView)`),
        await admin.run(`(${readAccount})(window)`));

    await settings.send("Page.bringToFront");
    const controls = [".workspace-account-header button", '[data-account-action="username"] summary',
        '[data-account-action="password"] summary', '.workspace-nav a[href="/admin/posts"]'];
    for (const selector of controls) {
        const point = await settings.run(`(() => {
            const frame = ${node(previewFrame)};
            const doc = frame.contentDocument;
            const target = doc.querySelector(${JSON.stringify(selector)});
            frame.scrollIntoView({block: "center"});
            target.scrollIntoView({block: "center"});
            target.focus();
            if (doc.activeElement === target) throw new Error("An admin preview control accepted focus");
            const outer = frame.getBoundingClientRect();
            const box = target.getBoundingClientRect();
            const scale = outer.width / frame.clientWidth;
            return { x: outer.x + (box.x + box.width / 2) * scale, y: outer.y + (box.y + box.height / 2) * scale };
        })()`);
        await settings.send("Input.dispatchMouseEvent", { type: "mousePressed", button: "left", clickCount: 1, ...point });
        await settings.send("Input.dispatchMouseEvent", { type: "mouseReleased", button: "left", clickCount: 1, ...point });
    }
    await settings.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    await settings.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    assert.equal(await settings.run(`location.pathname + location.hash === "${settingsUrl}" &&
        ${previewDocument}.location.pathname.endsWith("/admin") &&
        !${previewDocument}.querySelector("details[open], .form-error") &&
        !${previewDocument}.activeElement.closest(".admin-workspace")`), true);
    assert.equal(await settings.run("fetch('/admin', { redirect: 'manual' }).then(response => response.status)"), 200);
    await settings.run(`${node(previewFrame)}.scrollIntoView({block: "center"})`);
    await snapshot(settings, "custom-admin-preview");
}

async function verifyDisplayPreviews(settings) {
    const request = async (path, fields, photo) => {
        const headers = { "X-CSRF-Token": document.querySelector("meta[name=csrf-token]").content };
        const body = new FormData();
        for (const [key, value] of Object.entries(fields)) body.set(key, value);
        if (photo) {
            const canvas = document.createElement("canvas");
            canvas.width = 480;
            canvas.height = 270;
            const context = canvas.getContext("2d");
            context.fillStyle = "#316d9a";
            context.fillRect(0, 0, canvas.width, canvas.height);
            context.fillStyle = "white";
            context.font = "32px sans-serif";
            context.fillText(photo, 55, 140);
            body.set("media", await new Promise(resolve => canvas.toBlob(resolve)), "preview-photo.png");
        }
        const response = await fetch(path, { method: "POST", headers, body });
        if (!response.ok) throw new Error(path + ": " + response.status + " " + await response.text());
        return response.headers.get("Content-Type").startsWith("application/json") ? response.json() : null;
    };
    const submit = (path, fields = {}, photo = null) =>
        settings.run(`(${request})(${JSON.stringify(path)}, ${JSON.stringify(fields)}, ${JSON.stringify(photo)})`);
    const deletePaths = await settings.run(`fetch("/admin/posts").then(response => response.text()).then(html =>
        [...new DOMParser().parseFromString(html, "text/html").querySelectorAll('form[action$="/delete"]')]
            .map(form => form.getAttribute("action")))`);
    assert.ok(deletePaths.length);
    for (const path of deletePaths) await submit(path);

    async function add(text, screens, publish = true) {
        const state = {
            mode: "post", screens, text, sort: 0, tags: [], audio: null,
            frames: [{ source: "upload", rotation: 0, crop: [0, 0, 1000, 1000], duration: 5000, caption: "" }],
        };
        const draft = await submit("/admin/posts/0/draft", { state: JSON.stringify(state), target: "photo" }, text);
        if (publish) {
            const result = await submit("/admin/posts/0/publish", { revision: draft.revision });
            return result.url.split("/").slice(0, -1).join("/");
        }
    }

    const evidence = {};
    async function expect(name, kiosk, tv, broken = false) {
        evidence[name] = {};
        for (const [screen, expected] of [["kiosk", kiosk], ["tv", tv]]) {
            await openPreview(settings, screen, "#fbfcff");
            const visible = await wait(() => settings.run(`(() => {
                const doc = ${previewDocument};
                const card = doc.querySelector("${screen === "tv" ? "[data-tv-card]" : "[data-event-card]"}");
                const empty = doc.querySelector("${screen === "tv" ? "[data-tv-empty-state]:not([hidden])" : "[data-empty-state]"}");
                const posts = JSON.parse(doc.querySelector("[data-preview-snapshot]").dataset.previewSnapshot).events;
                const photo = card.querySelector(".photo-front:not([hidden])");
                const placeholder = card.querySelector(".story-placeholder:not([hidden])");
                const caption = doc.querySelector("${screen === "tv" ? "[data-tv-description]" : "[data-feed-copy]:not([hidden]) [data-feed-text]"}");
                const status = doc.querySelector("[data-tv-post-status]:not([hidden])")?.textContent || "";
                const details = { ids: posts.map(post => post.id), caption: caption?.textContent || "", status };
                if (!posts.length && empty && !status && !photo) {
                    if (doc.querySelector(".post-feed-tools:not([hidden])")) throw new Error("Empty preview has display tools");
                    return { ...details, empty: empty.innerText };
                }
                if (${broken} ? placeholder && placeholder.getClientRects().length : photo?.complete && photo.naturalWidth) {
                    return { ...details, photo: photo?.getAttribute("src"), placeholder: Boolean(${broken} && placeholder) };
                }
            })()`));
            evidence[name][screen] = visible;
            assert.ok(visible.ids.every(id => id > 0) && !visible.status.includes("ID 0"), JSON.stringify(visible));
            if (expected) {
                assert.equal(visible.caption, expected);
                assert.equal(visible.placeholder, broken);
                assert.ok(broken || visible.photo.startsWith("/static/uploads/"), JSON.stringify(visible));
            } else {
                assert.deepEqual(visible.ids, []);
                assert.match(visible.empty, /нет опубликованных постов/);
                assert.doesNotMatch(visible.empty, /сбросьте фильтр/);
            }
            if (name === "empty" || name === "both") {
                await settings.run(`${node(previewFrame)}.scrollIntoView({block: "center"})`);
                await snapshot(settings, `classic-${screen}-${name}`);
            }
        }
    }

    await expect("empty", null, null);
    const onlyTv = await add("TV only", "tv");
    await expect("tv-only", null, "TV only");
    await submit(onlyTv + "/toggle");
    const onlyFeed = await add("Feed only", "kiosk");
    await expect("feed-only", "Feed only", null);
    await submit(onlyFeed + "/toggle");
    const both = await add("Both screens", "both");
    await add("Private draft", "both", false);
    await expect("both", "Both screens", "Both screens");
    assert.equal(evidence.both.kiosk.ids.length, 1);
    assert.deepEqual(evidence.both.kiosk.ids, evidence.both.tv.ids);
    await settings.send("Network.enable");
    await settings.send("Network.setCacheDisabled", { cacheDisabled: true });
    await settings.send("Network.setBlockedURLs", { urls: [origin + "/static/uploads/*"] });
    await expect("missing-photo", "Both screens", "Both screens", true);
    await settings.send("Network.setBlockedURLs", { urls: [] });
    await settings.send("Network.setCacheDisabled", { cacheDisabled: false });
    await submit(both + "/toggle");
    await expect("last-post-hidden", null, null);
    return evidence;
}

async function main() {
    const settings = await openTab();
    const home = await openTab({ newTab: true });
    const feed = await openTab({ newTab: true });
    const tv = await openTab({ newTab: true });
    const admin = await openTab({ newTab: true });
    const urls = { home: "/kiosk", kiosk: "/kiosk/feed", tv: "/tv", admin: "/admin" };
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
        await settings.open(origin + settingsUrl, settingsReady);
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
        assert.equal(await currentId(), "screen_axis");
        assert.equal(initial.appearance.palette.background, "#0a142d");
        assert.match(await home.run("document.title"), /^SCREEN AXIS/);
        assert.match(await home.run(`document.querySelector('link[rel="icon"]').href`), /\/screen-axis\.ico$/);
        await field(settings, "[data-appearance-select]", "dark", "change");
        assert.equal(await rootColor(settings), "#0a142d");
        await click(settings, "[data-appearance-apply]", mobile);
        await done("Тема применена");
        await Promise.all([home, feed, tv].map(tab => waitTheme(tab, "#0b111c")));
        const after = await Promise.all([observeAudio(feed), observeAudio(tv)]);
        for (let index = 0; index < before.length; index += 1) {
            const previous = before[index];
            const current = after[index];
            assert.equal(current.instances, 1);
            assert.equal(current.pauses, previous.pauses);
            assert.equal(current.paused, false);
            assert.ok(current.position > previous.position, JSON.stringify({ before, after }));
            const previousFrame = parseInt(previous.frame, 10);
            const currentFrame = parseInt(current.frame, 10);
            assert.ok(currentFrame >= previousFrame);
            if (currentFrame === previousFrame) assert.equal(current.photo, previous.photo);
            else {
                assert.equal(currentFrame, 2);
                assert.ok(current.position >= 67, JSON.stringify({ before, after }));
                assert.notEqual(current.photo, previous.photo);
            }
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
        const previewAudio = { volume: 37, muted: false };
        await settings.run(`localStorage.setItem("kiosk.postSound", JSON.stringify(${JSON.stringify(previewAudio)}))`);
        await field(settings, '[name="background"]', "#172135");
        await openPreview(settings, "panel", "#172135");
        assert.deepEqual(await settings.run(`(() => {
            const doc = ${previewDocument};
            const surface = doc.querySelector(".content-surface");
            const style = doc.defaultView.getComputedStyle(surface);
            return [surface.closest(".admin-workspace").inert, style.getPropertyValue("--paper").trim(),
                style.getPropertyValue("--bg").trim(), style.fontFamily.includes("Verdana")];
        })()`), [true, "#1c2940", "#172135", true]);
        for (const screen of Object.keys(urls)) {
            samples[screen] = await openPreview(settings, screen, "#172135");
            if (screen === "kiosk" || screen === "tv") {
                assert.equal(await settings.run(`JSON.parse(${previewDocument}.querySelector("[data-preview-snapshot]").dataset.previewSnapshot)
                    .events.every(event => event.story_audio === undefined)`), true);
            }
        }
        await verifyAdminPreview(settings, admin);
        assert.deepEqual(await settings.run('JSON.parse(localStorage.getItem("kiosk.postSound"))'), previewAudio);
        assert.deepEqual(await server(), beforeSave);
        const sampleContrast = await settings.run(`(() => {
            const doc = ${previewDocument};
            const style = selector => doc.defaultView.getComputedStyle(doc.querySelector(selector));
            return {
                text: style(".workspace-account").color, panel: style(".workspace-account").backgroundColor,
                activeMark: style(".workspace-nav a[aria-current]").boxShadow,
                font: style(".workspace-account-header button").fontFamily,
            };
        })()`);
        assert.equal(sampleContrast.text, "rgb(239, 243, 252)");
        assert.equal(sampleContrast.panel, "rgb(28, 41, 64)");
        assert.match(sampleContrast.activeMark, /rgb\(146, 232, 220\)/);
        assert.match(sampleContrast.font, /Verdana/i);
        await field(settings, '[name="background"]', "#13111f");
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
        await settings.send("Page.reload");
        await wait(() => settings.run(`${settingsReady} && !document.querySelector('[data-appearance-status]').textContent`));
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
        const displays = await verifyDisplayPreviews(settings);
        writeFileSync(join(process.env.KIOSK_BROWSER_RUN_DIR, "appearance.json"),
            JSON.stringify({ mobile, samples, sampleContrast, displays, audioBefore: before, audioAfter: after, restored: true }, null, 2));
    } finally {
        for (const tab of [settings, home, feed, tv, admin]) tab.disconnect();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
