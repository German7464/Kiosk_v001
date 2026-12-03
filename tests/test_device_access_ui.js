"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {createContext, runInContext} = require("node:vm");
const test = require("node:test");
const source = readFileSync(join(__dirname, "../kiosk/maintenance/static/device_access.js"), "utf8");

class Element {
  constructor() {
    this.dataset = {};
    this.attrs = {};
    this.children = [];
    this.listeners = new Map();
    this.checked = false;
    this.value = "";
    this.selectionStart = 0;
  }
  addEventListener(type, handler) { this.listeners.set(type, handler); }
  emit(type, fields = {}) {
    return this.listeners.get(type)({target: this, currentTarget: this, preventDefault() {}, ...fields});
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.append(child); }
  replaceChildren(...children) { this.children = children; }
  setSelectionRange(start) { this.selectionStart = start; }
}

function setup() {
  const nodes = new Map();
  const calls = [];
  const messages = [];
  const el = id => {
    if (!nodes.has(id)) nodes.set(id, new Element());
    return nodes.get(id);
  };
  const window = {};
  const api = async (path, value) => {
    calls.push({path, value});
    if (path.endsWith("state")) return {connected: false, saved: []};
    if (path.endsWith("review")) return {
      id: "request",
      label: "Screen A",
      device_id: "screen",
      device: "screen",
      group: "site",
      modes: ["kiosk", "tv"],
    };
    if (path.endsWith("approve")) return {state: "approved"};
    throw new Error(path);
  };
  const context = createContext({
    api, el, window, clearTimeout() {}, navigator: {userAgent: "Android"},
    uiText: (_en, ru) => ru, message: value => messages.push(value),
    setVisible: (id, value) => { el(id).visible = value; },
    document: {
      body: {dataset: {kioskApp: "publication-v1"}},
      createElement: () => new Element(),
      createTextNode: textContent => ({textContent}),
    },
  });
  const run = script => runInContext(script, context);
  run(source);
  return {calls, el, messages, run, window};
}

const actor = (id, roles = {}) => ({state: "active", authenticated: true, trusted: true, user: {id}, ...roles});

test("the navigation starts with each role's task and keeps screen and settings access", async () => {
  const {el, window} = setup();
  await window.refreshDeviceAccess(actor("editor", {pages_editor: true}));
  const grid = el("workspace-grid");
  assert.equal(grid.dataset.activeArea, "feed");
  assert.equal(el("mvp-area-feed").attrs["aria-pressed"], "true");
  assert.equal(el("mvp-pages-panel").visible, true);
  el("mvp-area-settings").emit("click");
  await window.refreshDeviceAccess(actor("editor", {pages_editor: true}));
  assert.equal(grid.dataset.activeArea, "settings");
  await window.refreshDeviceAccess(actor("viewer"));
  assert.equal(grid.dataset.activeArea, "screens");
  assert.equal(el("mvp-area-feed").visible, false);
  assert.equal(el("mvp-pages-panel").visible, false);
  el("mvp-area-settings").emit("click");
  assert.equal(grid.dataset.activeArea, "settings");
});

test("the masked manual field preserves all three code protocols", async () => {
  const {calls, el, run} = setup();
  const input = el("device-access-code");
  for (const [typed, display, canonical, route] of [
    ["07 k7xm", "07K-7XM", "07K7XM", "onboarding/review"],
    ["00123 45678", "0012345678", "0012345678", "review"],
    ["010203-04050678", "01020304050678", "01020304050678", "onboarding/review"],
  ]) {
    input.value = typed;
    input.selectionStart = typed.length;
    input.emit("input");
    assert.equal(input.value, display);
    assert.equal(input.selectionStart, display.length);
    await run("reviewAccess(el('device-access-code').value)");
    assert.equal(calls.at(-1).path, "/api/device-access/" + route);
    assert.equal(calls.at(-1).value.code, canonical);
  }
  await assert.rejects(run("reviewAccess('07K-7X')"), /Введите полный код/);
  assert.equal(calls.length, 3);
});

test("scanning preserves the exact request id and still awaits an explicit click", async () => {
  const {calls, el, messages, window} = setup();
  await window.refreshDeviceAccess(actor("publisher", {page_publish: true}));
  const requestId = "0123456789abcdef0123456789abcdef";
  window.kioskDeviceAccessScan("KIOSK JOIN 2\n" + requestId + "\n07K7XM");
  await new Promise(resolve => setImmediate(resolve));
  const box = el("device-access-decision");
  assert.equal(el("workspace-grid").dataset.activeArea, "screens");
  assert.equal(calls.at(-1).path, "/api/device-access/onboarding/review");
  assert.equal(calls.at(-1).value.code, "07K7XM");
  assert.equal(calls.at(-1).value.id, requestId);
  assert.equal(box.children[1].children[0].checked, false);
  assert.equal(calls.length, 2);
  await box.children[2].emit("click");
  assert.equal(calls.at(-1).path, "/api/device-access/onboarding/approve");
  assert.equal(calls.at(-1).value.allow_login, false);
  assert.match(messages.at(-1), /Устройство подтверждено/);
  await window.refreshDeviceAccess(actor("viewer", {trusted: false}));
  const before = calls.length;
  window.kioskDeviceAccessScan("KIOSK JOIN 2\n" + requestId + "\n07K7XM");
  assert.equal(calls.length, before);
});
