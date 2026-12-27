const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const properties = new Map([["--theme-button", "#102030"]]);
const style = {
    getPropertyValue: key => properties.get(key) || "",
    setProperty: (key, value) => properties.set(key, value),
    removeProperty: key => properties.delete(key),
};
const document = {
    documentElement: { style },
    getElementById: name => ({ quick, guide, discover })[name],
    querySelector: key => key === '[data-tab="settings"]' ? { parentElement: tabs } : null,
};
function group(key, names) {
    return {
        children: names.map(name => ({
            dataset: { [key]: name }, isConnected: true, hidden: name === "register",
            focus() { document.activeElement = this; },
        })),
        insertBefore(node, anchor) {
            if (document.activeElement === node) document.activeElement = null;
            this.children.splice(this.children.indexOf(node), 1);
            this.children.splice(this.children.indexOf(anchor), 0, node);
        },
        names() { return this.children.map(node => node.dataset[key]); },
    };
}
const quick = group("action", ["manage", "open", "pending", "register"]);
const tabs = group("tab", ["settings", "diagnostics", "service"]);
const original = [...quick.children];
const guide = { querySelector() { return null; }, childNodes: [{ nodeType: 1 }, { nodeType: 3, textContent: "Guide" }] };
const discover = { label: { textContent: "Retry" }, querySelector() { return this.label; } };
const context = { window: {}, Node: { TEXT_NODE: 3 }, document };
const script = path.resolve(__dirname, "../kiosk/static/js/desktop_presentation.js");
vm.runInNewContext(fs.readFileSync(script, "utf8"), context);
const presentation = context.window.DesktopPresentation;
presentation.apply();
const model = {
    style: { "theme-button": "#00675a", "axis-desktop-width": "60rem" },
    guide: "resume", labels: { guide: "Продолжить обучение", discover: "Повторить поиск" },
    quick: ["open", "pending", "manage", "register"], tabs: ["diagnostics", "settings", "service"],
    support: ["repair", "outage", "status", "publish"], repeat: "outage", hints: { outage: "Что делать?" },
};
document.activeElement = original[1];
presentation.apply(model);
assert.deepEqual(quick.names(), model.quick);
assert.deepEqual(tabs.names(), model.tabs);
assert.equal(quick.children[3].hidden, true);
assert.equal(document.activeElement, original[1]);
assert.equal(guide.childNodes[0].nodeType, 1);
assert.equal(guide.childNodes[1].textContent, model.labels.guide);
assert.equal(discover.label.textContent, model.labels.discover);
assert.equal(properties.get("--theme-button"), "#00675a");
assert.equal(properties.get("--axis-desktop-width"), "60rem");
assert.equal(presentation.resumeGuide, true);
assert.equal(presentation.hint("outage"), "Что делать?");

const items = [{ chapter: "launcher", step: "style" },
    ...["status", "outage", "repair"].map(step => ({ chapter: "support", step }))];
const sequence = presentation.lessonOrder(items);
assert.deepEqual(Array.from(sequence, item => item.step), ["style", "repair", "outage", "status", "outage"]);
assert.equal(sequence[2], items[2]);
assert.notEqual(sequence[4], items[2]);
assert.equal(sequence[4].repeat, true);
assert.equal(sequence.filter(item => !item.repeat).length, items.length);
assert.equal(presentation.lessonOrder(items, sequence[4]).indexOf(sequence[4]), 4);
presentation.apply({});
assert.equal(presentation.lessonOrder(items, sequence[4]).indexOf(sequence[4]), 4);
assert.equal(presentation.lessonOrder(items), items);
assert.equal(presentation.hint("outage"), undefined);
assert.equal(presentation.resumeGuide, false);
assert.deepEqual(quick.children, original);
assert.deepEqual(tabs.names(), ["settings", "diagnostics", "service"]);
assert.equal(guide.childNodes[1].textContent, "Guide");
assert.equal(discover.label.textContent, "Retry");
assert.deepEqual([...properties], [["--theme-button", "#102030"]]);
presentation.apply({ guide: "exit", quick: ["quit"], repeat: "publish",
    style: { "theme-button": "url(unknown)", display: "none", "axis-desktop-radius": "100px" } });
assert.deepEqual([...properties], [["--theme-button", "#102030"]]);
assert.equal(presentation.resumeGuide, false);
assert.deepEqual(quick.children, original);
assert.deepEqual(Array.from(presentation.lessonOrder(items)), items);
