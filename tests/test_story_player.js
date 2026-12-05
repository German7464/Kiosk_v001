const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function harness(screen) {
    let time = 0;
    let id = 0;
    let apply;
    let requested = [];
    const timers = new Map();
    const labels = {
        slideDuration: "10000", imageArea: "No photo", storyEnableSound: "Enable",
        storyMute: "Mute", storyAudioUnavailable: "Unavailable",
    };
    const audio = [];
    let permitAudio = false;
    const windowEvents = new Map();

    class Element {
        constructor() {
            this.children = [];
            this.dataset = labels;
            this.style = {};
            this.handlers = {};
            this.classList = { add() {}, remove() {}, toggle() {} };
        }
        appendChild(el) { this.children.push(el); el.parent = this; }
        get textContent() { return this.text || ""; }
        set textContent(value) { this.text = value; this.children = []; }
        set innerHTML(value) { this.textContent = value; }
        addEventListener(name, callback) { this.handlers[name] = callback; }
        setAttribute() {}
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
    const ctx = vm.createContext({
        document: {
            querySelector(selector) {
                if (selector === "[data-tv-fullscreen]") return null;
                if (!elements.has(selector)) {
                    const element = new Element();
                    element.attached = true;
                    elements.set(selector, element);
                }
                return elements.get(selector);
            },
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
            clearInterval() {},
            addEventListener(name, callback) { windowEvents.set(name, callback); },
        },
        Image: Picture,
        watchDisplay(_labels, handler) { apply = handler.apply; },
    });
    for (const script of ["story_player.js", screen === "tv" ? "tv.js" : "kiosk_events.js"]) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, "../kiosk/static/js", script), "utf8"), ctx);
    }

    function advance(delay) {
        const end = time + delay;
        for (;;) {
            const ready = [...timers.entries()].sort((a, b) => a[1].time - b[1].time)[0];
            if (!ready || ready[1].time > end) break;
            const [timerId, timer] = ready;
            time = timer.time;
            timers.delete(timerId);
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
        advance, audio, elements, windowEvents,
        apply(events) { apply({ events, tags: [], content_version: 2 }); },
        requests() { return requested; },
        resetRequests() { requested = []; },
        find(className) { return findIn(elements.get(area), className); },
        allowAudio() { permitAudio = true; },
    };
}

const story = {
    id: 1,
    title: "Story",
    story_slides: ["first", "missing", "third"].map((url) => ({ image_tv: url, image_kiosk: url })),
    story_audio: "sound.mp3",
};
const regular = { id: 2, title: "Regular" };

async function testStories() {
    const kiosk = harness("kiosk");
    kiosk.apply([story, regular]);
    await Promise.resolve();
    assert.deepEqual(kiosk.requests(), ["first", "missing"]);
    assert.equal(kiosk.find("story-sound").textContent, "Enable");
    kiosk.advance(3000);
    kiosk.find("story-next").click();
    assert.equal(kiosk.find("story-position").textContent, "2 / 3");
    assert.equal(kiosk.find("story-placeholder").hidden, false);
    kiosk.allowAudio();
    kiosk.find("story-sound").click();
    assert.equal(kiosk.audio[0].paused, false);
    kiosk.advance(2000);
    assert.equal(kiosk.find("story-position").textContent, "2 / 3");
    kiosk.find("story-previous").click();
    assert.equal(kiosk.find("story-position").textContent, "1 / 3");
    kiosk.advance(4999);
    kiosk.resetRequests();
    kiosk.apply([story, { ...regular, title: "Changed other card" }]);
    assert.deepEqual(kiosk.requests(), []);
    kiosk.advance(1);
    assert.equal(kiosk.find("story-position").textContent, "2 / 3");
    kiosk.advance(5000);
    assert.equal(kiosk.find("story-position").textContent, "3 / 3");
    kiosk.advance(10000);
    assert.equal(kiosk.find("story-position").textContent, "3 / 3");
    assert.equal(kiosk.audio[0].attempts, 2);
    kiosk.elements.get("[data-next-event]").click();
    assert.equal(kiosk.audio[0].paused, true);
    assert.equal(kiosk.audio[0].src, "");
    assert.equal(kiosk.find("story-position"), null);

    const tv = harness("tv");
    tv.allowAudio();
    tv.apply([story, regular]);
    tv.advance(220);
    tv.advance(5000);
    assert.equal(tv.find("story-position").textContent, "2 / 3");
    assert.equal(tv.find("story-placeholder").hidden, false);
    tv.apply([story, { ...regular, title: "New title" }]);
    tv.advance(5000);
    assert.equal(tv.find("story-position").textContent, "3 / 3");
    assert.equal(tv.audio[0].attempts, 1);
    tv.advance(5220);
    assert.equal(tv.elements.get("[data-tv-title]").textContent, "New title");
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
    single.windowEvents.get("pagehide")();
    single.advance(10000);
    assert.equal(single.find("story-position"), null);
    console.log("Story timers, image errors, manual controls, live updates, TV rotation and audio lifecycle passed.");
}

testStories().catch(error => { console.error(error); process.exitCode = 1; });
