const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function event(id, title, image = "") {
    return { id, title, image_tv: image, event_date: "2026-11-01", place: "Hall", short_description: title };
}

async function display(initialEvents, offline = false) {
    let version = 1;
    let advertisedVersion = null;
    let stalled = false;
    let events = initialEvents;
    let timerId = 0;
    const timers = new Map();
    const classes = () => {
        const values = new Set();
        return { add: value => values.add(value), remove: value => values.delete(value), contains: value => values.has(value), toggle() {} };
    };
    const elements = Object.fromEntries(["card", "image", "copy", "description", "version", "empty-state", "post-status"].map(name => [
        `[data-tv-${name}]`, { textContent: "", hidden: name === "post-status", innerHTML: "", style: {}, classList: classes() },
    ]));
    elements[".tv-screen"] = {
        classList: classes(),
        dataset: { slideDuration: "11000", versionPollInterval: "10000", updateDelayMax: "0", versionLabel: "Version", versionUnavailable: "Unavailable", imageArea: "Image area" },
    };
    const context = vm.createContext({
        document: { querySelector: selector => elements[selector] || null, addEventListener() {} },
        createPhotoFrame(container) {
            return { show({ url }) { container.displayedUrl = url; }, destroy() { container.displayedUrl = null; } };
        },
        createDisplayDiagnostics: () => ({ update() {}, clear() {}, failure() {} }),
        playTvCaption(_window, _text, finished) {
            const id = ++timerId;
            timers.set(id, { callback: finished, delay: 2000 });
            return () => timers.delete(id);
        },
        window: {
            addEventListener() {},
            setInterval() {},
            setTimeout(callback, delay) { timers.set(++timerId, { callback, delay }); return timerId; },
            clearTimeout(id) { timers.delete(id); },
        },
        Image: class {
            set src(value) { this.onload(); }
        },
        AbortController,
        async fetch(url, { signal }) {
            if (offline) {
                throw new Error("Offline");
            }
            if (stalled) {
                await new Promise((_, reject) => signal.addEventListener("abort", () => reject(new Error("Timeout")), { once: true }));
            }
            assert.ok(["/api/version", "/api/display"].includes(url));
            const data = url === "/api/version" ? { content_version: advertisedVersion ?? version } : { content_version: version, events, tags: [] };
            return { ok: true, json: async () => data };
        },
    });
    async function settle() {
        for (let index = 0; index < 20; index += 1) await Promise.resolve();
    }
    async function advance(delay) {
        const ready = [...timers.entries()].filter(([, timer]) => timer.delay === delay);
        for (const [id, timer] of ready) {
            timers.delete(id);
            timer.callback();
        }
        await settle();
    }
    for (const script of ["display_poll.js", "story_player.js", "post_timing.js", "tv.js"]) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js", script), "utf8"), context);
    }
    await settle();
    return {
        elements,
        timers,
        advance,
        async update(nextEvents, nextVersion = version + 1) {
            events = nextEvents;
            version = nextVersion;
            await advance(10000);
        },
        advertise(value) { advertisedVersion = value; },
        setOffline(value) { offline = value; },
        setStalled(value) { stalled = value; },
        async nextSlide() {
            await advance(2000);
            const timer = [...timers.values()].find(value => value.delay === 11000);
            assert.ok(timer, "A slideshow timer must be scheduled");
            await advance(timer.delay);
        },
    };
}

