const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = name => fs.readFileSync(path.join(__dirname, "../kiosk/static/js", name + ".js"), "utf8");
const settle = () => new Promise(resolve => setImmediate(resolve));

function controls() {
    const nodes = new Map();
    return function find(selector) {
        if (!nodes.has(selector)) {
            const handlers = {};
            const classes = new Set();
            nodes.set(selector, {
                dataset: {}, textContent: "", classes, handlers,
                classList: {
                    contains(name) { return classes.has(name); },
                    toggle(name, active) { if (active) classes.add(name); else classes.delete(name); },
                    remove(name) { classes.delete(name); },
                },
                addEventListener(name, handler) { handlers[name] = handler; },
                setAttribute(name, value) { this[name] = value; },
                removeAttribute(name) { delete this[name]; },
                hasAttribute(name) { return name in this; },
                getAttribute(name) { return this[name]; },
                querySelector: find, querySelectorAll: () => [],
                fire(name, target = this) {
                    const event = { target, preventDefault() { this.defaultPrevented = true; } };
                    handlers[name](event);
                    return event;
                },
            });
        }
        return nodes.get(selector);
    };
}

function editor(mode = "post", published = false) {
    const find = controls();
    const form = find("[data-story-editor]");
    const local = [];
    const requests = [];
    const navigation = [];
    const previews = [];
    const timers = new Map();
    const labels = Object.fromEntries(["saved", "saving", "pending", "loading", "failed", "idle", "checkResult",
        "publish", "publishing", "unknownResult", "checking", "invalid_photo", "invalid_audio"].map(key => [key, key]));
    let id = 0;
    form.dataset = {
        state: JSON.stringify({ revision: "", baseVersion: "", text: "", frames: [], tags: [], screens: "both", mode }),
        save: "/draft", publish: "/publish", result: "/result/0", postId: "0", fileLimit: "100",
    };
    if (published) Object.assign(form.dataset, {
        publishedUrl: "/screens?event=1", publishedLabel: "Delivery", publishedPreview: "/preview/kiosk?published=1", postsLabel: "Posts",
    });
    form.elements = Object.fromEntries(["mode", "screens", "short_description", "duration", "caption", "sort_order"]
        .map(name => [name, find(name)]));
    find("[data-publication-actions]").querySelectorAll = () => [find("[data-editor-preview]"), find("[data-publish-button]")];
    find("[data-editor-back]").href = "/posts";
    const document = {
        getElementById: () => ({ textContent: JSON.stringify(labels) }),
        querySelector: selector => selector === "[data-recipients]" ? null : find(selector),
    };
    form.querySelector = document.querySelector;
    vm.runInNewContext(script("admin_story_editor"), {
        document, window: find("window"), structuredClone, FormData, AbortSignal,
        location: { assign(url) { navigation.push(url); }, reload() { navigation.push("reload"); } },
        showPostPreview(url) { previews.push(url); },
        setupEditorRecovery: () => ({ list() {}, store(copy) { local.push(copy); } }),
        setupStoryTimeline: () => ({ render() {}, highlight() {}, stop() {} }),
        setupFrameCrop() {},
        adminWorkId: () => String(++id),
        setTimeout(callback, delay) { timers.set(++id, { callback, delay }); return id; },
        clearTimeout(timer) { timers.delete(timer); },
        fetch(url, { body }) {
            return new Promise((resolve, reject) => requests.push({
                url, body, reject,
                reply(data, status = 200) { resolve({ ok: status === 200, status, json: async () => data }); },
            }));
        },
    });
    return {
        find, form, local, requests, navigation, previews,
        type(value) {
            form.elements.short_description.value = value;
            form.fire("input", form.elements.short_description);
        },
        async autosave() {
            const saves = [...timers.entries()].filter(([, timer]) => timer.delay === 650);
            assert.equal(saves.length, 1);
            timers.delete(saves[0][0]);
            saves[0][1].callback();
            await settle();
        },
        async saved(index) {
            const { body, reply } = requests[index];
            reply({ ...JSON.parse(body.get("state")), revision: String(index + 1) });
            await settle();
        },
    };
}

