const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openTab, wait } = require("./cdp.cjs");

const stateFile = process.env.KIOSK_TRAINING_STATE;
const ordinaryText = "Городские мастерские";
const practiceText = "Учебный маршрут по парку";
const field = "textarea[name=short_description]";
const result = [];
const state = () => JSON.parse(fs.readFileSync(stateFile, "utf8"));
const query = selector => "document.querySelector(" + JSON.stringify(selector) + ")";
const ready = (expression, timeout = 40) => wait(() => tab.run(expression).catch(() => false), timeout);
let tab;
let ordinary;
let marker;
let created;
let phase = "entry";

async function click(selector) {
    phase = "click_" + selector.replace(/[^A-Za-z0-9]/g, "_");
    const point = await ready(`(() => {
        const node = ${query(selector)};
        if (!node || node.disabled || !node.getClientRects().length || node.closest("[inert]")) return false;
        const box = node.getBoundingClientRect();
        const x = box.x + box.width / 2, y = box.y + box.height / 2;
        if (node.contains(document.elementFromPoint(x, y))) return {x, y};
        node.scrollIntoView({block: "center", behavior: "instant"});
        return false;
    })()`);
    await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...point, button: "none" });
    for (const type of ["mousePressed", "mouseReleased"]) {
        await tab.send("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount: 1 });
    }
}

async function keyboard(modifiers) {
    for (const type of ["rawKeyDown", "keyUp"]) {
        await tab.send("Input.dispatchKeyEvent", { type, key: "Tab", windowsVirtualKeyCode: 9, modifiers });
    }
    assert.ok(await tab.run('!!document.activeElement.closest(".training-card,.training-spotlight,textarea")'));
}

async function enterText(text) {
    await click(field);
    await tab.send("Input.insertText", {text});
    await ready(query(field) + ".value === " + JSON.stringify(text));
}

async function serverDraft(text) {
    phase = "stored_draft";
    return ready(`(async () => {
        const page = await fetch(location.href, {cache: "no-store"});
        const doc = new DOMParser().parseFromString(await page.text(), "text/html");
        const value = JSON.parse(doc.querySelector("[data-story-editor]").dataset.state);
        return value.text === ${JSON.stringify(text)} && value.revision;
    })()`);
}

function reconnect() {
    if (!created) return;
    const actual = fs.lstatSync(marker, {bigint: true});
    assert.ok(actual.isFile() && actual.ino === created.ino && actual.dev === created.dev);
    fs.unlinkSync(marker);
    created = null;
}

async function interruptSave() {
    phase = "disconnect";
    const handle = fs.openSync(marker, "wx");
    try { created = fs.fstatSync(handle, {bigint: true}); }
    finally { fs.closeSync(handle); }
    await wait(() => state().offline, 30);
    await ready('fetch("/admin/posts",{cache:"no-store"}).then(reply => reply.status === 503)');
    result.push("management_503");
    await enterText(practiceText);
    phase = "interrupted";
    await ready('document.querySelector("[data-practice]").practice.snapshot().failed');
    assert.equal(await tab.run(query(field) + ".value"), practiceText);
    result.push("edit_survived");
    reconnect();
    await wait(() => !state().offline, 30);
    await ready('fetch("/admin/posts",{cache:"no-store"}).then(reply => reply.status === 200)');
    await click("[data-command=done]");
    for (let attempt = 0; attempt < 2; attempt++) {
        const next = await ready(`(() => {
            const model = document.querySelector("[data-practice]").practice.snapshot();
            const retry = document.querySelector("[data-editor-retry]:not([hidden])");
            if (model.state.revision && !model.dirty && !model.unknown) return "saved";
            return retry && !retry.disabled && !retry.closest("[inert]") && "retry";
        })()`);
        if (next === "saved") break;
        await click("[data-editor-retry]");
    }
    await serverDraft(practiceText);
    result.push("draft_resaved");
}

