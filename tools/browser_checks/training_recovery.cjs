const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");
const workText = "Local work copy";
const practiceText = "Practice offline example";
const caption = "textarea[name=short_description]";
const state = 'JSON.parse(document.getElementById("training-data").textContent)';
let phase = "entry";
let page;
let work;

async function until(tab, condition, seconds = 12) {
    return wait(async () => {
        try { return await tab.run(condition); }
        catch { return false; }
    }, seconds);
}

async function click(selector, tab = page, touch = false) {
    phase = "click " + selector;
    const pointFor = () => until(tab, `(async () => {
        const node = document.querySelector(${JSON.stringify(selector)});
        if (document.readyState !== "complete" || !node || !node.getClientRects().length
                || node.disabled || node.closest("[inert]")) return false;
        const rect = node.getBoundingClientRect();
        const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
        if (node.contains(document.elementFromPoint(x, y))) {
            for (let frame = 0; frame < 3; frame++) {
                await new Promise(resolve => requestAnimationFrame(resolve));
                if (!node.isConnected || !node.contains(document.elementFromPoint(x, y))) return false;
            }
            return {x, y};
        }
        node.scrollIntoView({block: "center", behavior: "instant"});
        return false;
    })()`);
    let point = await pointFor();
    if (touch) {
        await tab.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [point] });
        await tab.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        return;
    }
    await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...point, button: "none" });
    point = await pointFor();
    for (const type of ["mousePressed", "mouseReleased"]) {
        await tab.send("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount: 1 });
    }
}

async function key(key, windowsVirtualKeyCode, modifiers = 0) {
    for (const type of ["rawKeyDown", "keyUp"]) {
        await page.send("Input.dispatchKeyEvent", { type, key, windowsVirtualKeyCode, modifiers });
    }
}

function command(id) {
    return click("[data-command=" + id + "]");
}

async function step(chapter, name) {
    phase = "step " + chapter + "." + name;
    await until(page, `!!document.querySelector('.training-card[data-lesson="${chapter}"][data-step="${name}"]')`);
}

async function menu(id) {
    await command("more");
    await command(id);
}

async function reload() {
    const old = await page.run("performance.timeOrigin");
    await page.send("Page.reload", { ignoreCache: true });
    await until(page, "performance.timeOrigin !== " + old + " && document.readyState === 'complete'");
}

async function offline(tab, value) {
    await tab.send("Network.emulateNetworkConditions", {
        offline: value, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
    });
    await until(tab, value ? "!navigator.onLine" : "navigator.onLine");
}

async function localCopy(tab, db, text) {
    await until(tab, `new Promise(resolve => {
        const request = indexedDB.open(${JSON.stringify(db)});
        request.onsuccess = () => {
            const store = request.result;
            if (!store.objectStoreNames.contains("work")) {
                store.close();
                return resolve(false);
            }
            const copies = store.transaction("work").objectStore("work").getAll();
            copies.onsuccess = () => {
                store.close();
                resolve(copies.result.length === 1 && copies.result[0].state.text === ${JSON.stringify(text)});
            };
        };
    })`);
}

async function protectWork() {
    phase = "staff without dedicated screens";
    await until(page, 'location.pathname === "/admin/posts" && !!document.querySelector("[data-training-menu]")');
    const origin = await page.run("location.origin");
    assert.match(origin, /^http:\/\/m-[0-9a-f]{32}\.localhost:\d+$/);
    work = await openTab({ newTab: true });
    await work.open(origin + "/admin/posts/create",
        'document.readyState === "complete" && !!document.querySelector("[data-story-editor]:not([data-practice]) [data-editor-status]")?.textContent');
    await work.send("Page.bringToFront");
    await work.send("Network.enable");
    await offline(work, true);
    await click(caption, work);
    phase = "work editor focus";
    await until(work, 'document.activeElement.matches("textarea[name=short_description]")');
    await work.send("Input.insertText", { text: workText });
    phase = "ordinary editor local copy";
    await until(work, `document.querySelector("${caption}").value === ${JSON.stringify(workText)}`);
    await localCopy(work, "kiosk-editor-recovery", workText);
    phase = "ordinary editor offline state";
    await until(work, 'document.querySelector("[data-editor-status]").classList.contains("publication-error")');
    await page.send("Page.bringToFront");
    await page.send("Network.enable");
    console.log("Unsaved work draft kept in first tab");
}

