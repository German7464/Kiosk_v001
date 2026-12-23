const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const directory = process.env.KIOSK_BROWSER_RUN_DIR;
const baseline = "1.0.0-light.15";
const next = "1.0.0-light.16";
const broken = "1.0.0-light.17";
const marker = version => path.join(directory, "controls-" + version.split(".").at(-1));

function observeDisplay() {
    const probe = window.pagesProbe = { polls: [], failures: [], switches: [] };
    const fetchResource = window.fetch;
    window.fetch = async (...args) => {
        const response = await fetchResource(...args);
        if (new URL(response.url).pathname === "/api/version" && response.ok) {
            const { web_version, content_version } = await response.clone().json();
            probe.polls.push({ web_version, content_version, at: performance.now() });
        }
        return response;
    };
    window.addEventListener("display-pages-failed", event => probe.failures.push(event.detail.version));
    window.addEventListener("keydown", () => { probe.keyTime = performance.now(); }, true);
    window.addEventListener("DOMContentLoaded", () => {
        const tv = Boolean(document.querySelector("[data-tv-card]"));
        const control = document.querySelector(tv ? "[data-tv-fullscreen]" : "[data-repeat-post]");
        const root = document.documentElement;
        const player = () => tv ? tvStory : kioskStory;
        const currentPost = () => tv ? tvPlayback?.id : events[currentEventIndex]?.id;
        probe.read = () => {
            const frame = player()?.snapshot();
            if (!frame) return null;
            return {
                at: performance.now(), post: currentPost(), version: root.dataset.webVersion,
                radius: getComputedStyle(control).borderTopLeftRadius,
                samePlayer: probe.original === player(), ...frame,
            };
        };
        probe.capture = () => {
            const frame = probe.read();
            const image = document.querySelector(tv ? "[data-tv-image] .photo-front" : "[data-event-card] .photo-front");
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = 16;
            canvas.getContext("2d").drawImage(image, 0, 0, 16, 16);
            const palette = Array.from(root.style).filter(name => name.startsWith("--theme-")).sort()
                .map(name => [name, getComputedStyle(root).getPropertyValue(name).trim()]);
            const caption = document.querySelector(".story-frame-caption");
            return {
                post: frame.post, slide: frame.slide, total: frame.total,
                duration: Math.round(frame.elapsed + frame.remaining), caption: caption?.innerText,
                image: [image.naturalWidth, image.naturalHeight, canvas.toDataURL()],
                audio: [frame.audio.duration, frame.audio.volume], palette,
                font: root.dataset.themeFont, background: root.dataset.themeBackground, radius: frame.radius,
            };
        };
        new MutationObserver(() => probe.switches.push(probe.read()))
            .observe(root, { attributes: true, attributeFilter: ["data-web-version"] });
    });
}

