const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { webcrypto } = require("node:crypto");

const source = fs.readFileSync(path.resolve(__dirname, "../kiosk/static/js/admin_maintenance.js"), "utf8");

function page(reviewed) {
    const timers = [];
    const elements = new Map();
    const labels = Object.fromEntries(["offline", "signIn", "reload", "retentionError", "preparing", "done", "cancelled"]
        .map(key => [key, key]));
    const actions = {};
    let reloads = 0;
    const element = key => {
        if (!elements.has(key)) elements.set(key, {
            hidden: true, isConnected: true,
            addEventListener(type, fn) { actions[key + type] = fn; },
            focus() { document.activeElement = this; },
        });
        return elements.get(key);
    };
    const dialog = Object.assign(element("[data-admin-maintenance]"), {
        dataset: { status: "/admin/update/status" }, open: false, querySelector: element,
        showModal() { this.open = true; }, close() { this.open = false; },
    });
    const document = {
        querySelector: element, querySelectorAll: () => [], activeElement: element("field"),
        getElementById: () => ({ textContent: JSON.stringify(labels) }), addEventListener() {},
    };
    const context = {
        document, window: {}, crypto: webcrypto, URL, AbortSignal,
        location: { href: "https://localhost/admin/posts", reload() { reloads++; } },
        sessionStorage: { getItem() {}, removeItem() {}, setItem() {} },
        localStorage: { getItem() { return reviewed; }, setItem(_, value) { reviewed = value; } },
        setTimeout(task) { timers.push(task); },
    };
    vm.runInNewContext(source, context);
    const editor = { freeze: async () => true, hasWork: () => true, resume() {}, reconcile: async () => true };
    context.window.kioskMaintenance.attach(editor);
    async function poll(result) {
        assert.equal(timers.length, 1);
        context.fetch = async () => {
            if (result === null) throw new Error("offline");
            if (typeof result === "number") return { status: result };
            return { status: 200, ok: true, json: async () => ({
                version: "1", build: "lab", ready: true, protocol: 1, state: "idle", ...result,
            }) };
        };
        await timers.shift()();
    }
    function check(title, canContinue = false) {
        assert.equal(dialog.open, Boolean(title));
        assert.equal(Boolean(element("main").inert), Boolean(title));
        if (title) {
            assert.equal(element("[data-update-title]").textContent, title);
            assert.equal(element("[data-update-continue]").hidden, !canContinue);
        } else assert.equal(document.activeElement, element("field"));
    }
    async function disconnect() {
        await poll({});
        await poll(null);
        check(null);
        await poll(null);
        check("offline");
    }
    return { poll, check, disconnect, editor, reloads: () => reloads, proceed: () => actions["[data-update-continue]click"]() };
}

async function test() {
    for (const result of [{}, { id: "seen", state: "installed" }, { id: "ignored", state: "cancelled" }]) {
        const tab = page("seen");
        await tab.disconnect();
        await tab.poll(result);
        tab.check(null);
        assert.equal(tab.reloads(), 0);
    }
    for (const response of [401, 403, { protocol: 2 }, { build: "different" }]) {
        const tab = page();
        await tab.disconnect();
        await tab.poll(response);
        const reason = typeof response === "number" ? "signIn" : "reload";
        tab.check(reason, true);
        await tab.poll(null);
        await tab.poll(null);
        await tab.poll({});
        tab.check(reason, true);
        tab.editor.freeze = async () => false;
        await tab.proceed();
        tab.check(reason);
        assert.equal(tab.reloads(), 0);
    }
    const tab = page();
    await tab.disconnect();
    await tab.poll({ ready: false, state: "draining", id: "update" });
    tab.check("preparing");
    await tab.poll(null);
    await tab.poll(null);
    tab.check("preparing");
    await tab.poll({ id: "update", state: "cancelled" });
    tab.check("cancelled", true);
    await tab.proceed();
    tab.check(null);
    const expired = page();
    await expired.poll({});
    await expired.poll({ ready: false, state: "draining", id: "update" });
    expired.check("preparing");
    await expired.poll(401);
    expired.check("signIn", true);
    expired.editor.freeze = async () => false;
    await expired.proceed();
    await expired.poll(401);
    expired.check("signIn");
    assert.equal(expired.reloads(), 0);
    const completed = page();
    await completed.disconnect();
    await completed.poll({ id: "fresh", state: "installed" });
    completed.check("done", true);
    for (const result of [{ id: "new", state: "installed", build: "new" },
                          { id: "back", state: "restored", protocol: 2 }]) {
        for (const saved of [true, false]) {
            const changed = page();
            await changed.disconnect();
            await changed.poll(result);
            await changed.poll(result);
            changed.check("reload", true);
            let freezes = 0;
            changed.editor.freeze = async () => { freezes++; return saved; };
            await changed.proceed();
            assert.equal(freezes, 1);
            assert.equal(changed.reloads(), Number(saved));
            if (!saved) {
                await changed.poll(result);
                changed.check("reload");
            }
        }
    }
}

test().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