async function navigation() {
    await click("[data-training-menu]");
    await until(page, state + ".staff && !" + state + ".resume");
    await click("[data-chapter=welcome]");
    await step("welcome", "menu");
    await click("[data-training-menu]");
    await command("choose");
    await step("welcome", "controls");
    await menu("skip");
    await step("devices", "find");
    await menu("section");
    await step("publish", "create");
    await reload();
    await step("publish", "create");
    phase = "partial course after reload";
    assert.equal(await page.run(state + ".state.lab"), false);
    assert.equal(await page.run(state + '.marks["welcome.menu"]'), "done");
    assert.equal(await page.run(state + '.marks["welcome.controls"]'), "skipped");
    assert.equal(await page.run(state + '.marks["devices.status"]'), "skipped");
    await page.run('window.detached = document.querySelector("[data-training-create]"); window.ownerSlot = detached.parentElement; detached.remove()');
    phase = "missing target cleanup";
    await until(page, '!!document.querySelector(".training-error") && !document.querySelector(".driver-overlay")');
    await page.run("ownerSlot.append(detached)");
    await command("retry");
    await step("publish", "create");
    await click("[data-training-create]");
    await step("publish", "text");
    assert.equal(await page.run('document.querySelector("textarea[name=short_description]").value === ""'), true);
    console.log("Partial chapter, skips, reload, target loss and retry passed");
}

async function reconnect() {
    await offline(page, true);
    await click(caption);
    await page.send("Input.insertText", { text: practiceText });
    phase = "lost autosave";
    await until(page, 'document.querySelector("[data-practice]").practice.snapshot().failed');
    await localCopy(page, "axis-training-recovery", practiceText);
    await localCopy(work, "kiosk-editor-recovery", workText);
    await offline(page, false);
    await reload();
    await step("publish", "text");
    await click("[data-restore-copy]");
    phase = "restored interrupted draft";
    await until(page, `document.querySelector("${caption}").value === ${JSON.stringify(practiceText)}`);
    await command("done");
    await step("publish", "photo");
    await page.send("Page.setInterceptFileChooserDialog", { enabled: true, cancel: true });
    await page.run('document.querySelector("[data-photo-picker]").addEventListener("cancel", () => { window.pickCancelled = true; })');
    await click("[data-stage-add]");
    await until(page, 'window.pickCancelled && !document.querySelector("[data-practice]").practice.snapshot().state.frames.length');
    await page.send("Page.setInterceptFileChooserDialog", { enabled: false });
    await step("publish", "photo");
    await command("example");
    await step("publish", "save");
    await click("[data-editor-save]");
    await step("publish", "preview");
    await command("exit");
    await clean();
    console.log("Restored draft saved and paused on preview");
    await click("[data-training-menu]");
    await until(page, 'location.pathname === "/admin/training" && !!document.querySelector("[data-chapter=publish]")');
    await click("[data-training-action=resume]");
    await step("publish", "preview");
    assert.equal(await page.run(`document.querySelector("${caption}").value === ${JSON.stringify(practiceText)}`), true);
    await click("[data-editor-preview]");
    await step("publish", "close");
    await click("[data-admin-preview-modal] form button");
    await step("publish", "targets");
    console.log("Interrupted training draft restored, saved, paused and resumed with preview");
}