async function openDisplay(tab, name, saved) {
    const route = saved ? `/web/${baseline}/ru/${name}.html` : name === "tv" ? "/tv" : "/kiosk/feed";
    await tab.send("Network.setBlockedURLs", { urls: saved
        ? [origin + "/tv", origin + "/kiosk*", origin + "/api/display*", origin + "/api/version*"] : [] });
    await tab.open(origin + route, "window.pagesProbe.read?.()?.post === 3");
    const documentId = await tab.run("performance.timeOrigin");
    await tab.run("pagesProbe.original = " + (name === "tv" ? "tvStory" : "kioskStory") + "; void 0");
    assert.equal(await tab.run("document.documentElement.hasAttribute('data-portable-display')"), saved);
    if (name === "tv") {
        assert.deepEqual(await tab.run(`[".tv-status", "[data-tv-fullscreen]", ".tv-system-name"].map(selector =>
            !!document.querySelector(selector).getClientRects().length)`), [!saved, !saved, true]);
        assert.ok(await tab.run("document.querySelector('.tv-system-name').innerText.trim()"));
    }
    if (saved) {
        assert.ok(await tab.run(`performance.getEntriesByType('resource').some(entry =>
            entry.name.includes('/api/saved-display?screen=${name === "tv" ? "tv" : "kiosk"}'))`));
        assert.ok(await tab.run(`[...document.querySelectorAll('script[src],link[rel=stylesheet]')].every(node =>
            new URL(node.src || node.href).pathname.startsWith('/web/${baseline}/'))`));
    }
    const frames = [];
    for (const slide of [1, 2]) {
        const observed = await wait(async () => {
            const state = await tab.run("pagesProbe.read()");
            return state?.slide === slide && state.elapsed >= 350 && state.image.state === "loaded" &&
                state.audio?.state === "playing" && state;
        }, 8);
        assert.equal(observed.version, baseline);
        const expected = 8.5 + (slide - 1) * 5 + observed.elapsed / 1000;
        assert.ok(Math.abs(observed.audio.currentTime - expected) < .6, JSON.stringify(observed));
        const frame = await tab.run("pagesProbe.capture()");
        assert.equal(frame.post, 3);
        assert.equal(frame.slide, slide);
        assert.equal(frame.total, 2);
        assert.equal(frame.duration, 5000);
        assert.equal(frame.caption, slide === 1 ? "Первый" : "Второй");
        assert.ok(frame.palette.length >= 12);
        frames.push(frame);
        if (slide === 1) {
            if (name === "feed") await tab.run("showChrome()");
            await tab.saveImage(name + (saved ? "-saved" : "-before"));
        }
    }
    assert.notDeepEqual(frames[0].image, frames[1].image);
    return { frames, documentId };
}

