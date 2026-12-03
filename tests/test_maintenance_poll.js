"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {createContext, runInContext} = require("node:vm");
const test = require("node:test");
const source = readFileSync(join(__dirname, "../kiosk/maintenance/static/maintenance.js"), "utf8");

class Element {
  constructor() {
    this.dataset = {};
    this.children = [];
    this.listeners = new Map();
    this.classList = {toggle() {}};
  }
  addEventListener(type, handler) { this.listeners.set(type, handler); }
  emit(type) { return this.listeners.get(type)(); }
  replaceChildren(...children) { this.children = children; }
  appendChild(element) { this.children.push(element); }
  focus() { this.focused = true; }
}

function setup(fetch) {
  const nodes = new Map();
  const document = new Element();
  document.body = new Element();
  document.body.dataset.kioskApp = "publication-v1";
  document.body.dataset.csrf = "test-csrf";
  document.activeElement = document.body;
  document.hidden = false;
  document.getElementById = id => {
    if (!nodes.has(id)) nodes.set(id, new Element());
    return nodes.get(id);
  };
  document.createElement = () => new Element();
  document.createTextNode = textContent => ({textContent});
  const timers = new Map();
  let nextTimer = 1;
  const context = createContext({
    document, fetch, window: {},
    setTimeout(task, delay) {
      const id = nextTimer++;
      timers.set(id, {task, delay});
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
  });
  const run = script => runInContext(script, context);
  run(source);
  run("state.pagePublish = true");
  return {document, el: document.getElementById, run, timers};
}

const reply = (value, status = 200) => ({ok: status === 200, status, json: async () => value});

test("delivery polling is single flight and distinguishes transfer and activation from contact", async () => {
  const reads = [];
  let resolve;
  const response = new Promise(finish => { resolve = finish; });
  const {document, el, run, timers} = setup((path, options) => {
    reads.push({path, options});
    return response;
  });
  const first = run("loadPageDistribution()");
  await run("loadPageDistribution()");
  assert.equal(reads.length, 1);
  assert.equal(reads[0].path, "/api/page/distribution");
  assert.equal(reads[0].options.method, "GET");
  assert.equal(reads[0].options.body, undefined);
  resolve(reply({activation: {generation: 2, activated: 1, targets: 3, target_status: [
    {device_id: "a", activated: false, last_contact: 1, offline: false,
      transfer: {state: "downloading", completed_bytes: 10, total_bytes: 100}},
    {device_id: "b", activated: true, last_contact: 1, offline: true},
    {device_id: "c", activated: false, last_contact: null, offline: false},
  ]}}));
  await first;
  const rows = el("page-distribution-targets").children.map(item => item.children[0].textContent);
  assert.match(rows[0], /a.*Screen online.*Release downloading.*10 \/ 100/);
  assert.match(rows[1], /b.*Screen offline.*Release activated/);
  assert.match(rows[2], /c.*No contact recorded.*Waiting for download/);
  assert.equal(timers.size, 1);
  assert.equal([...timers.values()][0].delay, 15_000);
  document.hidden = true;
  document.emit("visibilitychange");
  await run("loadPageDistribution()");
  assert.equal(timers.size, 0);
  assert.equal(reads.length, 1);
  document.hidden = false;
  document.emit("visibilitychange");
  assert.equal([...timers.values()][0].delay, 0);
});

test("delivery clears stale data, backs off for errors and stops on session expiry", async () => {
  const responses = [
    reply({error: "content_transport_unavailable"}, 503),
    reply({error: "session_expired"}, 401),
  ];
  const {el, run, timers} = setup(() => responses.shift());
  await run("loadPageDistribution()");
  assert.equal([...timers.values()][0].delay, 30_000);
  assert.match(el("page-distribution-status").textContent, /Check the connection/);
  await run("loadPageDistribution()");
  assert.equal(timers.size, 0);
  assert.match(el("page-distribution-status").textContent, /Sign in again/);

  let resolve;
  const pending = new Promise(finish => { resolve = finish; });
  const other = setup(() => pending);
  const old = other.run("loadPageDistribution()");
  other.run("state.pagePublish = false; clearPageRelease()");
  resolve(reply({activation: null}));
  await old;
  assert.equal(other.timers.size, 0);
  assert.equal(other.el("page-distribution-status").textContent, "");
});

test("native ticket preparation produces a link without opening or signing it", async () => {
  const requests = [];
  const ticket = {
    handoff: "kiosk://roaming/page#version=1&token=example&expires=30&content_origin=A&maintenance_origin=B",
    expires: 30,
  };
  const {el} = setup((path, options) => {
    requests.push({path, options});
    return reply(ticket);
  });
  await el("page-native-ticket").emit("click");
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, "/api/page/native-ticket");
  assert.equal(requests[0].options.headers["X-CSRF-Token"], "test-csrf");
  const link = el("native-ticket-view").children.find(item => item.id === "page-native-open");
  assert.equal(link.href, ticket.handoff);
  assert.equal(link.focused, true);
  assert.equal(link.textContent, "Open exact native review");
});
