"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const {runInNewContext} = require("node:vm");
const script = readFileSync(join(__dirname, "../kiosk/maintenance/static/mvp_feed_admin.js"), "utf8");

class Element {
  constructor(value = "") {
    this.value = value;
    this.children = [];
    this.listeners = new Map();
  }
  addEventListener(type, handler) { this.listeners.set(type, handler); }
  emit(type) { return this.listeners.get(type)({target: this, preventDefault() {}}); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  querySelectorAll() { return this.children.flatMap(node => [node, ...(node.children || [])]).filter(node => node.type === "button"); }
  focus() { this.focused = true; }
}

function setup(api) {
  const nodes = new Map();
  const el = id => {
    if (!nodes.has(id)) nodes.set(id, new Element());
    return nodes.get(id);
  };
  const form = el("feed-draft");
  for (const [name, value] of Object.entries({title: "", description: "", tags: "", order: "0", media: ""})) {
    form[name] = new Element(value);
  }
  form.elements = [form.title, form.description, form.tags, form.order, form.media, el("feed-ready"), el("feed-new")];
  for (const name of ["title", "description", "tags", "order", "media"]) form.elements[name] = form[name];
  const window = {};
  runInNewContext(script, {el, api, window, setVisible() {}, document: {
    createElement: () => new Element(),
    createTextNode: (textContent) => ({textContent}),
  }});
  window.refreshMvpFeed({authenticated: true, state: "active", trusted: true, user: {id: "admin"}, admin: true, pages_editor: true});
  form.title.value = "Draft";
  return {el, form};
}

test("saving freezes the submitted draft and a list refresh error preserves save success", async () => {
  let release, posted;
  const response = new Promise(resolve => { release = resolve; });
  let reads = 0;
  const {el, form} = setup((path, value) => {
    if (path === "/api/drafts") {
      if (++reads === 1) return {objects: []};
      throw new Error("offline");
    }
    posted = value;
    return response;
  });
  const done = form.emit("submit");
  assert.ok(form.title.disabled);
  assert.ok(form.media.disabled);
  assert.ok(el("feed-ready").disabled);
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(posted.payload.title, "Draft");
  release({version_number: 1});
  await done;
  assert.equal(form.title.disabled, false);
  assert.equal(el("feed-ready").disabled, false);
  assert.match(el("feed-state").textContent, /Черновик сохранён.*Не удалось обновить/);
});

test("Ready is single flight and a refusal leaves the saved draft available for retry", async () => {
  let fail, calls = 0;
  const response = new Promise((resolve, reject) => { fail = reject; });
  const {el, form} = setup((path) => {
    if (path === "/api/drafts") return {objects: []};
    if (path === "/api/feed/draft") return {version_number: 2};
    calls += 1;
    return calls === 1 ? response : {};
  });
  await form.emit("submit");
  const ready = el("feed-ready");
  const done = ready.emit("click");
  assert.equal(ready.disabled, true);
  await ready.emit("click");
  assert.equal(calls, 1);
  fail(new Error("draft_version_conflict"));
  await done;
  assert.equal(form.title.value, "Draft");
  assert.equal(ready.disabled, false);
  await ready.emit("click");
  assert.equal(calls, 2);
  assert.equal(ready.disabled, true);
});

test("screen configuration requires an explicit in-page confirmation", async () => {
  const calls = [];
  const {el} = setup((path) => { calls.push(path); return {targets: 2}; });
  const confirmation = el("feed-configure-confirmation");
  const configure = el("feed-configure");
  assert.equal(confirmation.hidden, true);
  configure.emit("click");
  assert.equal(confirmation.hidden, false);
  assert.equal(calls.length, 0);
  el("feed-configure-cancel").emit("click");
  assert.equal(confirmation.hidden, true);
  configure.emit("click");
  await el("feed-configure-apply").emit("click");
  assert.deepEqual(calls, ["/api/feed/configure"]);
  assert.equal(confirmation.hidden, true);
  assert.match(el("feed-state").textContent, /2/);
});
