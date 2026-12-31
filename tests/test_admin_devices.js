const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function page(action, android) {
    const pairing = ["review", "approve"].includes(action);
    const target = action === "end" ? "/admin/sessions/action" : pairing ? "/admin/screens/pair" : "/admin/screens";
    const button = { disabled: false, textContent: "Submit" };
    const password = { value: "fixture" };
    const attributes = new Map();
    if (action !== "create") attributes.set("action", target);
    const listeners = new Map();
    const on = (name, callback) => {
        if (!listeners.has(name)) listeners.set(name, []);
        listeners.get(name).push(callback);
    };
    const targets = [];
    const form = {
        method: "post", action: { name: "action", value: action },
        enctype: action === "review" ? "multipart/form-data" : "application/x-www-form-urlencoded",
        addEventListener(name, callback) { if (name === "submit") targets.push(callback); },
        getAttribute: name => attributes.get(name),
        setAttribute: (name, value) => attributes.set(name, value),
        removeAttribute: name => attributes.delete(name),
        querySelector: name => name === "button" ? button : null,
        querySelectorAll: name => name === "input[type=password]" && !pairing ? [password] : [],
        matches: selector => selector === ".screen-directory form:not([data-failure])",
    };
    const panel = { querySelector: () => form, dataset: { wait: "Pending" } };
    const document = {
        documentElement: { lang: "en" },
        querySelector: name => name === "[data-pairing]" ? panel : null,
        querySelectorAll: name => name.startsWith(".screen-directory form") ? [form] : [],
    };
    const requests = [];
    const destinations = [];
    const alerts = [];
    const context = vm.createContext({
        document, addEventListener: on, URLSearchParams,
        location: { pathname: "/admin/screens", assign: url => destinations.push(url), replace: url => destinations.push(url) },
        alert: message => alerts.push(message),
        FormData: class extends FormData {
            constructor(source) {
                super();
                assert.equal(source, form);
                this.set("action", action);
                this.set("csrf_token", "fixture-token");
                if (!pairing) this.set("password", password.value);
            }
        },
        fetch: () => { throw new Error("Unexpected request"); },
    });
    context.window = context;
    const load = name => vm.runInContext(fs.readFileSync(path.join(__dirname, "..", name), "utf8"), context);
    if (android) {
        load("android/assets/management.js");
        context.fetch = (url, options) => new Promise((resolve, reject) => {
            requests.push({ url, ...options, resolve, reject });
        });
    }
    load("kiosk/static/js/" + (pairing ? "admin_pairing" : "admin_devices") + ".js");
    function submit() {
        const event = { target: form, submitter: button, defaultPrevented: false,
            preventDefault() { this.defaultPrevented = true; } };
        const done = Promise.all([...targets, ...(listeners.get("submit") || [])].map(handler => handler(event)));
        return { prevented: event.defaultPrevented, done };
    }
    function busy(value) {
        assert.equal(button.disabled, value);
        assert.equal(attributes.has("aria-busy"), value);
    }
    return { target, submit, busy, requests, destinations, alerts, password, form, button,
        restore: () => listeners.get("pageshow").forEach(callback => callback()) };
}

async function check(action) {
    const app = page(action, true);
    const first = app.submit();
    assert.equal(first.prevented, true);
    assert.equal(app.requests.length, 1, action + " must reach the Android adapter");
    app.busy(true);
    assert.equal(app.submit().prevented, true);
    assert.equal(app.requests.length, 1);
    const request = app.requests[0];
    assert.equal(request.method, "POST");
    assert.equal(request.url, app.target);
    assert.ok(request.body instanceof (action === "review" ? FormData : URLSearchParams));
    assert.equal(request.body.get("action"), action);
    assert.equal(request.body.get("csrf_token"), "fixture-token");
    if (action === "create") assert.equal(request.body.get("password"), "fixture");
    request.reject(new Error("Offline"));
    await first.done;
    assert.equal(app.alerts.length, 1);
    app.busy(false);
    if (action === "create") assert.equal(app.password.value, "");
    app.password.value = "retry";
    const retry = app.submit();
    assert.equal(app.requests.length, 2);
    if (action === "create") assert.equal(app.requests[1].body.get("password"), "retry");
    const header = action === "review" ? "X-Axis-Document" : "X-Axis-Location";
    app.requests[1].resolve({ headers: new Map([[header, app.target]]) });
    await retry.done;
    assert.deepEqual(app.destinations, [app.target]);

    const browser = page(action, false);
    assert.equal(browser.submit().prevented, false);
    browser.busy(true);
    assert.equal(browser.submit().prevented, true);
    browser.restore();
    browser.busy(false);
    assert.equal(browser.button.textContent, "Submit");
    assert.equal(browser.submit().prevented, false);
}

Promise.all(["create", "review", "approve", "end"].map(check)).then(() => {
    console.log("Screen management and pairing submissions, duplicate protection and Android retry passed.");
}).catch(error => { console.error(error); process.exitCode = 1; });