async function run() {
    const single = await display([event(1, "Original", "/old.jpg")]);
    await single.update([event(1, "Edited", "/new.jpg")]);
    assert.equal(single.elements["[data-tv-description]"].textContent, "Edited");
    assert.equal(single.elements["[data-tv-image]"].displayedUrl, "/new.jpg");
    assert.equal(single.elements["[data-tv-version]"].textContent, "Version 2");
    assert.equal(single.elements["[data-tv-post-status]"].textContent, "1/1 · ID 1");
    await single.update([event(1, "Edited"), event(2, "Second")]);
    assert.equal(single.elements["[data-tv-description]"].textContent, "Edited");
    await single.nextSlide();
    assert.equal(single.elements["[data-tv-description]"].textContent, "Second");

    const multiple = await display([event(1, "First"), event(2, "Second"), event(3, "Third")]);
    await multiple.update([event(3, "Third"), event(1, "First edited"), event(2, "Second")]);
    assert.equal(multiple.elements["[data-tv-description]"].textContent, "First edited");
    const postStatus = multiple.elements["[data-tv-post-status]"];
    assert.equal(postStatus.textContent, "2/3 · ID 1");
    await multiple.nextSlide();
    assert.equal(multiple.elements["[data-tv-description]"].textContent, "Second");
    assert.equal(postStatus.textContent, "3/3 · ID 2");
    await multiple.update([event(3, "Third"), event(1, "First edited")]);
    assert.equal(multiple.elements["[data-tv-description]"].textContent, "Third");
    assert.equal(postStatus.textContent, "1/2 · ID 3");
    await multiple.update([]);
    assert.equal(multiple.elements["[data-tv-card]"].hidden, true);
    assert.equal(multiple.elements["[data-tv-empty-state]"].hidden, false);
    assert.equal(postStatus.hidden, true);
    assert.equal([...multiple.timers.values()].filter(timer => timer.delay > 10000).length, 0);
    await multiple.update([event(4, "Restored")]);
    assert.equal(multiple.elements["[data-tv-description]"].textContent, "Restored");
    assert.equal(multiple.elements["[data-tv-card]"].hidden, false);
    assert.equal(multiple.elements["[data-tv-empty-state]"].hidden, true);
    assert.equal(postStatus.hidden, false);
    assert.equal(postStatus.textContent, "1/1 · ID 4");

    const recovering = await display([event(1, "After outage")], true);
    assert.equal(recovering.elements["[data-tv-version]"].textContent, "Unavailable");
    recovering.setOffline(false);
    await recovering.update([event(1, "After outage")], 1);
    assert.equal(recovering.elements["[data-tv-description]"].textContent, "After outage");
    recovering.advertise(3);
    await recovering.update([event(1, "Snapshot two")], 2);
    assert.equal(recovering.elements["[data-tv-version]"].textContent, "Version 2");
    await recovering.update([event(1, "Snapshot three")], 3);
    assert.equal(recovering.elements["[data-tv-description]"].textContent, "Snapshot three");
    recovering.setStalled(true);
    await recovering.advance(10000);
    assert.equal([...recovering.timers.values()].filter(timer => timer.delay === 10000).length, 0);
    await recovering.advance(5000);
    assert.equal(recovering.elements["[data-tv-description]"].textContent, "Snapshot three");
    assert.equal(recovering.elements["[data-tv-version]"].textContent, "Version 3");
    recovering.setStalled(false);
    recovering.advertise(null);
    await recovering.update([event(1, "After timeout")], 4);
    assert.equal(recovering.elements["[data-tv-description]"].textContent, "After timeout");
    console.log("TV edits, image updates, slideshow transitions, hidden events, and empty-state recovery passed.");
}

