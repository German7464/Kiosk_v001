const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function run() {
    let exits = 0;
    let reply = { success: false, error: "Request expired" };
    let lastRequest;
    let destination;
    let modalOpen = true;
    const element = () => ({ hidden: true, textContent: "", dataset: {}, querySelector: () => null, addEventListener() {}, setAttribute() {}, focus() {} });
    const error = element();
    const password = { value: "test-password", focus() {} };
    const submit = element();
    const form = {
        ...element(), elements: { username: { value: "admin" }, password }, reset() {},
        querySelector(selector) {
            if (selector === "[data-credential-submit]") return submit;
            if (selector === "[data-credential-error]") return error;
            return element();
        },
    };
    const modal = {
        ...element(), dataset: { error: "Invalid password", attempts: "{used} / {remaining}", locked: "{time}" },
        querySelector: selector => selector === "[data-credential-form]" ? form : element(),
        close() { modalOpen = false; },
    };
    const context = vm.createContext({
        AbortSignal,
        location: { hash: "", assign(pathname) { destination = pathname; } },
        sessionStorage: { getItem() { return null; } },
        document: {
            documentElement: {},
            querySelector(selector) {
                if (selector === "[data-kiosk-credentials]") return modal;
                if (selector === 'meta[name="csrf-token"]') return { content: "page-token" };
                return element();
            },
            addEventListener() {},
            fullscreenElement: {},
            exitFullscreen() { exits += 1; },
        },
        window: { setInterval() {} },
        fetch: async (url, options) => {
            lastRequest = { url, options };
            return { json: async () => reply };
        },
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/kiosk_controls.js"), "utf8"), context);
    for (const message of ["Request expired", "Too many password checks"]) {
        reply = { success: false, error: message };
        assert.equal(await vm.runInContext("sendKioskCredentials()", context), false);
        assert.equal(error.textContent, message);
        assert.equal(error.hidden, false);
        assert.equal(password.value, "");
        assert.equal(exits, 0);
    }
    assert.equal(lastRequest.url, "/admin/fullscreen/validate");
    assert.equal(lastRequest.options.method, "POST");
    assert.equal(lastRequest.options.headers["X-CSRF-Token"], "page-token");
    assert.equal(modalOpen, true);
    reply = { success: false, attempts: { used: 3, remaining: 0, retry_after: 10 } };
    await vm.runInContext("sendKioskCredentials()", context);
    assert.equal(error.textContent, "Invalid password");
    assert.equal(submit.disabled, true);
    reply = { success: true };
    assert.equal(await vm.runInContext("sendKioskCredentials()", context), true);
    assert.equal(exits, 1);
    assert.equal(modalOpen, false);
    vm.runInContext('credentialMode = "login"', context);
    reply = { success: true, destination: "/admin" };
    await vm.runInContext("sendKioskCredentials()", context);
    assert.equal(lastRequest.url, "/admin/kiosk/login");
    assert.equal(destination, "/admin");
    assert.equal(exits, 1);
    console.log("Kiosk CSRF header, lock countdown, fullscreen authorization and admin navigation passed.");
}

run().catch(error => { console.error(error); process.exitCode = 1; });
