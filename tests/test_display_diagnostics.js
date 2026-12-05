const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../kiosk/static/js/display_diagnostics.js"), "utf8");

function screen(storage = new Map(), storageFails = false) {
    let online = false;
    let rejectAcknowledgement = false;
    let now = Date.parse("2026-12-05T10:00:00Z");
    let id = 0;
    const timers = new Map();
    const posts = [];
    const received = new Map();
    const context = vm.createContext({
        document: { querySelector: () => ({ content: "fixture-csrf" }) },
        localStorage: {
            getItem(key) { return storage.get(key) ?? null; },
            setItem(key, value) {
                if (storageFails) throw new Error("Quota");
                storage.set(key, value);
            },
        },
        crypto: webcrypto,
        Date: class extends Date { constructor() { super(now); } },
        AbortController,
        window: {
            setInterval() {},
            setTimeout(handler, delay) {
                timers.set(++id, { handler, delay });
                return id;
            },
            clearTimeout(timer) { timers.delete(timer); },
        },
        async fetch(url, request) {
            assert.equal(url, "/api/display/diagnostics");
            if (!online) throw new Error("Offline");
            const body = JSON.parse(request.body);
            posts.push(body);
            if (body.event_id) received.set(body.event_id, body);
            if (rejectAcknowledgement) {
                rejectAcknowledgement = false;
                throw new Error("Acknowledgement lost");
            }
            return { ok: true, status: 204 };
        },
    });
    const client = vm.runInContext(source + '\ncreateDisplayDiagnostics("tv");', context);
    return {
        client, posts, received, storage,
        connect() { online = true; },
        loseAcknowledgement() { rejectAcknowledgement = true; },
        async tick() {
            const next = timers.entries().next().value;
            if (!next) return;
            const [token, { handler, delay }] = next;
            timers.delete(token);
            now += delay;
            await handler();
        },
    };
}

(async () => {
    const first = screen();
    first.client.update(42, 3, 12, 2, 5);
    first.client.pollFailed();
    first.client.pollFailed();
    assert.ok(!first.storage.get("kiosk:diagnostics:tv:pending").includes("connection_lost"));
    first.client.pollFailed();
    first.client.failure("image_failed");
    await first.tick();
    const saved = JSON.parse(first.storage.get("kiosk:diagnostics:tv:pending"));
    assert.equal(saved.queue.length, 5);
    const image = saved.queue.find(event => event.error === "image_failed");
    assert.equal(image.view.slide, 2);

    const reopened = screen(first.storage);
    reopened.client.update(45, 4, 12);
    reopened.connect();
    reopened.loseAcknowledgement();
    reopened.client.pollSucceeded();
    for (let index = 0; index < 9; index++) await reopened.tick();
    assert.equal(reopened.posts[0].event_id, reopened.posts[1].event_id);
    assert.equal(reopened.received.size, 6);
    const retryImage = reopened.received.get(image.event_id);
    assert.equal(retryImage.time, image.time);
    assert.equal(retryImage.view.post, 42);
    const recovery = [...reopened.received.values()].find(event => event.error === "connection_restored");
    assert.equal(recovery.operation, saved.outage);
    assert.equal(reopened.posts.at(-1).view.post, 45);
    assert.equal(reopened.posts[0].device, first.storage.get("kiosk:diagnostics:tv:id"));
    assert.equal(JSON.parse(first.storage.get("kiosk:diagnostics:tv:pending")).queue.length, 0);

    const other = screen();
    assert.notEqual(other.storage.get("kiosk:diagnostics:tv:id"), reopened.posts[0].device);
    for (let index = 0; index < 100; index++) other.client.pollFailed();
    assert.equal(JSON.parse(other.storage.get("kiosk:diagnostics:tv:pending")).queue.length, 48);
    assert.ok(other.storage.get("kiosk:diagnostics:tv:pending").includes("connection_lost"));
    const noStorage = screen(new Map(), true);
    noStorage.client.update(1, 1, 1);
    noStorage.client.failure("image_failed");
    noStorage.connect();
    await noStorage.tick();
    assert.equal(noStorage.posts[0].error, "image_failed");
    console.log("Display identity, offline queue, original timestamps, acknowledgement retries, recovery and quota fallback passed.");
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
