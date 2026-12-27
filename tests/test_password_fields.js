const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const handlers = {};
const listen = (name, action) => { handlers[name] = action; };
const selector = "input[type=checkbox][data-password-toggle]";

function node(tag) {
    return {
        tag, dataset: {}, children: [], checked: false, value: "",
        append(...items) { this.children.push(...items.filter(item => typeof item === "object")); },
        replaceChildren(...items) { this.children = items; },
        descendants() { return this.children.flatMap(child => [child, ...child.descendants()]); },
        matches(query) {
            if (query === selector) return this.type === "checkbox" && Boolean(this.dataset.passwordToggle);
            return query === "details:not([open])" && this.tag === "details" && !this.open;
        },
        querySelectorAll(query) { return this.descendants().filter(item => item.matches(query)); },
        getAttribute(name) { return this[name]; },
        setAttribute(name, value) { this[name] = value; },
        removeAttribute(name) { delete this[name]; },
        setSelectionRange(start, end, direction) { this.selection = [start, end, direction]; },
    };
}

const utility = node("section");
utility.id = "utility";
utility.dataset.showPassword = "Show password";
const document = node("document");
document.createElement = node;
document.append(utility);
document.addEventListener = listen;
document.getElementById = id => document.descendants().find(item => item.id === id);
let sent;
const window = { addEventListener: listen, axisAction: (action, data) => { sent = data; } };
const context = vm.createContext({ window, document });
for (const name of ["admin_password", "axis_utility"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/" + name + ".js"), "utf8"), context);
}

const form = { id: "confirmation", items: [
    { kind: "input", key: "password", show: true, text: "Owner", value: "ignored" },
    { kind: "input", key: "code", show: true, text: "One-time code", value: "" },
    { kind: "button", key: "confirm", text: "Confirm" },
    { kind: "button", key: "back", text: "Back" },
] };
handlers["axis-form"]({ detail: form });
const fields = utility.descendants().filter(item => item.type === "password");
const [password, code] = fields;
const [confirm, back] = utility.descendants().filter(item => item.tag === "button");
const [toggle] = utility.querySelectorAll(selector);
const activeForm = utility.children[0];
password.form = toggle.form = activeForm;
assert.equal(utility.querySelectorAll(selector).length, 1);
assert.equal(toggle["aria-controls"], password.id);
assert.equal(toggle["aria-label"], "Show password · Owner");
assert.equal(password.value, "");
Object.assign(password, { value: "fixture", selectionStart: 1, selectionEnd: 3, selectionDirection: "backward" });

function reveal() {
    toggle.checked = true;
    handlers.change({ target: toggle });
    assert.equal(password.type, "text");
    assert.deepEqual(password.selection, [1, 3, "backward"]);
    assert.equal(code.type, "password");
}

function masked(value) {
    assert.equal(password.type, "password");
    assert.equal(toggle.checked, false);
    assert.equal(password.value, value);
}

for (const event of ["visibilitychange", "submit", "pageshow", "reset"]) {
    reveal();
    document.hidden = event === "visibilitychange";
    handlers[event]({ target: utility.children[0] });
    masked("fixture");
}
reveal();
handlers.submit({ target: activeForm });
masked("fixture");
activeForm.setAttribute("aria-busy", "true");
toggle.checked = true;
handlers.change({ target: toggle });
masked("fixture");
activeForm.removeAttribute("aria-busy");
reveal();
code.value = "1234";
confirm.onclick();
assert.equal(sent.values[0], "fixture");
assert.equal(sent.values[1], "1234");
assert.equal(code.value, "");
masked("");
reveal();
assert.equal(password.value, "");
password.value = "fixture";
reveal();
back.onclick();
masked("");
assert.equal(sent.values[0], "");
for (const close of [() => handlers.pagehide(), () => handlers.toggle({ target: utility }),
    () => handlers["axis-form"]({ detail: null })]) {
    utility.tag = "details";
    password.value = "fixture";
    reveal();
    close();
    masked("");
}
assert.equal(utility.children.length, 0);
console.log("Password visibility, masking, isolated secret controls and cancellation passed.");