async function testPublishedEditor() {
    const page = editor("post", true);
    const action = page.find("[data-publish-button]");
    assert.equal(action.type, "button");
    assert.equal(page.find("[data-publish-label]").textContent, "Delivery");
    assert.equal(page.find("[data-editor-save]").disabled, true);
    page.form.fire("submit");
    page.find("[data-editor-preview]").fire("click");
    await settle();
    assert.deepEqual(page.previews, ["/preview/kiosk?published=1"]);
    assert.equal(page.requests.length, 0);
    action.fire("click");
    assert.deepEqual(page.navigation, ["/screens?event=1"]);
    const withdrawn = editor("post", true);
    withdrawn.form.fire("delivery-changed");
    assert.equal(withdrawn.find("[data-editor-preview]").disabled, true);
    assert.equal(withdrawn.find("[data-publish-label]").textContent, "Posts");
    withdrawn.find("[data-publish-button]").fire("click");
    assert.deepEqual(withdrawn.navigation, ["/posts"]);
    const edited = editor("post", true);
    edited.type("Changed");
    edited.form.fire("delivery-changed");
    assert.equal(edited.find("[data-editor-preview]").disabled, false);
    assert.equal(edited.find("[data-publish-button]").type, "submit");
    await edited.autosave();
    await edited.saved(0);
    assert.equal(edited.find("[data-publish-label]").textContent, "publish");
    edited.form.fire("submit");
    edited.form.fire("submit");
    await settle();
    assert.deepEqual(edited.requests.map(item => item.url), ["/draft", "/publish"]);
    edited.requests[1].reply({ url: "/posts/1/edit" });
    await settle();
    assert.deepEqual(edited.navigation, ["/posts/1/edit"]);
}

async function testConcurrentEdits() {
    const page = editor();
    assert.equal(page.find("[data-photo-hint]").hidden, false);
    page.type("First");
    await page.autosave();
    page.type("Final");
    await page.saved(0);
    await page.autosave();
    assert.equal(page.requests[1].body.get("revision"), "1");
    assert.equal(JSON.parse(page.requests[1].body.get("state")).text, "Final");
    page.form.fire("submit");
    page.form.fire("submit");
    assert.equal(page.find("[data-publish-button]").disabled, true);
    await page.saved(1);
    assert.equal(page.requests[2].url, "/publish");
    assert.equal(page.requests[2].body.get("revision"), "2");
    page.requests[2].reply({ url: "/posts/1/edit" });
    await settle();
    page.form.fire("submit");
    await settle();
    assert.equal(page.requests.length, 3);
    assert.deepEqual(page.navigation, ["/posts/1/edit"]);
    assert.equal(page.find("[data-publish-button]").disabled, true);
    page.find("window").handlers.pageshow({ persisted: true });
    assert.equal(page.navigation.at(-1), "reload");
}

async function testUploadDuringSave(kind) {
    const page = editor(kind === "photo" ? "post" : "story");
    page.type("Working");
    await page.autosave();
    const picker = page.find("[data-" + kind + "-picker]");
    picker.files = [new File(["pending file"], kind === "photo" ? "test.jpg" : "test.mp3")];
    picker.fire("change");
    await settle();
    assert.equal(page.requests.length, 1);
    assert.equal(page.local.at(-1).pending[0].kind, kind);
    assert.equal(page.find("[data-editor-fields]").disabled, true);
    await page.saved(0);
    const upload = page.requests[1].body;
    assert.equal(upload.get("target"), kind);
    assert.equal(upload.get("media").name, picker.files[0].name);
    assert.equal(upload.get("revision"), "1");
    await page.saved(1);
    assert.equal(page.find("[data-photo-hint]").hidden, true);
    assert.equal(page.local.at(-1).pending.length, 0);
    assert.equal(page.find("[data-editor-fields]").disabled, false);
}

async function testBackAndFailedSave() {
    const page = editor();
    const back = page.find("[data-editor-back]");
    assert.ok(!back.fire("click").defaultPrevented);
    page.type("Keep this draft");
    assert.ok(back.fire("click").defaultPrevented);
    await settle();
    assert.deepEqual(page.navigation, []);
    assert.equal(page.requests[0].url, "/draft");
    page.requests[0].reply({}, 400);
    await settle();
    assert.deepEqual(page.navigation, []);
    assert.equal(page.local.at(-1).dirty, true);
    assert.equal(page.find("[data-editor-retry]").hidden, false);
    page.find("[data-editor-retry]").fire("click");
    await settle();
    assert.equal(JSON.parse(page.requests[1].body.get("state")).text, "Keep this draft");
    await page.saved(1);
    page.type("Latest draft");
    await page.autosave();
    assert.ok(back.fire("click").defaultPrevented);
    await page.saved(2);
    assert.equal(page.requests.length, 3);
    assert.deepEqual(page.navigation, ["/posts"]);
}

