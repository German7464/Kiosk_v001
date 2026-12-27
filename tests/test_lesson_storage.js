const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = fs.readFileSync(path.resolve(__dirname, "../kiosk/static/js/desktop_training.js"), "utf8");
const settle = () => new Promise(resolve => setImmediate(resolve));

function fixture(chapters = {}) {
    const nodes = new Map(), requests = [], controls = [];
    const state = { configured: false };
    const make = (tag, textContent) => {
        const node = {
            tag, textContent, dataset: {}, hidden: false, children: [],
            append(...items) { this.children.push(...items); },
            replaceChildren() { this.children = []; },
            before(...items) { this.preceding = items; },
            after(...items) { this.following = items; },
            addEventListener(type, handler, options) {
                this[type] = () => {
                    if (!this.disabled && !options?.signal?.aborted) handler({ preventDefault() {} });
                };
            },
            setAttribute(key, value) { this[key] = value; },
            focus() { state.focus = this; },
            getClientRects() { return [{}]; },
        };
        controls.push(node);
        return node;
    };
    const byId = id => {
        if (!nodes.has(id)) nodes.set(id, make("div", id));
        return nodes.get(id);
    };
    byId("training-data").textContent = JSON.stringify({ chapters: {
        site: ["role"], pairing: [], launcher: [], playback: [], support: [], ...chapters,
    } });
    byId("verifyGroup").querySelectorAll = () => [byId("[data-action=confirm]"), byId("[data-action=cancel]")];
    byId("lessons").hidden = true;
    const Desktop = {
        byId, make, state,
        text: new Proxy({}, { get: (_, key) => key }),
        show(id, visible) { byId(id).hidden = !visible; },
        course(active) { byId("lessons").hidden = !active || !!state.form; state.practice = null; },
        practice(model) { byId("lessons").hidden = true; state.practice = model; },
    };
    const context = {
        window: {}, Desktop, AbortController, crypto: require("node:crypto").webcrypto,
        document: { querySelector: byId },
        DesktopPresentation: { lessonOrder: items => items, hint() {} },
        TrainingSettings: { labels: {} },
        TrainingSpotlight: { show: () => () => {} },
        TrainingHelp: { watch() {} },
        axisAction(action, data) {
            const body = JSON.parse(JSON.stringify(data));
            return new Promise((resolve, reject) => requests.push({ action, body, resolve, reject }));
        },
    };
    vm.runInNewContext(script, context);
    const training = context.window.DesktopTraining;
    training.initialize({});
    const command = name => controls.findLast(node => node.dataset.command === name);
    return { byId, command, requests, state, training };
}

test("the final result waits for acknowledgement, then retries the unsaved step once", async () => {
    const { byId, command, requests, state } = fixture();
    byId("takeTour").click();
    await settle();
    requests[0].resolve(true);
    await settle();
    byId("#create").click();
    await settle();
    const [status, retry] = byId("courseResult").preceding;
    assert.equal(status.textContent, "lessonSaving");
    assert.equal(byId("courseResult").hidden, true);
    assert.equal(byId("courseStats").hidden, true);
    assert.equal(byId("leave").disabled, true);
    assert.equal(byId("realSetup").hidden, true);
    requests[1].resolve(false);
    await settle();
    assert.equal(status.textContent, "lessonSaveFailed");
    assert.equal(state.focus, retry);
    assert.equal(retry.hidden, false);
    assert.equal(byId("courseResult").hidden, true);
    retry.click();
    command("retry-save").click();
    await settle();
    assert.equal(requests.length, 3);
    assert.equal(requests[2].action, "lesson");
    assert.deepEqual(requests[2].body, requests[1].body);
    assert.deepEqual(requests[2].body.training.done, ["role"]);
    requests[2].resolve(true);
    await settle();
    assert.equal(status.hidden, true);
    assert.equal(retry.hidden, true);
    assert.equal(byId("courseResult").textContent, "completedCourse");
    assert.equal(byId("courseResult").hidden, false);
    assert.equal(byId("courseStats").hidden, false);
    assert.equal(byId("realSetup").hidden, false);
    assert.equal(byId("leave").disabled, false);
});

