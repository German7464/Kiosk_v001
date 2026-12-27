const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const password = process.env.KIOSK_EDITOR_TEST_PASSWORD;

const mobile = process.argv[2] === "mobile";
const photoFiles = fs.readdirSync("upload-test-data/images/webp").filter(name => /\b(?:texture|photo)_.*(?:320x240|1920x1080|1080x1920)\.webp$/.test(name))
    .map(name => "images/webp/" + name);
const musicFile = "audio/mp3/sintel_180s.mp3";
const legacyClip = { start: 70000, end: 95000, offset: 5000, loop: false };
const shown = "!document.querySelector('[data-timeline]').hidden";
const prefix = mobile ? "mobile" : "desktop";

async function main() {
    const browser = await openTab();
    const { send, run, open, saveImage } = browser;
    await send("Page.enable");
    await send("DOM.enable");
    await send("Page.addScriptToEvaluateOnNewDocument", { source: `
        window.soundAttempts = [];
        const originalPlay = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function (...args) {
            window.soundAttempts.push([this, this.currentTime]);
            return originalPlay.apply(this, args);
        };
    ` });
    if (mobile) {
        await send("Emulation.setDeviceMetricsOverride", { width: 411, height: 757, mobile: true, deviceScaleFactor: 1 });
        await send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 2 });
    }

    const node = selector => `document.querySelector(${JSON.stringify(selector)})`;
    const click = selector => run(`${node(selector)}.click()`, true);
    const val = selector => run(`${node(selector)}.value`);
    const caption = () => run("document.querySelector('[data-stage-caption]').textContent");
    const text = sel => run(`${node(sel)}.textContent`);
    const has = (sel) => run(`!!${node(sel)} && !${node(sel)}.hidden`);
    const field = (sel, value, type = "change") => run(`(() => {
        const input = ${node(sel)};
        input.value = ${JSON.stringify(value)};
        input.dispatchEvent(new Event(${JSON.stringify(type)}, { bubbles: true }));
    })()`);
    const ready = () => wait(() => run(`/Черновик сохран[её]н/.test(document.querySelector('[data-editor-status]').textContent)`));
    const wave = () => wait(() => run(`(() => {
        const c = document.querySelector('[data-waveform]');
        return c.width > 0 && c.height > 0 && c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x=>x>0);
    })()`));
    const api = (id, screen) => run(`fetch('/api/display?screen=${screen}').then(r=>r.json()).then(data=>data.events.find(post=>post.id===${id}))`);
    const comparison = (clip, requested) => Object.keys(requested).every(key => clip[key] === requested[key]);
    const edit = async id => { await open(origin + "/admin/posts/" + id + "/edit", shown); };
    const scene = () => run("document.querySelectorAll('[data-select-frame]').length");
    async function add(sel, files) {
        const { root } = await send("DOM.getDocument");
        const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: sel });
        await send("DOM.setFileInputFiles", { nodeId, files: files.map(file => path.resolve("upload-test-data", file)) });
        await ready();
    }
    async function pickAudio(button, file) {
        await run(`document.querySelector('[data-audio-picker]').addEventListener('click', event => {
            window.pickedAudio = true; event.preventDefault();
        }, { once: true }); window.pickedAudio = false;`);
        await click(button);
        assert.equal(await run("window.pickedAudio"), true);
        await add("[data-audio-picker]", [file]);
        await wave();
    }
    async function drag(sel, dx) {
        const loc = await run(`(() => {
            const item = ${node(sel)};
            item.scrollIntoView({block:'center'});
            const viewport = document.querySelector('[data-timeline-scroll]');
            viewport.scrollLeft += item.getBoundingClientRect().x + item.offsetWidth/2 -
                (viewport.getBoundingClientRect().left + viewport.clientWidth/2 - Math.floor(${dx}/2));
            const r = item.getBoundingClientRect();
            return {x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)};
        })()`);
        function at(offset) { return {x:loc.x + offset,y:loc.y}; }
        if (mobile) await send("Input.dispatchTouchEvent", { type:"touchStart", touchPoints:[loc] });
        else {
            await send("Input.dispatchMouseEvent", { type:"mouseMoved", ...loc });
            await send("Input.dispatchMouseEvent", { type:"mousePressed", ...loc, button:"left", clickCount:1 });
        }
        for (let i=1; i<=12; i++) {
            const where=at(Math.round(dx*i/12));
            if (mobile) await send("Input.dispatchTouchEvent", { type:"touchMove", touchPoints:[where] });
            else await send("Input.dispatchMouseEvent", { type:"mouseMoved", ...where, button:"left", buttons:1 });
        }
        if (mobile) await send("Input.dispatchTouchEvent", { type:"touchEnd", touchPoints:[] });
        else await send("Input.dispatchMouseEvent", { type:"mouseReleased", ...at(dx), button:"left", clickCount:1 });
    }
    async function publish(id) {
        await click("[data-publish-button]");
        assert.match(await text("[data-publish-label]"), /Публикуем/);
        await wait(async () => {
            try { return await run(`location.pathname === '/admin/posts/${id}/edit' && ${shown} &&
                document.querySelector('[data-story-editor]').dataset.state && !JSON.parse(document.querySelector('[data-story-editor]').dataset.state).revision && !document.querySelector('[data-publish-button]').disabled`); }
            catch { return false; }
        });
    }
    async function create(n, retryLoading = false) {
        const interactive = "!!document.querySelector('[data-story-editor]:not([inert]) [name=mode]:checked')";
        if (retryLoading) {
            await send("Network.enable");
            await send("Network.setBlockedURLs", { urls: ["*admin_story_editor.js*"] });
            try {
                await open(origin + "/admin/posts/create", "!!document.querySelector('[data-story-editor][inert]')");
                assert.equal(await run("document.querySelector('[data-publish-button]').disabled"), true);
                await wait(() => run("!!document.querySelector('link[href*=post_editor]')?.sheet"));
                assert.equal(await run("getComputedStyle(document.querySelector('[data-story-editor]')).visibility"), "hidden");
                await wait(() => run("getComputedStyle(document.querySelector('.publication-reload a')).visibility === 'visible'"), 16);
                assert.equal(await run("document.querySelector('.publication-reload a').pathname"), "/admin/posts/create");
                assert.equal(await run("document.documentElement.scrollWidth <= innerWidth"), true);
            } finally {
                await send("Network.setBlockedURLs", { urls: [] });
            }
            await click(".publication-reload a");
            await wait(() => run(interactive));
            assert.equal(await has("[data-editor-loading]"), false);
        } else {
            await open(origin + "/admin/posts/create", interactive);
        }
        await click("[name=mode][value=story]");
        await add("[data-photo-picker]", photoFiles.slice(0, n));
        assert.equal(await scene(), n);
        assert.equal(await has("[data-add-audio]"), true);
        await pickAudio("[data-add-audio]", musicFile);
        assert.equal(await has("[data-audio-editor]"), false);
        assert.equal(await run("document.documentElement.scrollWidth <= innerWidth"), true);
    }
    async function recoverConnection() {
        const dialog = "[data-admin-maintenance]";
        const path = await run(`new URL(${node(dialog)}.dataset.status, location.href).pathname`);
        const field = "[data-tag-search]";
        const value = await val(field);
        await run(`${node(field)}.focus()`);
        await send("Network.setBlockedURLs", { urls: ["*" + path + "*"] });
        try {
            await wait(() => run(`${node(dialog)}.open && document.querySelector("main").inert`));
            assert.equal(await has("[data-update-continue]"), false);
        } finally {
            await send("Network.setBlockedURLs", { urls: [] });
        }
        await wait(() => run(`!${node(dialog)}.open && !document.querySelector("main").inert`));
        assert.equal(await run(`document.activeElement === ${node(field)}`), true);
        assert.equal(await val(field), value);
        assert.equal(await scene(), 2);
    }
    async function preview(screen, expected) {
        await click("[data-editor-preview]");
        await wait(() => run("document.querySelector('[data-admin-preview-modal]').open"));
        await click("[data-preview-screen=" + screen + "]");
        const result = await wait(() => run(`(() => {
            const iframe = document.querySelector('iframe');
            const state = iframe.contentDocument?.querySelector('[data-preview-snapshot]');
            if (!state || !iframe.contentDocument.location.pathname.endsWith('/${screen}') ||
                iframe.hasAttribute('aria-busy')) return null;
            return JSON.parse(state.dataset.previewSnapshot).events[0];
        })()`));
        assert.equal(comparison(result.story_audio_clip, expected), true, JSON.stringify(result.story_audio_clip));
        const view = "document.querySelector('iframe').contentWindow";
        assert.equal(await run(view + ".soundAttempts.length"), 0);
        assert.equal(await text("[data-preview-sound]"), "Включить звук");
        await click("[data-preview-sound]");
        await wait(() => run(`(() => {
            const last = ${view}.soundAttempts.at(-1);
            return !!last && !last[0].muted && !last[0].paused && last[0].currentTime > last[1] + .1;
        })()`));
        assert.equal(await text("[data-preview-sound]"), "Выключить звук");
        await click("[data-preview-sound]");
        assert.equal(await run(view + ".soundAttempts.at(-1)[0].paused"), true);
        assert.equal(await text("[data-preview-sound]"), "Включить звук");
        await click("[data-preview-expand]");
        await wait(async () => await text("[data-preview-expand]") === "Свернуть");
        await saveImage(prefix + "-" + screen + "-preview-expanded");
        await click("[data-preview-expand]");
        await wait(async () => await text("[data-preview-expand]") === "Развернуть");
        await run("document.querySelector('[data-admin-preview-modal]').close()");
        return result;
    }

    try {
        await send("Page.navigate", { url: origin + "/admin/posts" });
        await wait(() => run("!!document.querySelector('[name=password]')"));
        await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(password)};document.querySelector('form').requestSubmit()`);
        await wait(() => run("location.pathname === '/admin/posts'"));
        assert.ok(photoFiles.length >= 10, photoFiles);
        await create(2, true);
        await run("document.querySelector('[data-tag-search]').closest('details').open=true");
        await field("[data-tag-search]", "  Клуб & <Зал>  ", "input");
        await run("document.querySelector('[data-tag-search]').focus()");
        for (const type of ["rawKeyDown", "keyUp"]) {
            await send("Input.dispatchKeyEvent", { type, key: "Enter", windowsVirtualKeyCode: 13 });
        }
        assert.equal(await run("document.activeElement.matches('[data-create-tag]')"), true);
        await run("document.querySelector('[data-create-tag]').click();document.querySelector('[data-create-tag]').click()");
        await wait(() => run("document.querySelector('[data-tag-feedback]')?.textContent.includes('Клуб & <Зал>')"));
        await ready();
        assert.deepEqual(await run("Array.from(document.querySelectorAll('input[name=tag_ids]:checked'),i=>i.closest('label').textContent.trim())"),
            ["Клуб & <Зал>"]);
        await field("[data-tag-search]", "клуб & <зал>", "input");
        assert.equal(await has("[data-create-tag]"), false);
        await recoverConnection();
        await run("document.querySelector('[data-tag-search]').closest('details').open=false");
        assert.ok(await run("document.querySelector('[name=mode][value=story]').closest('label').querySelector('small')?.textContent.length > 4"));
        await run("document.querySelector('[name=duration]').focus()");
        for (const [key, windowsVirtualKeyCode, expected] of [["ArrowUp", 38, "6"], ["ArrowDown", 40, "5"]]) {
            for (const type of ["rawKeyDown", "keyUp"]) {
                await send("Input.dispatchKeyEvent", { type, key, code: key, windowsVirtualKeyCode });
            }
            assert.equal(await val("[name=duration]"), expected);
        }
        await run("document.querySelector('[name=duration]').blur()");
        await ready();
        await field("[data-row-start]", 69);
        await drag("[data-drag-row]", 48);
        await ready();
        assert.equal(await val("[data-row-start]"), "70");
        assert.match(await text("[data-audio-summary]"), /1:10–1:20/);
        await run("document.querySelectorAll('[data-select-frame]')[0].click()");
        await field("[name=caption]", "Первый", "input");
        await run("document.querySelectorAll('[data-select-frame]')[1].click()");
        await field("[name=caption]", "Второй", "input");
        await field("[data-story-cursor]", 4700, "input");
        assert.equal(await caption(), "Первый");
        await click("[data-play-story]");
        await wait(async () => await caption() === "Второй");
        assert.ok(await run("Math.abs(window.soundAttempts.at(-1)[1] - 74.7) < .25"));
        await click("[data-play-story]");
        await run("document.querySelectorAll('[data-select-frame]')[0].click()");
        await drag("[data-resize-frame]", 24);
        await ready();
        assert.ok(Math.abs(Number(await val("[name=duration]")) - 5.5) <= .15);
        const firstDuration = Math.round(Number(await val("[name=duration]"))*1000);
        const shifted = { start: 70000, end: 75000+firstDuration, loop: false, fit: true };
        await preview("tv", shifted);
        await preview("kiosk", shifted);
        await publish(6);
        assert.equal(await run("document.querySelectorAll('input[name=tag_ids]:checked').length"), 1);
        for (const screen of ["kiosk","tv"]) assert.equal(comparison((await api(6,screen)).story_audio_clip, shifted), true);
        assert.equal(await val("[data-row-start]"), "70");
        await run("document.querySelector('[data-timeline]').scrollIntoView({block:'center'})");
        await saveImage(prefix + "-two-photos");

        await create(10);
        await field("[data-time-scale]", ".006");
        await field("[data-row-start]", 70);
        await drag("[data-trim-end]", -120);
        await ready();
        assert.match(await text("[data-audio-summary]"), /1:10–1:40 · 0:30/);
        await field("[data-row-start]", 75);
        assert.match(await text("[data-audio-summary]"), /1:15–1:45 · 0:30/);
        await drag("[data-drag-row]", -30);
        assert.match(await text("[data-audio-summary]"), /1:10–1:40 · 0:30/);
        assert.equal(await has("[data-audio-tail]"), true);
        await click("[data-audio-block]");
        await click("[data-loop-audio]");
        assert.equal(await has("[data-audio-tail]"), false);
        assert.equal(await run("document.querySelector('[data-repeat=\"2\"]').style.width"), "120px");
        assert.equal(await run("document.querySelector('[data-repeat=\"3\"]')"), null);
        await field("[data-story-cursor]", 38000, "input");
        const attempts = await run("window.soundAttempts.length");
        await click("[data-play-story]");
        await wait(() => run(`window.soundAttempts.length > ${attempts}`));
        assert.ok(await run("Math.abs(window.soundAttempts.at(-1)[1]-78) < .25"));
        await click("[data-play-story]");
        await click("[data-loop-audio]");
        await field("[data-story-cursor]", 38000, "input");
        const beforeSilent = await run("window.soundAttempts.length");
        await click("[data-play-story]");
        await sleep(350);
        assert.equal(await run("window.soundAttempts.length"), beforeSilent);
        assert.equal(await has("[data-audio-tail]"), true);
        await click("[data-play-story]");
        await click("[data-loop-audio]");
        await run("document.querySelector('[data-timeline]').scrollIntoView({block:'center'})");
        await saveImage(prefix + "-repeat");
        await publish(7);
        const repeated = await api(7,"tv");
        assert.equal(repeated.story_slides.length, 10);
        assert.deepEqual(repeated.story_audio_clip, { start:70000,end:100000,loop:true });

        await edit(3);
        assert.deepEqual((await api(3,"tv")).story_audio_clip, legacyClip);
        assert.equal(await val("[data-row-start]"), "65");
        assert.equal(await has("[data-audio-quiet]"), true);
        await field("[name=short_description]", "Проверка старого отрывка", "input");
        await preview("tv", legacyClip);
        await publish(3);
        assert.deepEqual((await api(3,"kiosk")).story_audio_clip, legacyClip);
        await click("[data-select-audio]");
        await pickAudio("[data-pick-audio]", "audio/mp3/music_1-Snow_Fight.mp3");
        await publish(3);
        assert.equal((await api(3,"tv")).story_audio_clip.start, 0);
        assert.equal(await val("[data-row-start]"), "0");
        await click("[data-select-audio]");
        await click("[data-remove-audio]");
        await publish(3);
        assert.equal(await has("[data-add-audio]"), true);
        assert.ok(!(await api(3,"kiosk")).story_audio);
        if (mobile) {
            await send("Emulation.setDeviceMetricsOverride", { width: 813,height:331,mobile:true,deviceScaleFactor:1,
                screenOrientation:{type:"landscapePrimary",angle:90} });
            await edit(7);
            assert.equal(await val("[data-row-start]"), "70");
            assert.match(await text("[data-audio-summary]"), /1:10–1:40/);
        }
        await open(origin + "/admin/posts", "!!document.querySelector('[data-training-post=\"6\"] [data-training-delete]:enabled')");
        const post = "article[data-training-post='6']";
        await click(post + " details summary");
        await click(post + " [data-training-delete]");
        assert.equal(await run("document.activeElement.matches('[data-remove-cancel]')"), true);
        await click("[data-remove-cancel]");
        await wait(() => run("document.activeElement.matches('[data-training-delete]')"));
        assert.ok(await has(post));
        await click(post + " [data-training-delete]");
        await click("[data-remove-confirm]");
        await wait(() => run(`!${node(post)} && !!document.querySelector('[data-training-post="7"]')`));
        const target = '[data-tag-item][data-tag-name="клуб & <зал>"]';
        await open(origin + "/admin/tags", "!!" + node(target + " [data-remove-title]:enabled"));
        await click(target + " [data-remove-title]");
        assert.equal(await text("#remove-item"), "Клуб & <Зал>");
        await click("[data-remove-cancel]");
        await wait(() => run("document.activeElement.matches('[data-remove-title]')"));
        await click(target + " [data-remove-title]");
        await click("[data-remove-confirm]");
        await wait(() => run("!!document.querySelector('input[name=name]') && !" + node(target)));
        console.log("Passed: track upload, row drag to 1:10, frame resize, combined preview and publish; 50-second repeat/silence/seek; legacy caption, replacement, removal and unchanged ID.");
    } finally { browser.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