async function otherDisplays() {
    for (const [file, versionSelector] of [
        ["kiosk_home.js", null],
        ["preview.js", "[data-preview-version]"],
    ]) {
        const elements = new Map();
        const timers = new Map();
        let nextTimer = 0;
        let offline = true;
        let reloads = 0;
        const element = () => ({
            dataset: { versionPollInterval: "5000", updateDelayMax: "0", contentVersion: "1",
                versionLabel: "Version", versionUnavailable: "Unavailable" },
            addEventListener() {}, appendChild() {},
        });
        const context = vm.createContext({
            AbortController,
            document: {
                querySelector(selector) {
                    if (selector.includes("fullscreen") || selector.includes("unlock")) return null;
                    if (!elements.has(selector)) elements.set(selector, element());
                    return elements.get(selector);
                },
                querySelectorAll: () => [],
                createElement: element,
            },
            window: {
                setTimeout(callback, delay) { timers.set(++nextTimer, { callback, delay }); return nextTimer; },
                clearTimeout(id) { timers.delete(id); },
                clearInterval() {},
                addEventListener() {},
                location: { reload() { reloads += 1; } },
            },
            fetch: async () => ({ ok: !offline, json: async () => ({ content_version: 2, events: [event(1, "Recovered")], tags: [] }) }),
        });
        const settle = async () => {
            for (let index = 0; index < 20; index += 1) await Promise.resolve();
        };
        async function poll() {
            const [id, timer] = [...timers.entries()].find(([, timer]) => timer.delay === 5000);
            timers.delete(id);
            timer.callback();
            await settle();
        }
        for (const script of ["display_poll.js", file]) {
            vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js", script), "utf8"), context);
        }
        await settle();
        if (versionSelector) assert.equal(elements.get(versionSelector).textContent, "Unavailable");
        offline = false;
        await poll();
        offline = true;
        await poll();
        if (versionSelector) {
            assert.equal(elements.get(versionSelector).textContent, "Version 2");
        } else {
            assert.equal(reloads, 1);
        }
    }
    console.log("Home and preview recovered after an initial HTTP failure.");
}