async function lostPublishResponse() {
    phase = "recipient focus and blocked background";
    assert.equal(await page.run('!!document.querySelector("[data-screen-preset]").closest("[inert]")'), true);
    await page.run('document.querySelector("[data-screen-preset]").focus()');
    assert.equal(await page.run('document.activeElement.matches("[data-screen-preset]")'), false);
    await key("Tab", 9);
    assert.equal(await page.run('document.activeElement.matches("[data-screen-mode]")'), true);
    await key("Tab", 9, 8);
    assert.equal(await page.run('!!document.activeElement.closest(".training-card")'), true);
    await key("Tab", 9);
    await key(" ", 32);
    await until(page, 'document.querySelectorAll("[data-screen-mode]:checked").length === 1');
    await page.run(`(() => {
        const form = document.querySelector("[data-practice]");
        form.addEventListener("submit", () => { window.forbiddenSubmit = true; });
        form.requestSubmit(form.querySelector("[data-publish-button]"));
    })()`);
    assert.equal(await page.run("!!window.forbiddenSubmit"), false);
    await page.send("Emulation.setTouchEmulationEnabled", { enabled: true });
    await click("[data-screen-mode]:not(:checked)", page, true);
    await step("publish", "send");
    await page.send("Emulation.setTouchEmulationEnabled", { enabled: false });
    console.log("Photo picker cancelled, blocked background, Tab, Shift-Tab, space, touch and form guard passed");
    await page.run(`(() => {
        const fetch = window.fetch;
        window.fetch = async (input, config) => {
            const response = await fetch(input, config);
            if (response.ok && config?.method === "POST" && response.url.endsWith("/admin/posts/0/publish")) {
                window.fetch = fetch;
                await response.arrayBuffer();
                throw new TypeError("Lab response interruption");
            }
            return response;
        };
    })()`);
    await click("[data-publish-button]");
    await step("publish", "delivery");
    phase = "single save, no delivery evidence";
    assert.equal(await page.run('document.querySelectorAll("[data-training-post]").length'), 1);
    assert.equal(await page.run('document.querySelector(".training-card").innerText.includes(' + state + '.labels.empty)'), true);
    assert.equal(await page.run(state + ".state.applied"), 0);
    await menu("contents");
    await until(page, 'location.pathname === "/admin/training" && !!document.querySelector("[data-chapter=service]")');
    assert.equal(await page.run(state + '.marks["publish.delivery"]'), "unavailable");
    await click("[data-chapter=service]");
    await step("service", "settings");
    await menu("all");
    await clean();
    console.log("Lost publish response recovered, delivery unverified, direct chapter jump and skip-all passed");
}

async function clean() {
    phase = "ordinary exit";
    await until(page, 'location.pathname === "/admin/posts" && !!document.querySelector("[data-training-menu]")' +
        ' && !document.querySelector("[inert], .driver-overlay, [data-training-blocked], .training-card")');
}

async function main() {
    page = await openTab();
    try {
        if (process.argv[2] === "chapter") {
            phase = "changed lesson in browser";
            await reload();
            await until(page, '!!document.querySelector("[data-chapter=devices]")');
            assert.equal(await page.run(state + '.marks["devices.status"] === undefined'), true);
            assert.equal(await page.run(state + '.marks["welcome.menu"]'), "done");
            assert.equal(await page.run(state + '.marks["publish.send"]'), "done");
            console.log("Only the changed chapter needs repeating");
            return;
        }
        await protectWork();
        await navigation();
        await reconnect();
        await lostPublishResponse();
        phase = "verify work unchanged";
        assert.equal(await page.run('document.querySelectorAll("[data-training-post]").length'), 0);
        assert.equal(await work.run(`document.querySelector("${caption}").value === ${JSON.stringify(workText)}`), true);
        await localCopy(work, "kiosk-editor-recovery", workText);
        await offline(work, false);
        await click("[data-training-menu]");
        await until(page, '!!document.querySelector("[data-chapter=welcome]")');
        console.log("Work draft preserved, normal controls available");
    } catch (error) {
        for (const tab of [work, page]) {
            if (tab) console.error(await tab.run(`(() => {
                const pick = selector => document.querySelector(selector);
                return {
                    editor: !!pick("[data-story-editor]"), textPresent: !!pick("textarea[name=short_description]")?.value,
                    failed: !!pick("[data-editor-status].publication-error"), recovering: !!pick("[data-restore-copy]"),
                    network: navigator.onLine, lesson: pick(".training-card")?.dataset.lesson,
                    step: pick(".training-card")?.dataset.step, blocked: !!pick(".training-error"),
                    ready: document.readyState, focused: document.activeElement?.tagName,
                    disabled: !!pick("textarea[name=short_description]:disabled"),
                    active: document.visibilityState, menu: !!pick("[data-chapter=publish]"),
                    menuError: !!pick("[data-training-error]:not([hidden])"),
                    expanded: pick("[data-command=more]")?.getAttribute("aria-expanded"),
                    commands: Array.from(document.querySelectorAll(".training-card button"), button => [
                        button.dataset.command, Math.round(button.getBoundingClientRect().top),
                        !!button.closest("[inert]"), button.disabled,
                    ])
                };
            })()`).catch(() => "Page unavailable"));
        }
        throw error;
    } finally {
        work?.disconnect();
        page.disconnect();
    }
}

main().catch(error => {
    console.error("Failed:", phase, error.name);
    process.exitCode = 1;
});