test("a failed request pauses the queue and later actions keep their order", async () => {
    const { byId, command, requests } = fixture();
    byId("takeTour").click();
    byId("#create").click();
    await settle();
    requests[0].reject(new Error("offline"));
    await settle();
    assert.equal(requests.length, 1);
    const retry = command("retry-save");
    assert.equal(retry.hidden, false);
    retry.click();
    await settle();
    assert.deepEqual(requests[1].body.training.done, []);
    requests[1].resolve(true);
    await settle();
    assert.deepEqual(requests[2].body.training.done, ["role"]);
    assert.equal(byId("courseResult").hidden, true);
    requests[2].resolve(true);
    await settle();
    assert.equal(byId("courseResult").hidden, false);
});

test("a mid-course error keeps the cursor and retry available when returning to the guide", async () => {
    const { byId, command, requests, state } = fixture({ pairing: ["join_display"] });
    byId("takeTour").click();
    await settle();
    requests[0].resolve(true);
    await settle();
    byId("#create").click();
    await settle();
    assert.ok(state.practice);
    requests[1].resolve(false);
    await settle();
    assert.equal(state.practice, null);
    assert.equal(byId("lessons").hidden, false);
    byId("leave").click();
    assert.equal(byId("lessons").hidden, true);
    byId("guide").click();
    assert.equal(byId("continue").disabled, true);
    command("retry-save").click();
    await settle();
    assert.equal(requests[2].body.training.step, "join_display");
    requests[2].resolve(true);
    await settle();
    byId("continue").click();
    await settle();
    assert.equal(requests[3].body.event, "resume");
    assert.equal(requests[3].body.target.step, "join_display");
    requests[3].resolve(true);
    await settle();
});

test("pairing uses two sample requests and accepts only cancel followed by confirm", async () => {
    const { byId, requests, state } = fixture({ site: [], pairing: ["verify", "approval"] });
    byId("takeTour").click();
    const first = state.practice.state.pending;
    assert.match(first.code, /^[A-Z2-9]{3}-[A-Z2-9]{3}$/);
    assert.equal(first.verification, "7c2d9b164ae5d03c62fb2048");
    byId("[data-action=confirm]").click();
    assert.equal(state.practice.state.pending, first);
    byId("[data-action=cancel]").click();
    const next = state.practice.state.pending;
    assert.notEqual(first.code, next.code);
    assert.match(next.code, /^[A-Z2-9]{3}-[A-Z2-9]{3}$/);
    assert.equal(first.verification, next.verification);
    byId("[data-action=confirm]").click();
    for (let index = 0; index < 3; index++) {
        await settle();
        assert.equal(requests[index].action, "lesson");
        requests[index].resolve(true);
    }
    await settle();
    assert.deepEqual(requests[2].body.training.done, ["verify", "approval"]);
});

test("skip all can be retried before returning to setup", async () => {
    const { byId, command, requests } = fixture();
    byId("guide").click();
    byId("skipAll").click();
    await settle();
    assert.equal(requests[0].body.event, "all");
    assert.deepEqual(requests[0].body.training.skipped, ["role"]);
    requests[0].resolve(false);
    await settle();
    assert.equal(byId("lessons").hidden, false);
    command("retry-save").click();
    await settle();
    requests[1].resolve(true);
    await settle();
    assert.equal(byId("lessons").hidden, true);
});

test("a real form preempts the course even when a write is pending", async () => {
    const { byId, state, requests, training } = fixture();
    byId("takeTour").click();
    state.form = { id: "exit" };
    training.stop();
    assert.equal(state.practice, null);
    assert.equal(byId("lessons").hidden, true);
    await settle();
    requests[0].resolve(false);
    await settle();
    assert.equal(byId("lessons").hidden, true);
    state.form = null;
    byId("guide").click();
    const [status, retry] = byId("courseResult").preceding;
    assert.equal(status.textContent, "lessonSaveFailed");
    retry.click();
    await settle();
    requests[1].resolve(true);
    await settle();
    assert.equal(requests[2].body.event, "pause");
    requests[2].resolve(true);
    await settle();
    assert.equal(byId("continue").disabled, false);
});

test("declining the offer keeps the setup form and shows retry in place", async () => {
    const { byId, requests } = fixture();
    byId("noTour").click();
    await settle();
    requests[0].resolve(false);
    await settle();
    assert.equal(byId("lessons").hidden, true);
    const [status, retry] = byId("tourOffer").following;
    assert.equal(status.textContent, "lessonSaveFailed");
    retry.click();
    await settle();
    requests[1].resolve(true);
    await settle();
    assert.equal(status.hidden, true);
    assert.equal(retry.hidden, true);
});