async function independentVersions() {
    const timers = new Map();
    const plans = [];
    const snapshots = [];
    const reads = [];
    let advertised;
    let id = 0;
    let current = "a";
    const context = vm.createContext({
        document: {}, AbortController,
        Math: { random: () => 0.5, floor: Math.floor },
        window: {
            setTimeout(callback, delay) { timers.set(++id, { callback, delay }); return id; },
            clearTimeout(key) { timers.delete(key); },
        },
        async fetch(url) {
            reads.push(url);
            return { ok: true, json: async () => url === "/api/version" ? advertised :
                { content_version: advertised.content_version, events: [], tags: [] } };
        },
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/display_poll.js"), "utf8"), context);
    async function settle() {
        for (let i = 0; i < 16; i++) await Promise.resolve();
    }
    async function advance(delay) {
        assert.equal(timers.size, 1);
        const [key, timer] = timers.entries().next().value;
        assert.equal(timer.delay, delay);
        timers.delete(key);
        timer.callback();
        await settle();
    }
    advertised = { content_version: 1, web_version: "a" };
    context.watchDisplay({ versionPollInterval: 10000, updateDelayMax: 10000, displayScreen: "tv" }, {
        snapshot: true, initialVersion: 1,
        pages: {
            changed: data => data.web_version && data.web_version !== current,
            prepare(data) { current = data.web_version; plans.push(current); },
        },
        apply(data) { snapshots.push(data.content_version); },
    });
    await settle();
    for (const [content, web, delayed] of [[1, undefined, false], [1, "b", true], [2, "b", true],
        [3, "c", true], [3, "c", false], [4, undefined, true]]) {
        advertised = { content_version: content, web_version: web };
        await advance(10000);
        if (delayed) await advance(5000);
    }
    assert.deepEqual(plans, ["b", "c"]);
    assert.deepEqual(snapshots, [2, 3, 4]);
    assert.equal(reads.filter(url => url === "/api/version").length, 7);
    assert.equal(reads.filter(url => url === "/api/display?screen=tv").length, 3);
    assert.equal(timers.size, 1);
    console.log("Legacy, unchanged, web, content and simultaneous changes share one staggered poll.");
}

async function localNotifications() {
    for (const reason of ["revoked", "gone"]) {
        const listeners = {};
        const timers = new Map();
        const log = [];
        let version = 1;
        let nextTimer = 0;
        const context = vm.createContext({
            AbortController, portableSettings() {},
            document: {
                documentElement: { hasAttribute: () => true },
                querySelectorAll: () => [{ pause() { log.push("pause"); } }],
                body: { replaceChildren() { log.push("clear"); } },
            },
            window: {
                setTimeout(callback, delay) { timers.set(++nextTimer, { callback, delay }); return nextTimer; },
                clearTimeout(key) { timers.delete(key); },
                location: { replace(path) { log.push(path); } },
                EventSource: class {
                    constructor(url) { log.push(url); }
                    addEventListener(name, callback) { listeners[name] = callback; }
                    close() { log.push("close"); }
                },
            },
            async fetch(url) {
                log.push(url);
                if (version === 3) return { ok: false, status: 410 };
                return { ok: true, json: async () => ({ local_events: true, content_version: version, events: [], tags: [] }) };
            },
        });
        vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/display_poll.js"), "utf8"), context);
        const settle = () => new Promise(resolve => setImmediate(resolve));
        context.watchDisplay({ versionPollInterval: 10000, updateDelayMax: 10000, displayScreen: "tv" }, {
            snapshot: true, apply(data) { log.push(data.content_version); },
        });
        await settle();
        version = 2;
        listeners.changed();
        await settle();
        assert.deepEqual(log, ["/api/saved-display?screen=tv", "/api/local-events", 1,
            "/api/version", "/api/saved-display?screen=tv", 2]);
        assert.equal(timers.size, 1);
        version = 3;
        if (reason === "gone") listeners.changed();
        else listeners.revoked();
        await settle();
        listeners.changed();
        assert.deepEqual(log.slice(-4), ["close", "pause", "clear", "/disconnected"]);
        assert.equal(timers.size, 0);
    }
    console.log("A loopback change wakes one poll. Revocation and HTTP 410 clear saved playback.");
}

async function nativeReceipt() {
    const frames = [];
    const traffic = [];
    const context = vm.createContext({
        AbortController, portableSettings() {},
        document: { documentElement: { hasAttribute: () => true, dataset: { webVersion: "1.0.0-light.17" } } },
        window: { requestAnimationFrame(fn) { frames.push(fn); }, setTimeout() {}, clearTimeout() {} },
        async fetch(url) {
            traffic.push(url);
            return { ok: true, json: async () => ({
                content_version: 3, events: [], tags: [], local_generation: 4, local_revision: "new", local_report: true,
            }) };
        },
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/display_poll.js"), "utf8"), context);
    context.watchDisplay({ versionPollInterval: 10000, displayScreen: "kiosk" }, {
        snapshot: true, apply() {}, playback: () => ({ revision: "new", post: null }),
    });
    await new Promise(resolve => setImmediate(resolve));
    frames.shift()();
    assert.equal(context.window.screenAxisDisplayReport, undefined);
    await frames.shift()();
    assert.deepEqual(JSON.parse(context.window.screenAxisDisplayReport),
        { generation: 4, revision: "new", pages: "1.0.0-light.17", post: null });
    assert.deepEqual(traffic, ["/api/saved-display?screen=kiosk"]);
}

async function postChangedBeforePaint() {
    let visibility;
    const frames = [];
    const timers = new Map();
    let active = { revision: "same", post: 9, image: "slide-a" };
    const source = {
        content_version: 8, events: [], tags: [], local_generation: 9, local_revision: "same", local_report: true,
    };
    const context = vm.createContext({
        AbortController, portableSettings() {},
        document: { hidden: true, addEventListener(name, callback) {
            if (name === "visibilitychange") visibility = callback;
        }, documentElement: { hasAttribute: () => true, dataset: { webVersion: "1.0.0-light.18" } } },
        window: {
            requestAnimationFrame(fn) { frames.push(fn); },
            setTimeout(fn, delay) { timers.set(fn, delay); return fn; }, clearTimeout(fn) { timers.delete(fn); },
        },
        async fetch() { return { ok: true, json: async () => source }; },
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/display_poll.js"), "utf8"), context);
    context.watchDisplay({ versionPollInterval: 10000, displayScreen: "tv" }, {
        snapshot: true, apply() {}, playback: () => active,
    });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(frames.length, 0);
    context.document.hidden = false;
    assert.equal(typeof visibility, "function", "A restored display must recheck the first visible frame");
    visibility();
    assert.equal(frames.length, 1);
    for (const next of [{ revision: "same", post: 10, image: "slide-a" },
                        { revision: "same", post: 10, image: "slide-b" }, null]) {
        frames.shift()();
        active = next;
        await frames.shift()();
        assert.equal(context.window.screenAxisDisplayReport ?? null, null, "Do not report a superseded frame");
        active ??= { revision: "same", post: 10, image: "slide-c" };
        const retry = [...timers].find(([,delay]) => delay < 1000)?.[0];
        assert.ok(retry);
        timers.delete(retry);
        retry();
    }
    frames.shift()();
    await frames.shift()();
    assert.deepEqual(JSON.parse(context.window.screenAxisDisplayReport),
        { generation: 9, revision: "same", pages: "1.0.0-light.18", post: 10 });
}

function stagedControls() {
    const root = { dataset: { webVersion: "1.0.0-light.15" } };
    const active = {
        sheet: { disabled: false },
        set disabled(value) { if (value) this.sheet = null; },
        remove() { this.removed = true; },
    };
    const listeners = {};
    const links = [];
    const failures = [];
    const context = vm.createContext({
        document: {
            documentElement: root, hidden: false,
            querySelector: name => name.startsWith("link") ? active : { getClientRects: () => [1] },
            createElement: () => ({
                dataset: {}, sheet: { disabled: false, media: { mediaText: "not all" } },
                remove() { this.removed = true; },
            }),
            head: { append: link => links.push(link) },
            addEventListener(name, callback) { listeners[name] = callback; },
        },
        window: { addEventListener() {}, dispatchEvent(event) { failures.push(event.detail.version); } },
        CustomEvent: class { constructor(_name, options) { this.detail = options.detail; } },
        getComputedStyle: () => ({ getPropertyValue: () =>
            active.sheet?.disabled && links.at(-1).sheet.media.mediaText === "all" ? "1" : "" }),
        setTimeout() {}, clearTimeout() {},
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js/display_pages.js"), "utf8"), context);
    const pages = context.displayPages({ boundary: () => false });
    const change = number => ({ web_version: "1.0.0-light." + number, web_integrity: "sha256-" + "A".repeat(43) + "=" });
    assert.equal(pages.changed({}), false);
    assert.equal(pages.changed(change(15)), false);
    assert.equal(pages.changed(change(16)), true);
    pages.prepare(change(16));
    links[0].onerror();
    assert.deepEqual(failures, [change(16).web_version]);
    assert.equal(pages.changed(change(16)), false);
    assert.equal(active.removed, undefined);
    pages.prepare(change(17));
    links[1].onload();
    assert.equal(root.dataset.webVersion, change(15).web_version);
    assert.equal(pages.changed(change(18)), true);
    assert.equal(links[1].removed, true);
    pages.prepare(change(18));
    context.document.hidden = true;
    links[2].onload();
    pages.boundary();
    assert.equal(active.removed, undefined);
    context.document.hidden = false;
    listeners.visibilitychange();
    assert.equal(active.removed, undefined);
    pages.boundary();
    assert.equal(root.dataset.webVersion, change(18).web_version);
    assert.equal(active.removed, true);
    assert.equal(links[2].sheet.media.mediaText, "all");
    pages.prepare(change(19));
    links[3].onload();
    context.getComputedStyle = () => ({ getPropertyValue: () => "" });
    pages.boundary();
    assert.equal(links[3].removed, true);
    assert.equal(links[2].removed, undefined);
    assert.equal(links[2].sheet.disabled, false);
    assert.equal(links[2].sheet.media.mediaText, "all");
    assert.equal(root.dataset.webVersion, change(18).web_version);
    assert.deepEqual(failures, [change(16).web_version, change(19).web_version]);
    console.log("Interrupted, superseded and sleeping page changes keep the last rendered version.");
}

run().then(otherDisplays).then(independentVersions).then(localNotifications).then(nativeReceipt).then(postChangedBeforePaint).then(stagedControls).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