async function changePages(tab, name, initial) {
    const tv = name === "tv";
    if (!tv) {
        await tab.run(`showChrome();
            document.querySelector('[data-repeat-post]').click();
            document.querySelector('[data-open-settings]').click()`);
        assert.ok(await tab.run("controlsOpen() && repeatingPostId === 3"));
    }
    fs.writeFileSync(marker(next), "", { flag: "wx" });
    if (!tv) {
        await wait(() => tab.run(`!!document.querySelector('link[data-display-controls][href*="/${next}/"]')?.sheet &&
            pagesProbe.polls.some(poll => poll.web_version === '${next}' && performance.now() - poll.at >= 5500)`), 24);
        assert.ok(await tab.run(`controlsOpen() && pagesProbe.read().version === '${baseline}'`));
        for (const type of ["keyDown", "keyUp"]) {
            await tab.send("Input.dispatchKeyEvent", { type, key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
        }
        assert.equal(await tab.run("controlsOpen()"), false);
    }
    const applied = await wait(() => tab.run(`pagesProbe.switches.find(item => item.version === '${next}')`), 35);
    assert.ok(applied.samePlayer && applied.post === 3);
    assert.notEqual(applied.radius, initial.frames[0].radius);
    assert.equal(applied.radius, tv ? "50%" : "12px");
    if (tv) {
        assert.ok(applied.slide === 1 && applied.elapsed < 650, JSON.stringify(applied));
    } else {
        assert.ok(applied.at - await tab.run("pagesProbe.keyTime") >= 4400);
        assert.ok(await tab.run("repeatingPostId === 3"));
        await tab.run("showChrome()");
    }
    await tab.saveImage(name + "-after");
    const playing = await wait(async () => {
        const frame = await tab.run("pagesProbe.read()");
        return frame.audio.state === "playing" && frame.elapsed > 300 && frame;
    }, 6);
    assert.ok(playing.samePlayer && playing.post === 3 && playing.version === next);
    assert.equal(playing.audio.volume, initial.frames[0].audio[1]);
    if (!tv) {
        await tab.send("Network.setBlockedURLs", { urls: [origin + "/web/" + broken + "/static/css/display_controls.css"] });
        await tab.run(`window.addEventListener("error", event => {
            if (event.target.href?.includes("/${broken}/")) pagesProbe.blocked = true;
        }, true)`);
    }
    fs.writeFileSync(marker(broken), "", { flag: "wx" });
    await wait(() => tab.run(`pagesProbe.failures.includes('${broken}')`), 35);
    if (!tv) assert.equal(await tab.run("pagesProbe.blocked"), true);
    const recovered = await tab.run("pagesProbe.read()");
    assert.equal(recovered.version, next);
    assert.equal(recovered.radius, applied.radius);
    assert.ok(recovered.samePlayer && recovered.post === 3);
    if (!tv) await tab.run("showChrome()");
    await tab.saveImage(name + "-failed-switch");
    assert.equal(await tab.run("performance.timeOrigin"), initial.documentId);
    const polls = await tab.run("pagesProbe.polls");
    assert.equal(new Set(polls.map(item => item.content_version)).size, 1);
    assert.ok(polls.some(item => item.web_version === next));
    return { applied, polls, failures: await tab.run("pagesProbe.failures") };
}

async function exerciseTransitions(tab) {
    const editor = await openTab({ newTab: true });
    const draft = "Сохранить после пробуждения · Draft";
    async function toggle(post) {
        const result = await editor.run(`fetch('/admin/posts/${post}/toggle', {
            method: 'POST', headers: { 'X-CSRF-Token': document.querySelector('meta[name=csrf-token]').content }
        }).then(response => [response.status, new URL(response.url).pathname])`);
        assert.deepEqual(result, [200, "/admin/posts"]);
    }
    try {
        await editor.send("Page.bringToFront");
        await editor.send("Network.enable");
        await editor.open(origin + "/admin/login", "!!document.querySelector('[name=password]')");
        await editor.run(`document.querySelector('[name=username]').value = 'admin';
            document.querySelector('[name=password]').value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            document.querySelector('form').requestSubmit()`);
        await wait(() => editor.run("location.pathname === '/admin'"));
        await editor.open(origin + "/admin/posts/create", "document.readyState === 'complete' && !!publicationForm");
        await editor.send("Network.setBlockedURLs", { urls: [origin + "/admin/posts/0/draft"] });
        const editorOpened = await editor.run(`{
            const text = document.querySelector('[name=short_description]');
            text.value = ${JSON.stringify(draft)};
            text.dispatchEvent(new Event('input', { bubbles: true }));
            performance.timeOrigin;
        }`);
        await wait(() => editor.run("!document.querySelector('[data-editor-retry]').hidden"));
        await toggle(1);
        await tab.send("Page.bringToFront");
        await tab.open(origin + "/tv", "tvEvents.length === 2 && tvPlayback.id === 3");
        const opened = await tab.run(`{
            const root = document.documentElement;
            const state = reason => ({
                reason, version: root.dataset.webVersion, count: tvEvents.length,
                post: tvPlayback?.id, at: performance.now(), hidden: document.hidden,
                radius: getComputedStyle(tvFullscreenButton).borderTopLeftRadius,
            });
            window.transitions = [state("opened")];
            for (const reason of ["freeze", "resume"]) {
                document.addEventListener(reason, () => transitions.push(state(reason)));
            }
            new MutationObserver(() => transitions.push(state("version")))
                .observe(root, { attributes: true, attributeFilter: ["data-web-version"] });
            new MutationObserver(() => transitions.push(state("post")))
                .observe(tvPostStatus, { childList: true });
            performance.timeOrigin;
        }`);
        await editor.send("Page.bringToFront");
        await wait(() => tab.run("document.hidden"));
        await tab.send("Page.setWebLifecycleState", { state: "frozen" });
        fs.writeFileSync(marker(next), "", { flag: "wx" });
        await sleep(11000);
        await tab.send("Page.setWebLifecycleState", { state: "active" });
        await tab.send("Page.bringToFront");
        await wait(() => tab.run(`document.documentElement.dataset.webVersion === '${next}'`), 36);
        const trace = await tab.run("transitions");
        const change = trace.findIndex(item => item.reason === "version");
        assert.deepEqual(trace.filter(item => ["freeze", "resume"].includes(item.reason)).map(item => item.reason),
            ["freeze", "resume"]);
        assert.ok(change > 0 && !trace[change].hidden && trace[change].count === 2);
        assert.equal(trace[change].radius, "50%");
        assert.ok(trace.some(item => item.reason === "post" && item.post === trace[change].post &&
            Math.abs(item.at - trace[change].at) < 100));
        await tab.saveImage("tv-awake");
        await toggle(1);
        await toggle(3);
        await wait(() => tab.run("!tvEvents.length && !tvEmptyState.hidden && tvCard.hidden"), 32);
        assert.match(await tab.run("tvEmptyState.innerText"), /Пока нет опубликованных постов/);
        fs.unlinkSync(marker(next));
        await wait(() => tab.run(`document.documentElement.dataset.webVersion === '${baseline}'`), 32);
        assert.ok(await tab.run("!tvPlayback && !tvEmptyState.hidden && tvCard.hidden"));
        assert.equal(await tab.run("getComputedStyle(tvFullscreenButton).borderTopLeftRadius"), trace[0].radius);
        await tab.saveImage("tv-empty");
        await toggle(3);
        await wait(() => tab.run("tvPlayback?.id === 3 && tvStory?.snapshot().audio.state === 'playing'"), 32);
        assert.equal(await tab.run("performance.timeOrigin"), opened);
        await editor.send("Page.bringToFront");
        assert.equal(await editor.run("performance.timeOrigin"), editorOpened);
        assert.equal(await editor.run("document.querySelector('[name=short_description]').value"), draft);
        await editor.send("Network.setBlockedURLs", { urls: [] });
        await editor.run("document.querySelector('[data-editor-retry]').click()");
        await wait(() => editor.run("!document.querySelector('[data-editor-save]').disabled"));
        await editor.run("document.querySelector('[data-editor-save]').click()");
        await wait(() => editor.run("!document.querySelector('[data-editor-discard]').hidden"));
        await editor.send("Page.reload");
        await wait(() => editor.run(`performance.timeOrigin !== ${editorOpened} &&
            document.querySelector('[name=short_description]')?.value === ${JSON.stringify(draft)}`));
        const report = await tab.run("({ transitions, polls: pagesProbe.polls })");
        fs.writeFileSync(path.join(directory, "display-transitions.json"), JSON.stringify(report, null, 2));
        console.log("TV resumed, switched during a post transition and while empty, recovered audio and kept editor work.");
    } catch (error) {
        console.error(await editor.run(`({
            status: document.querySelector('[data-editor-status]')?.innerText,
            textLength: document.querySelector('[name=short_description]')?.value.length,
            retry: document.querySelector('[data-editor-retry]')?.hidden,
            transitions: location.pathname
        })`).catch(() => null));
        console.error(await tab.run("window.transitions").catch(() => null));
        throw error;
    } finally {
        fs.rmSync(marker(next), { force: true });
        editor.disconnect();
    }
}

async function main() {
    const tab = await openTab();
    const report = {};
    try {
        await tab.send("Page.enable");
        await tab.send("Network.enable");
        await tab.send("Network.setCacheDisabled", { cacheDisabled: true });
        await tab.send("Page.addScriptToEvaluateOnNewDocument", { source: `(${observeDisplay})();` });
        if (process.argv.includes("edge")) return await exerciseTransitions(tab);
        for (const name of ["tv", "feed"]) {
            const initial = await openDisplay(tab, name, false);
            try {
                report[name] = await changePages(tab, name, initial);
            } finally {
                for (const version of [broken, next]) fs.rmSync(marker(version), { force: true });
            }
            const saved = await openDisplay(tab, name, true);
            assert.deepEqual(saved.frames, initial.frames);
            report[name].matchingFrames = saved.frames.map(({ slide, duration, caption }) => ({ slide, duration, caption }));
            fs.writeFileSync(path.join(directory, "display-pages.json"), JSON.stringify(report, null, 2));
            console.log(name, "matched archived frames, captions, audio, palette and retained the live player.");
        }
    } catch (error) {
        console.error(await tab.run(`({
            path: location.pathname, state: document.readyState, visible: document.body.innerText.slice(0, 180),
            observed: !!window.pagesProbe, polls: window.pagesProbe?.polls,
            switches: window.pagesProbe?.switches, failures: window.pagesProbe?.failures
        })`).catch(() => null));
        console.error(await tab.run("pagesProbe.read()").catch(issue => issue.message));
        throw error;
    } finally {
        tab.disconnect();
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