async function testRefusedMediaLeavesPickerUsable(kind) {
    const page = editor("story");
    const picker = page.find(`[data-${kind}-picker]`);
    picker.files = [new File(["bad"], "broken.txt")];
    picker.fire("change");
    await settle();
    page.requests[0].reply({ error: "invalid_" + kind }, 400);
    await settle();
    assert.equal(page.find("[data-editor-status]").textContent, "invalid_" + kind);
    assert.equal(page.find("[data-editor-fields]").disabled, false);
    assert.equal(page.find("[data-editor-retry]").hidden, true);
    assert.equal(page.local.at(-1).pending.length, 0);
    picker.files = [new File(["replacement"], kind === "photo" ? "image.png" : "music.mp3")];
    picker.fire("change");
    await settle();
    assert.equal(page.requests[1].body.get("media").name, picker.files[0].name);
}

async function testFailedSaveBeforeUpload() {
    const page = editor();
    page.type("Keep title and photo");
    await page.autosave();
    const picker = page.find("[data-photo-picker]");
    picker.files = [new File(["photo"], "sample.jpg")];
    picker.fire("change");
    page.requests[0].reply({}, 400);
    await settle();
    assert.equal(page.local.at(-1).pending.length, 1);
    assert.equal(page.find("[data-editor-retry]").hidden, false);
    page.find("[data-editor-retry]").fire("click");
    await settle();
    assert.equal(page.requests[1].body.get("media").name, "sample.jpg");
    assert.equal(JSON.parse(page.requests[1].body.get("state")).text, "Keep title and photo");
    await page.saved(1);
    assert.equal(page.local.at(-1).pending.length, 0);
    assert.equal(page.local.at(-1).dirty, false);
}

async function testUncertainPublication() {
    const page = editor();
    page.type("Check delivery");
    page.form.fire("submit");
    await settle();
    await page.saved(0);
    page.requests[1].reject(new Error("Lost reply"));
    await settle();
    page.requests[2].reject(new Error("Unavailable"));
    await settle();
    assert.equal(page.find("[data-editor-fields]").disabled, true);
    assert.equal(page.find("[data-editor-retry]").textContent, "checkResult");
    page.form.fire("submit");
    page.find("[data-editor-retry]").fire("click");
    await settle();
    assert.equal(page.requests[3].url, "/result/" + page.requests[1].body.get("operation"));
    page.requests[3].reply({ kind: "publish", post: 0, url: "/posts/1/edit" });
    await settle();
    assert.equal(page.requests.filter(request => request.url === "/publish").length, 1);
    assert.deepEqual(page.navigation, ["/posts/1/edit"]);
}

function testScreenHints() {
    for (const withScreens of [false, true]) {
        const find = controls();
        const root = find("[data-recipients]");
        const screen = find("[data-screen-mode]");
        const notice = find("[data-screen-notice]");
        const removed = find("[data-screen-removed]");
        removed.hidden = true;
        const preset = find("[data-screen-preset]");
        const shared = find("[data-shared]");
        const state = { screens: "both", recipients: { version: 0, devices: [], shared: false } };
        Object.assign(notice.dataset, { choose: "Choose", empty: "Connect", filtered: "Switch", check: "Review" });
        screen.dataset.screenMode = "tv";
        screen.value = "first";
        screen.closest = () => find("label");
        root.querySelectorAll = () => withScreens ? [screen] : [];
        const context = vm.createContext({ structuredClone });
        vm.runInContext(script("admin_recipients"), context);
        const recipients = context.setupRecipients(root, () => state, () => {});
        recipients.render();
        assert.equal(notice.textContent, withScreens ? "Choose" : "Connect");
        assert.equal(notice.classes.has("form-error"), false);
        assert.equal(recipients.valid(), false);
        assert.equal(preset.hidden, true);
        assert.equal(shared.checked, false);
        shared.checked = true;
        root.fire("change", shared);
        assert.equal(recipients.valid(), true);
        assert.equal(preset.hidden, true);
        shared.checked = false;
        root.fire("change", shared);
        if (withScreens) {
            screen.checked = true;
            root.fire("change", screen);
            assert.equal(notice.hidden, true);
            assert.equal(recipients.valid(), true);
            assert.equal(recipients.previewMode(), "tv");
            assert.equal(preset.hidden, true);
            state.screens = "kiosk";
            recipients.filter();
            assert.equal(removed.hidden, false);
            assert.equal(recipients.previewMode(), "kiosk");
            assert.equal(notice.textContent, "Switch");
            assert.equal(recipients.valid(), false);
            state.screens = "both";
            recipients.filter();
            assert.equal(removed.hidden, false);
            assert.equal(screen.checked, false);
            root.fire("change", screen);
            assert.equal(removed.hidden, true);
        }
        state.recipients.devices = ["revoked"];
        recipients.render();
        assert.equal(notice.textContent, "Review");
        assert.equal(notice.classes.has("form-error"), true);
        assert.equal(recipients.valid(), false);
        assert.equal(preset.hidden, false);
    }
}