async function checkKiosk(origin) {
    phase = "kiosk";
    await tab.open(origin + "/kiosk/feed",
        '!!document.querySelector("[data-post-feed][data-display-screen=kiosk]:not([data-preview-snapshot])")');
    await ready(`(() => {
        const caption = document.querySelector("[data-feed-text]");
        return caption?.innerText.includes(${JSON.stringify(ordinaryText)}) && caption.getClientRects().length &&
            !document.querySelector("[data-training-menu],.training-card,.driver-overlay");
    })()`);
    result.push("kiosk_live");
}

async function test() {
    assert.equal(path.basename(stateFile), "ready.json");
    const folder = path.dirname(stateFile);
    assert.match(path.basename(folder), /^[a-zA-Z0-9]{1,32}$/);
    assert.notEqual(path.basename(folder).toLowerCase(), "owner");
    marker = path.join(folder, "offline");
    const station = state();
    assert.equal(station.offline, false);
    assert.equal(Number(new URL(process.env.KIOSK_BROWSER_WS).port), station.ports.admin);
    tab = await openTab();
    await ready('location.pathname === "/admin/posts" && !!document.querySelector("[data-training-menu]") && document.readyState === "complete"');
    await tab.send("Page.bringToFront");
    const origin = await tab.run("location.origin");
    if (process.argv[2] === "kiosk") return checkKiosk(origin);
    assert.equal(await tab.run('document.querySelectorAll("[data-training-post]").length'), 0);
    await tab.open(await tab.run('document.querySelector("[data-training-create]").href'),
        'document.readyState === "complete" && !!document.querySelector("[data-story-editor]")');
    assert.equal(await tab.run(query(field) + ".value"), "");
    await enterText(ordinaryText);
    const revision = await serverDraft(ordinaryText);
    result.push("normal_draft");
    ordinary = tab;
    tab = await openTab({ newTab: true });
    await tab.send("Emulation.setDeviceMetricsOverride", { width: 1092, height: 614, deviceScaleFactor: 1.25, mobile: false });
    await tab.open(origin + "/admin/posts", '!!document.querySelector("[data-training-menu]")');
    await tab.open(await tab.run('document.querySelector("[data-training-menu]").href'), 'document.readyState === "complete"');
    await click("[data-chapter=publish]");
    await ready('!!document.querySelector(".training-card[data-step=create]")');
    await click("[data-training-create]");
    await ready('!!document.querySelector(".training-card[data-step=text]")');
    phase = "keyboard";
    await keyboard(0);
    await keyboard(8);
    result.push("mouse_tab_shift_scale125");
    await interruptSave();
    await click("[data-command=exit]");
    await ready('location.pathname === "/admin/posts" && !!document.querySelector("[data-training-menu]") && !document.querySelector(".driver-overlay,[data-training-blocked],.training-card,[inert]")');
    result.push("exit_clean");
    tab.disconnect();
    tab = ordinary;
    await tab.send("Page.bringToFront");
    phase = "draft_equality";
    assert.equal(await tab.run(query(field) + ".value"), ordinaryText);
    assert.equal(await serverDraft(ordinaryText), revision);
    result.push("normal_draft_unchanged");
    if (await tab.run('!!document.querySelector("[data-admin-maintenance][open]")')) {
        await click("[data-update-continue]");
        await ready('!document.querySelector("[data-admin-maintenance][open]")');
    }
    if (!await tab.run(query("[data-shared]") + ".checked")) await click("[data-shared]");
    await click("[data-publish-button]");
    phase = "normal_publication";
    await ready('/^\\/admin\\/posts\\/\\d+\\/edit$/.test(location.pathname) && ' + query(field) + '?.value === ' + JSON.stringify(ordinaryText));
    await ready(`fetch("/api/display?screen=tv").then(reply => reply.json()).then(data =>
        data.events.length === 1 && data.events[0].short_description === ${JSON.stringify(ordinaryText)})`);
    result.push("normal_publication_1");
    tab = await openTab({ newTab: true });
    await checkKiosk(origin);
}

test().catch(() => {
    result.push("error_" + phase);
    process.exitCode = 1;
}).finally(() => {
    tab?.disconnect();
    if (ordinary && ordinary !== tab) ordinary.disconnect();
    reconnect();
    console.log("CHECK " + result.join("+"));
});
