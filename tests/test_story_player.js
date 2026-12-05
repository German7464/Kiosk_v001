const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function harness(screen) {
    let time = 0;
    let id = 0;
    let display;
    let requested = [];
    let activeView;
    const errors = [];
    const timers = new Map();
    const labels = {
        slideDuration: "10000", imageArea: "No photo", storyEnableSound: "Enable",
        storyMute: "Mute", storyAudioUnavailable: "Unavailable",
        enableSound: "Enable", mute: "Mute", versionUnavailable: "Unavailable",
    };
    const audio = [];
    let permitAudio = false;
    const windowEvents = new Map();

    class Element {
        constructor() {
            this.children = [];
            this.dataset = { ...labels };
            this.style = {};
            this.handlers = {};
            this.attributes = {};
            this.value = "";
            this.classList = { add() {}, remove() {}, toggle() {} };
        }
        appendChild(el) { this.children.push(el); el.parent = this; }
        append(...nodes) { nodes.forEach(node => this.appendChild(node)); }
        replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
        remove() { if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this); }
        get firstChild() { return this.children[0]; }
        get offsetTop() {
            if (this.selector === "[data-feed-next]") return 200;
            if (this.selector === "[data-event-card]") return query("[data-feed-previous]").hidden ? 0 : 100;
            return 0;
        }
        querySelector(selector) {
            if (selector === "dialog[open]") return this.querySelectorAll("dialog").find(dialog => dialog.open) || null;
            if (selector.includes(":focus-visible")) return null;
            return query(selector);
        }
        querySelectorAll(selector) {
            if (selector === "dialog") return [query("[data-tags-modal]"), query("[data-copy-modal]")];
            if (selector === "[data-feed-chrome]") return [query("[data-feed-chrome]"), query("[data-feed-copy]")];
            return [];
        }
        showModal() { this.open = true; }
        close() { this.open = false; this.handlers.close?.(); }
        scrollTo({ top, behavior }) {
            this.scrollTop = top;
            if (behavior === "smooth") this.handlers.scrollend();
        }
        get clientHeight() { return 100; }
        get clientWidth() { return 200; }
        getContext() { return { filter: "none", fillRect() {}, drawImage() {} }; }
        get textContent() { return this.text || ""; }
        set textContent(value) { this.text = value; this.children = []; }
        set innerHTML(value) { this.textContent = value; }
        addEventListener(name, callback) { this.handlers[name] = callback; }
        setAttribute(name, value) { this.attributes[name] = value; }
        getAttribute(name) { return this.attributes[name]; }
        closest() { return null; }
        removeAttribute(name) { this[name] = ""; }
        getBoundingClientRect() {
            if (this.className === "story-progress-fill") {
                let ancestor = this.parent;
                while (ancestor && !ancestor.attached) ancestor = ancestor.parent;
                assert.ok(ancestor, "The progress bar must be on the page before its initial layout");
                assert.equal(this.style.transform, "scaleX(0)");
            }
            return {};
        }
        click() { if (!this.disabled) this.handlers.click(); }
    }

    class Picture extends Element {
        set src(url) {
            if (url) requested.push(url);
            this.url = url;
            this.complete = Boolean(url);
            this.naturalWidth = url && !url.includes("missing") ? 50 : 0;
            this.naturalHeight = this.naturalWidth;
            if (this.naturalWidth && this.onload) this.onload();
            if (!this.naturalWidth && this.onerror) this.onerror();
        }
        get src() { return this.url; }
    }

    class Audio extends Element {
        constructor() {
            super();
            this.paused = true;
            this.attempts = 0;
        }
        async play() {
            this.attempts++;
            if (!permitAudio) throw new Error("Autoplay blocked");
            this.paused = false;
            this.handlers.playing();
        }
        pause() {
            this.paused = true;
            this.handlers.pause();
        }
        load() {}
    }

    const elements = new Map();
    function query(selector) {
        if (selector === "[data-tv-fullscreen]") return null;
        if (!elements.has(selector)) {
            const element = new Element();
            element.selector = selector;
            element.attached = true;
            if (selector === "[data-volume-panel]" || selector === "[data-settings-panel]") element.hidden = true;
            elements.set(selector, element);
        }
        return elements.get(selector);
    }
    const ctx = vm.createContext({
        document: {
            querySelector: query,
            addEventListener() {},
            querySelectorAll: () => [],
            createElement(tag) {
                if (tag !== "audio") return new Element();
                const element = new Audio();
                audio.push(element);
                return element;
            },
        },
        window: {
            setTimeout(callback, delay) {
                timers.set(++id, { time: time + delay, callback });
                return id;
            },
            clearTimeout(id) { timers.delete(id); },
            setInterval(callback, delay) {
                timers.set(++id, { time: time + delay, callback, interval: delay });
                return id;
            },
            clearInterval(timer) { timers.delete(timer); },
            matchMedia: () => ({ matches: false }),
            addEventListener(name, callback) { windowEvents.set(name, callback); },
        },
        Image: Picture,
        URLSearchParams,
        location: { search: "" },
        Date: { now: () => time },
        ResizeObserver: class { observe() {} disconnect() {} },
        createDisplayDiagnostics() {
            return {
                update(post, position, total, slide, slides) { activeView = { post, position, total, slide, slides }; },
                clear() { activeView = null; },
                failure(code) { errors.push({ code, ...activeView }); },
            };
        },
        watchDisplay(_labels, handler) { display = handler; },
    });
    for (const script of ["photo_frame.js", "story_player.js", "post_timing.js", screen === "tv" ? "tv.js" : "kiosk_events.js"]) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js", script), "utf8"), ctx);
    }

    function advance(delay) {
        const end = time + delay;
        for (;;) {
            const ready = [...timers.entries()].sort((a, b) => a[1].time - b[1].time)[0];
            if (!ready || ready[1].time > end) break;
            const [timerId, timer] = ready;
            time = timer.time;
            if (timer.interval) timer.time += timer.interval;
            else timers.delete(timerId);
            timer.callback();
        }
        time = end;
    }

    function findIn(node, className) {
        if (node.className && node.className.split(" ").includes(className)) return node;
        for (const child of node.children) {
            const found = findIn(child, className);
            if (found) return found;
        }
        return null;
    }

    const area = screen === "tv" ? "[data-tv-image]" : "[data-event-card]";
    return {
        advance, audio, elements, windowEvents, errors,
        view() { return activeView; },
        key(key) { windowEvents.get("keydown")({ key, target: query("[data-feed-scroll]"), preventDefault() {} }); },
        tap() { const target = query("[data-feed-scroll]"); target.handlers.click({ target }); },
        gesture(x, y) {
            const scroll = query("[data-feed-scroll]");
            scroll.handlers.touchstart({ touches: [{ clientX: 200, clientY: 200 }] });
            scroll.handlers.touchend({ changedTouches: [{ clientX: 200 - x, clientY: 200 - y }] });
        },
        apply(events, tags = []) { display.apply({ events, tags, content_version: 2 }); },
        disconnect() { display.onError(); },
        read(selector) { return query(selector); },
        requests() { return requested; },
        resetRequests() { requested = []; },
        find(className, selector = area) { return findIn(elements.get(selector), className); },
        allowAudio() { permitAudio = true; },
    };
}