async function testPreview() {
    const find = controls();
    const dialog = find("[data-admin-preview-modal]");
    dialog.showModal = () => { dialog.open = true; };
    const sound = find("[data-preview-sound]");
    const status = find("[data-preview-status]");
    const frame = find("iframe");
    const expand = find("[data-preview-expand]");
    expand.dataset = { expand: "Expand", collapse: "Restore" };
    sound.dataset = { enable: "Enable", mute: "Mute", failed: "Unavailable" };
    status.dataset = { loading: "Loading", failed: "Failed" };
    const context = vm.createContext({
        URL, document: find("document"), location: { href: "http://localhost/" },
        CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options.detail; } },
    });
    vm.runInContext(script("admin_event_preview"), context);
    for (const audio of ["", "track.mp3"]) {
        context.showPostPreview("/posts/1/preview/kiosk");
        assert.equal(sound.hidden, true);
        frame.contentDocument = find("frame");
        frame.contentDocument.documentElement = find("html");
        find("[data-preview-snapshot]").dataset.previewSnapshot = JSON.stringify({ events: [{ story_audio: audio }] });
        frame.fire("load");
        assert.equal(status.textContent, "");
        assert.equal(sound.hidden, !audio);
    }
    const page = frame.contentDocument;
    const commands = [];
    function report(state) {
        page.documentElement.dataset.previewSound = state;
        page.fire("kiosk-preview-audio");
    }
    frame.contentWindow = { dispatchEvent(event) {
        assert.equal(event.type, "kiosk-preview-sound");
        commands.push(event.detail.muted);
        report(event.detail.muted ? "muted" : "enabled");
    } };
    assert.equal(sound.textContent, "Enable");
    sound.fire("click");
    assert.equal(sound.textContent, "Mute");
    sound.fire("click");
    assert.equal(sound.textContent, "Enable");
    assert.deepEqual(commands, [false, true]);
    report("blocked");
    assert.equal(sound.textContent, "Enable");
    assert.equal(status.textContent, "Unavailable");
    sound.fire("click");
    assert.equal(status.textContent, "");
    report("failed");
    assert.equal(sound.textContent, "Unavailable");
    assert.equal(sound.disabled, true);
    await expand.handlers.click();
    assert.equal(expand.textContent, "Restore");
    await expand.handlers.click();
    assert.equal(expand.textContent, "Expand");
    context.selectPostPreview("tv");
    assert.equal(sound.hidden, true);
    frame.contentDocument = find("new frame");
    frame.contentDocument.documentElement = find("new html");
    frame.fire("load");
    report("enabled");
    assert.equal(sound.disabled, false);
    assert.equal(sound.textContent, "Enable");
    frame.contentDocument = { querySelector: () => null };
    frame.fire("load");
    assert.equal(status.textContent, "Failed");
}

async function testEditor() {
    testScreenHints();
    await testPreview();
    await testPublishedEditor();
    await testConcurrentEdits();
    await testUploadDuringSave("photo");
    await testUploadDuringSave("audio");
    await testRefusedMediaLeavesPickerUsable("photo");
    await testRefusedMediaLeavesPickerUsable("audio");
    await testFailedSaveBeforeUpload();
    await testBackAndFailedSave();
    await testUncertainPublication();
    console.log("Recipient guidance, previews, editor saves, media queues, draft navigation and publication receipts passed.");
}

testEditor().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
