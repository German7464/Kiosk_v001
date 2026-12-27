const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = fs.readFileSync(path.resolve(__dirname, "../kiosk/static/js/admin_delivery.js"), "utf8");

function page() {
    const note = {
        hidden: true, textContent: "Check playback",
        dataset: {
            version: "23", selected: "2", applied: "0", progress: "{applied}/{selected}",
            deliveryRead: "/admin/screens?event=5&delivery=23", changed: "Changed", offline: "Offline", signIn: "Sign in",
        },
    };
    const count = { textContent: "0/2" };
    const banner = { textContent: "Published" };
    const form = { dispatchEvent(event) { this.action = event.type; } };
    const listeners = {};
    const timers = new Map();
    const addEventListener = (key, fn) => { listeners[key] = fn; };
    const document = {
        hidden: false, addEventListener,
        querySelector: name => ({
            "[data-delivery-read]": note, "[data-delivery-count]": count,
            "[data-publication-status]": banner, "[data-story-editor]": form,
        })[name],
    };
    const context = {
        document, window: { addEventListener }, AbortController, Event,
        setTimeout(handler, delay) { timers.set(handler, delay); return handler; },
        clearTimeout(handler) { timers.delete(handler); },
    };
    vm.runInNewContext(script, context);
    function poll(reply) {
        assert.equal(timers.size, 1);
        const [task] = timers.keys();
        context.fetch = async (url, options) => {
            assert.equal(url, note.dataset.deliveryRead);
            assert.equal(options.cache, "no-store");
            assert.equal(options.mode, "same-origin");
            assert.equal(options.redirect, "error");
            return reply;
        };
        timers.delete(task);
        return task();
    }
    return { note, count, banner, form, timers, listeners, document, poll };
}

function response(applied, version = 23, selected = 2) {
    return { ok: true, status: 200, json: async () => ({ applied, selected, version }) };
}

async function test() {
    const open = page();
    await open.poll(response(1));
    assert.equal(open.count.textContent, "1/2");
    await open.poll({ ok: false, status: 503 });
    assert.equal(open.note.textContent, "Offline");
    assert.equal(open.count.textContent, "1/2");
    await open.poll(response(2));
    assert.equal(open.note.hidden, true);
    assert.equal(open.count.textContent, "2/2");
    assert.equal(open.timers.size, 0);
    open.listeners.pageshow({ persisted: true });
    assert.equal(open.timers.size, 0);
    for (const change of [response(1, 24), response(1, 23, 1), response(3), { status: 404 }, { status: 409 }, { status: 403 }, { status: 401 }]) {
        const previous = page();
        await previous.poll(change);
        assert.equal(previous.banner.textContent, [401, 403].includes(change.status) ? "Sign in" : "Changed");
        assert.equal(previous.form.action, "delivery-changed");
        assert.equal(previous.timers.size, 0);
    }
    const paused = page();
    let resume;
    const pending = paused.poll(new Promise(resolve => { resume = resolve; }));
    paused.document.hidden = true;
    paused.listeners.visibilitychange();
    resume(response(2));
    await pending;
    assert.equal(paused.count.textContent, "0/2");
    assert.equal(paused.timers.size, 0);
    paused.document.hidden = false;
    paused.listeners.visibilitychange();
    await paused.poll(response(1));
    paused.listeners.pagehide();
    assert.equal(paused.timers.size, 0);
}

test().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