const story = {
    id: 1,
    short_description: "Story",
    story_slides: ["first", "missing", "third"].map((url) => ({ image_tv: url, image_kiosk: url })),
    story_audio: "sound.mp3",
};
const regular = { id: 2, short_description: "Regular", image_kiosk: "regular-large", image_thumb: "regular-small" };

function progress(harness) {
    return harness.find("story-progress").children.map(({ children }) => children[0].style.transform);
}

async function testStories() {
    const kiosk = harness("kiosk");
    kiosk.apply([story, regular]);
    await Promise.resolve();
    assert.deepEqual(kiosk.requests().slice(0, 2), ["first", "missing"]);
    assert.deepEqual(progress(kiosk), ["scaleX(1)", "scaleX(0)", "scaleX(0)"]);
    await Promise.resolve();
    assert.equal(kiosk.read("[data-open-volume]").title, "Enable");
    kiosk.tap();
    assert.equal(kiosk.read("[data-feed-chrome]").inert, false);
    kiosk.read("[data-feed-scroll]").scrollTop = 0;
    kiosk.read("[data-feed-scroll]").handlers.scrollend();
    assert.equal(kiosk.view().post, 1, "A layout-induced scroll does not select a post");
    kiosk.advance(3000);
    kiosk.gesture(90, 60);
    kiosk.tap();
    assert.equal(kiosk.read("[data-feed-chrome]").inert, false);
    assert.equal(kiosk.view().slide, 2);
    assert.deepEqual(progress(kiosk), ["scaleX(1)", "scaleX(1)", "scaleX(0)"]);
    assert.equal(kiosk.find("story-placeholder").hidden, false);
    assert.deepEqual(kiosk.errors.at(-1), { code: "image_failed", post: 1, position: 1, total: 2, slide: 2, slides: 3 });
    assert.equal(kiosk.find("photo-fill"), null);
    kiosk.allowAudio();
    kiosk.read("[data-open-volume]").click();
    assert.equal(kiosk.audio[0].paused, false);
    kiosk.read("[data-volume-level]").value = "0";
    kiosk.read("[data-volume-level]").handlers.input();
    assert.equal(kiosk.audio[0].paused, true);
    kiosk.read("[data-volume-level]").value = "100";
    kiosk.read("[data-volume-level]").handlers.input();
    assert.equal(kiosk.audio[0].volume, 1);
    assert.equal(kiosk.audio[0].paused, false);
    kiosk.read("[data-open-volume]").click();
    kiosk.advance(2000);
    assert.equal(kiosk.view().slide, 2);
    kiosk.gesture(-90, 0);
    assert.equal(kiosk.view().slide, 1);
    await Promise.resolve();
    kiosk.advance(4999);
    kiosk.resetRequests();
    kiosk.apply([story, { ...regular, short_description: "Changed other card" }]);
    assert.deepEqual(kiosk.requests(), []);
    kiosk.advance(1);
    assert.equal(kiosk.view().slide, 2);
    kiosk.advance(5000);
    assert.equal(kiosk.view().slide, 3);
    kiosk.advance(10000);
    assert.equal(kiosk.view().slide, 3);
    assert.equal(kiosk.audio[0].attempts, 3);
    assert.equal(kiosk.read("[data-feed-chrome]").inert, true);
    const stagedBackground = kiosk.find("photo-fill", "[data-feed-next]");
    assert.ok(stagedBackground, "The nearby thumbnail paints its fill before the gesture");
    kiosk.gesture(0, 20);
    assert.equal(kiosk.view().post, 1, "The short drag returns to the current post");
    assert.equal(kiosk.find("photo-fill", "[data-feed-next]"), stagedBackground);
    kiosk.gesture(60, 90);
    assert.equal(kiosk.find("photo-fill"), stagedBackground, "Promotion retains the already painted background");
    assert.equal(kiosk.audio[0].paused, true);
    assert.equal(kiosk.audio[0].src, "");
    assert.equal(kiosk.find("story-position"), null);
    kiosk.disconnect();
    assert.equal(kiosk.view().position, 2);
    kiosk.key("ArrowDown");
    assert.equal(kiosk.view().position, 1);
    kiosk.key("ArrowUp");
    assert.equal(kiosk.view().position, 2);
    kiosk.advance(120000);
    assert.equal(kiosk.read("[data-inactivity-warning]").hidden, false);
    kiosk.advance(30000);
    assert.equal(kiosk.read("[data-autoplay-status]").hidden, false);
    kiosk.advance(12500);
    assert.equal(kiosk.view().position, 1);
    kiosk.windowEvents.get("pointerdown")();
    assert.equal(kiosk.read("[data-autoplay-status]").hidden, true);
    kiosk.advance(120000);
    assert.equal(kiosk.read("[data-inactivity-warning]").hidden, false);
    kiosk.read("[data-open-volume]").click();
    kiosk.advance(160000);
    assert.equal(kiosk.read("[data-inactivity-warning]").hidden, true);
    assert.equal(kiosk.read("[data-autoplay-status]").hidden, true);
    kiosk.read("[data-open-volume]").click();
    kiosk.advance(120000);
    assert.equal(kiosk.read("[data-inactivity-warning]").hidden, false);

    const tag = { id: 8, name: "One" };
    kiosk.apply([story, { ...regular, tags: [tag] }], [tag, { id: 9, name: "Other" }]);
    kiosk.read("[data-open-tags]").click();
    kiosk.read("[data-tag-search]").value = "nE";
    kiosk.read("[data-tag-search]").handlers.input();
    assert.equal(kiosk.read("[data-all-tags]").children.length, 1);
    kiosk.read("[data-all-tags]").children[0].click();
    assert.equal(kiosk.view().total, 1);
    kiosk.gesture(0, 90);
    assert.equal(kiosk.view().post, 2);
    kiosk.apply([story, regular]);
    assert.equal(kiosk.view().total, 2);
    kiosk.apply([story]);
    assert.equal(kiosk.view().total, 1);
    assert.equal(kiosk.view().slide, 1);
    assert.ok(kiosk.find("photo-fill"));
    kiosk.apply([]);
    assert.equal(kiosk.view(), null);

    const tv = harness("tv");
    tv.allowAudio();
    tv.apply([story, regular]);
    tv.advance(220);
    tv.advance(5000);
    assert.equal(tv.find("story-position").textContent, "2 / 3");
    assert.equal(tv.find("story-placeholder").hidden, false);
    tv.apply([story, { ...regular, short_description: "New post text" }]);
    tv.advance(5000);
    assert.equal(tv.find("story-position").textContent, "3 / 3");
    assert.equal(tv.audio[0].attempts, 1);
    tv.advance(5220);
    assert.equal(tv.elements.get("[data-tv-description]").textContent, "New post text");
    assert.equal(tv.audio[0].src, "");

    const single = harness("tv");
    single.allowAudio();
    single.apply([story]);
    single.advance(15220);
    assert.equal(single.find("story-position").textContent, "1 / 3");
    assert.equal(single.audio[0].attempts, 1);
    single.apply([{ ...story, story_slides: [story.story_slides[2]], story_audio: "" }]);
    single.advance(220);
    assert.equal(single.audio[0].paused, true);
    assert.equal(single.find("story-position").textContent, "1 / 1");
    assert.equal(progress(single).length, 1);
    single.windowEvents.get("pagehide")();
    single.advance(10000);
    assert.equal(single.find("story-position"), null);
    console.log("Story timers, image errors, manual controls, live updates, TV rotation and audio lifecycle passed.");
}

testStories().catch(error => { console.error(error); process.exitCode = 1; });
