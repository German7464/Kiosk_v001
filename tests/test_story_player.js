const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function harness(screen, preview = null) {
    let time = 0;
    let id = 0;
    let display;
    let requested = [];
    let activeView;
    let clipboard;
    const errors = [];
    const unavailable = new Set();
    const pending = new Set();
    const decoding = new Map();
    const timers = new Map();
    const labels = {
        slideDuration: "10000", imageArea: "No photo", storyEnableSound: "Enable",
        storyMute: "Mute", storyAudioUnavailable: "Unavailable",
        enableSound: "Enable", mute: "Mute", versionUnavailable: "Unavailable",
        buildVersion: "1.0-light", information: "Information", unavailable: "Unavailable",
        loaded: "Loaded", failed: "Failed", missing: "No image", playing: "Playing", muted: "Muted",
        blocked: "Blocked", stopped: "Stopped", paused: "Paused", noAudio: "No audio", copied: "Copied",
        durationUnknown: "Duration unknown", photoTiming: "Photo {index} of {count} · {elapsed} s elapsed · {remaining} s remaining",
    };
    if (preview) labels.previewSnapshot = JSON.stringify({ events: [preview], tags: [], local_volume: 0, content_version: 1 });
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
            if (selector === "dialog") return [query("[data-tags-modal]"), query("[data-copy-modal]"), query("[data-information-modal]")];
            if (selector === "[data-feed-chrome]") return [query("[data-feed-chrome]"), query("[data-feed-copy]")];
            return [];
        }
        showModal() { this.open = true; }
        close() { this.open = false; this.handlers.close?.(); }
        focus() {}
        contains(target) { return target === this; }
        setPointerCapture(id) { this.pointerId = id; }
        hasPointerCapture(id) { return this.pointerId === id; }
        releasePointerCapture() { this.pointerId = null; }
        scrollTo({ top, behavior }) {
            this.scrollTop = top;
            if (behavior === "smooth") this.handlers.scrollend();
        }
        get clientHeight() { return 100; }
        get clientWidth() { return 200; }
        get offsetHeight() { return this.measuredHeight ?? 50; }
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
            }
            return {};
        }
        click() { if (!this.disabled) this.handlers.click(); }
    }

    class Picture extends Element {
        set src(url) {
            if (url) requested.push(url);
            this.url = url;
            if (pending.has(url)) {
                this.complete = false;
                return;
            }
            if (decoding.has(url)) this.decode = () => decoding.get(url);
            this.complete = Boolean(url);
            this.naturalWidth = url && !url.includes("missing") && !unavailable.has(url.split("?")[0]) ? 50 : 0;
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
            this.currentTime = 0;
            this.duration = NaN;
            this.listeners = new Map();
        }
        addEventListener(name, callback) {
            if (!this.listeners.has(name)) this.listeners.set(name, new Set());
            this.listeners.get(name).add(callback);
        }
        removeEventListener(name, callback) {
            this.listeners.get(name)?.delete(callback);
        }
        emit(name) {
            for (const listener of this.listeners.get(name) || []) listener();
        }
        async play() {
            this.attempts++;
            if (!permitAudio) throw new Error("Autoplay blocked");
            this.paused = false;
            this.emit("playing");
        }
        pause() {
            this.paused = true;
            this.emit("pause");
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
    const infoValues = {};
    const informationModal = query("[data-information-modal]");
    const informationRows = ["app", "content", "time", "post", "tag", "photo", "image", "audio"].map((key) => {
        const row = new Element();
        row.dataset.informationRow = key;
        const label = new Element();
        label.textContent = key;
        const value = infoValues[key] = new Element();
        row.querySelector = (selector) => selector === "dt" ? label : value;
        return row;
    });
    informationModal.querySelectorAll = () => informationRows;
    const ctx = vm.createContext({
        Event,
        document: {
            querySelector: query,
            documentElement: { lang: "en", dataset: {} },
            dispatchEvent() {},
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
            requestAnimationFrame(callback) {
                return this.setTimeout(() => callback(time), 16);
            },
            cancelAnimationFrame(id) { timers.delete(id); },
            removeEventListener() {},
            setInterval(callback, delay) {
                timers.set(++id, { time: time + delay, callback, interval: delay });
                return id;
            },
            clearInterval(timer) { timers.delete(timer); },
            matchMedia: () => ({ matches: false }),
            addEventListener(name, callback) {
                const previous = windowEvents.get(name);
                windowEvents.set(name, (event) => {
                    previous?.(event);
                    callback(event);
                });
            },
        },
        Image: Picture,
        URLSearchParams,
        location: { search: "" },
        navigator: { clipboard: { async writeText(text) { clipboard = text; } } },
        Date: { now: () => time },
        performance: { now: () => time },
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
    const screenScripts = screen === "tv" ? ["tv_caption.js", "tv.js"] : ["feed_information.js", "kiosk_events.js"];
    for (const script of ["photo_frame.js", "story_player.js", "post_timing.js", ...screenScripts]) {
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
    const scroll = query("[data-feed-scroll]");
    function pointer(name, x = 0, y = 0, pointerType = "touch") {
        const event = { target: scroll, clientX: 200 - x, clientY: 200 - y, isPrimary: true, pointerId: 1, button: 0, pointerType };
        if (name === "pointerdown") windowEvents.get(name)(event);
        scroll.handlers[name](event);
    }
    return {
        advance, audio, elements, windowEvents, errors, pointer, infoValues,
        seekSound(clip, duration, position) {
            return vm.runInContext(`(() => {
                const clock = createStoryClock(${duration});
                clock.seek(${position});
                const media = document.createElement("audio");
                const player = createStorySound(media, "sound.mp3", ${JSON.stringify(clip)}, clock, ${duration});
                clock.play();
                player.seek();
                return media;
            })()`, ctx);
        },
        clipboard() { return clipboard; },
        view() { return activeView; },
        key(key) { windowEvents.get("keydown")({ key, target: scroll, preventDefault() {} }); },
        tap() { scroll.handlers.click({ target: scroll }); },
        gesture(x, y, type) {
            pointer("pointerdown", 0, 0, type);
            pointer("pointermove", x, y, type);
            pointer("pointerup", x, y, type);
        },
        wheel(deltaX, deltaY) {
            const event = { target: scroll, deltaX, deltaY, deltaMode: 0, preventDefault() {} };
            windowEvents.get("wheel")(event);
            scroll.handlers.wheel(event);
        },
        apply(events, tags = []) { display.apply({ events, tags, content_version: 2 }); },
        receipt() { return display.playback(); },
        stall(url) { pending.add(url); },
        decode(url, signal) { decoding.set(url, signal); },
        disconnect() { display.onError(); },
        read(selector) { return query(selector); },
        requests() { return requested; },
        block(url) { unavailable.add(url); },
        unblock(url) { unavailable.delete(url); },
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

function testLatePreviewSound() {
    for (const screen of ["kiosk", "tv"]) {
        const preview = harness(screen, {
            ...story, short_description: "", story_slides: [{ ...story.story_slides[0], duration_ms: 5000 }],
            story_audio_clip: { start: 0, end: 1000, loop: false },
        });
        preview.allowAudio();
        const sound = preview.windowEvents.get("kiosk-preview-sound");
        preview.advance(6500);
        assert.ok(preview.audio.every(audio => audio.attempts === 0));
        sound({ detail: { muted: false } });
        assert.ok(preview.audio.at(-1).paused, "Respect trailing silence after the selected clip");
        preview.advance(4000);
        assert.equal(preview.audio.at(-1).paused, false, "Late enable must play on the next preview cycle in " + screen);
        sound({ detail: { muted: true } });
        assert.ok(preview.audio.at(-1).paused);
        preview.advance(5000);
        assert.ok(preview.audio.at(-1).paused);
    }
}

function progress(harness) {
    return harness.find("story-progress").children.map(({ children }) => children[0].style.transform);
}

async function testFeedInputsAndInformation() {
    testLatePreviewSound();
    const kiosk = harness("kiosk");
    const licensed = { ...story, story_slides: [story.story_slides[0], { image_kiosk: "/second.jpg" }, story.story_slides[2]] };
    const silent = { ...licensed, id: 3, story_audio: "" };
    const tag = { id: 8, name: "One" };
    const tagged = { ...licensed, tags: [tag] };
    kiosk.allowAudio();
    kiosk.apply([tagged, regular, silent], [tag]);
    await Promise.resolve();
    const audio = kiosk.audio[0];
    kiosk.pointer("pointerdown", 0, 0, "mouse");
    kiosk.advance(60);
    kiosk.pointer("pointerup", 0, 0, "mouse");
    kiosk.tap();
    assert.equal(kiosk.read("[data-feed-chrome]").inert, false);
    kiosk.advance(940);
    kiosk.pointer("pointerdown", 0, 0, "mouse");
    kiosk.advance(300);
    assert.equal(audio.paused, true);
    assert.equal(progress(kiosk)[0], "scaleX(0.26)");
    kiosk.advance(8000);
    assert.equal(kiosk.view().slide, 1);
    kiosk.pointer("pointerup", 0, 0, "mouse");
    kiosk.tap();
    assert.equal(kiosk.read("[data-feed-chrome]").inert, true, "Releasing a hold does not reveal the controls");
    assert.equal(audio.paused, false);
    kiosk.advance(3699);
    assert.equal(kiosk.view().slide, 1);
    kiosk.advance(1);
    assert.equal(kiosk.view().slide, 2);

    kiosk.advance(2100);
    audio.currentTime = 17.45;
    audio.duration = 102;
    kiosk.read("[data-open-information]").click();
    assert.equal(audio.paused, true);
    assert.equal(kiosk.infoValues.post.textContent, "#1 · 1 / 3");
    assert.equal(kiosk.infoValues.app.textContent, "1.0-light");
    assert.equal(kiosk.infoValues.content.textContent, 2);
    assert.equal(kiosk.infoValues.photo.textContent, "Photo 2 of 3 · 2.1 s elapsed · 2.9 s remaining");
    assert.equal(kiosk.infoValues.image.textContent, "second.jpg · 50 × 50 px · Loaded");
    assert.equal(kiosk.infoValues.audio.textContent, "sound.mp3 · 0:17 / 1:42 · 100% · Playing");
    kiosk.advance(10000);
    kiosk.apply([tagged, { ...regular, short_description: "Updated" }, silent], [tag]);
    kiosk.read("[data-copy-information]").click();
    await Promise.resolve();
    assert.match(kiosk.clipboard(), /photo: Photo 2 of 3 · 2.1 s elapsed · 2.9 s remaining/);
    assert.equal(kiosk.view().slide, 2);
    kiosk.read("[data-information-modal]").close();
    assert.equal(audio.paused, false);
    assert.equal(audio.currentTime, 7.1);
    kiosk.advance(2899);
    assert.equal(kiosk.view().slide, 2);
    kiosk.advance(1);
    assert.equal(kiosk.view().slide, 3);

    kiosk.wheel(-40, 8);
    kiosk.wheel(-40, 8);
    assert.equal(kiosk.view().slide, 2, "One horizontal wheel burst steps once");
    kiosk.advance(201);
    kiosk.wheel(4, 33);
    kiosk.wheel(4, 33);
    assert.equal(kiosk.view().post, 2, "One vertical wheel burst selects one post");
    kiosk.read("[data-open-information]").click();
    assert.equal(kiosk.infoValues.image.textContent, "regular-large · 50 × 50 px · Loaded");
    assert.equal(kiosk.infoValues.audio.textContent, "No audio");
    kiosk.read("[data-information-modal]").close();

    kiosk.pointer("pointerdown", 0, 0, "mouse");
    kiosk.pointer("pointermove", -30, -85, "mouse");
    assert.equal(kiosk.read("[data-feed-scroll]").scrollTop, 15, "A vertical drag moves the prepared neighbor during the gesture");
    kiosk.key("Escape");
    kiosk.tap();
    assert.equal(kiosk.view().post, 2);
    assert.equal(kiosk.read("[data-feed-scroll]").scrollTop, 100);
    kiosk.gesture(50, 90, "mouse");
    assert.equal(kiosk.view().post, 3);
    kiosk.key(" ");
    kiosk.advance(6500);
    assert.equal(kiosk.view().slide, 1);
    kiosk.read("[data-open-information]").click();
    assert.equal(kiosk.infoValues.audio.textContent, "No audio");
    kiosk.read("[data-information-modal]").close();
    kiosk.advance(6500);
    assert.equal(kiosk.view().slide, 1, "The dialog close preserves keyboard pause");
    kiosk.key(" ");
    kiosk.advance(5000);
    assert.equal(kiosk.view().slide, 2);

    const blocked = harness("kiosk");
    blocked.apply([story, regular]);
    await new Promise(resolve => setImmediate(resolve));
    blocked.pointer("pointerdown");
    blocked.advance(300);
    blocked.windowEvents.get("blur")();
    assert.equal(blocked.audio[0].attempts, 1, "A canceled hold does not retry blocked audio");
    blocked.advance(4700);
    assert.equal(blocked.view().slide, 2);
    blocked.allowAudio();
    blocked.read("[data-volume-level]").value = "0";
    blocked.read("[data-volume-level]").handlers.input();
    blocked.read("[data-open-information]").click();
    assert.match(blocked.infoValues.audio.textContent, /Duration unknown · 0% · Muted/);
    blocked.read("[data-information-modal]").close();
    assert.equal(blocked.audio[0].attempts, 1, "Closing information does not start muted audio");

    const auto = harness("kiosk");
    auto.apply([regular, story]);
    auto.advance(151000);
    auto.pointer("pointerdown");
    auto.advance(160000);
    assert.equal(auto.view().post, 2);
    assert.equal(auto.read("[data-autoplay-status]").hidden, false, "Holding suspends a running autoplay interval");
    auto.pointer("pointerup");
    auto.advance(9489);
    assert.equal(auto.view().post, 2);
    auto.advance(1);
    assert.equal(auto.view().post, 1);
    console.log("Feed pause, information snapshot, mouse, touch, wheel and keyboard checks passed.");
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
    assert.equal(tv.find("story-sound"), null);
    assert.equal(tv.audio[0].paused, false);
    tv.advance(5000);
    assert.equal(tv.find("story-position").textContent, "2 / 3");
    assert.equal(tv.find("story-placeholder").hidden, false);
    tv.apply([story, { ...regular, short_description: "New post text" }]);
    tv.advance(5000);
    assert.equal(tv.find("story-position").textContent, "3 / 3");
    assert.equal(tv.audio[0].attempts, 1);
    tv.advance(5000);
    assert.equal(tv.elements.get("[data-tv-description]").textContent, "New post text");
    assert.equal(tv.audio[0].src, "");

    const single = harness("tv");
    single.allowAudio();
    single.apply([story]);
    single.advance(15000);
    assert.equal(single.find("story-position").textContent, "1 / 3");
    assert.equal(single.audio[0].attempts, 2);
    assert.equal(single.audio[0].currentTime, 0);
    single.apply([{ ...story, story_slides: [story.story_slides[2]], story_audio: "" }]);
    assert.equal(single.audio[0].paused, true);
    assert.equal(single.find("story-position").textContent, "1 / 1");
    assert.equal(progress(single).length, 1);
    single.windowEvents.get("pagehide")();
    single.advance(10000);
    assert.equal(single.find("story-position"), null);
    console.log("Story timers, image errors, manual controls, live updates, TV rotation and audio lifecycle passed.");
}

async function testTvReading() {
    const tv = harness("tv");
    const caption = tv.read("[data-tv-description]");
    const longText = Array(100).fill("Words").join(" ");
    const longStory = { ...story, short_description: longText };
    caption.measuredHeight = 500;
    tv.apply([longStory, regular]);
    await Promise.resolve();
    assert.equal(tv.audio[0].paused, true);
    assert.equal(tv.find("story-sound"), null);
    tv.advance(1999);
    assert.equal(caption.style.transform, "translateY(0px)");
    tv.advance(13001);
    assert.equal(tv.view().slide, 3);
    assert.notEqual(caption.style.transform, "translateY(0px)");
    const inProgress = caption.style.transform;
    tv.apply([longStory, { ...regular, short_description: "Updated" }]);
    assert.equal(caption.style.transform, inProgress);
    assert.equal(tv.view().slide, 3);
    caption.measuredHeight = 900;
    tv.windowEvents.get("resize")();
    const offset = (value) => Number.parseFloat(value.slice(11));
    assert.equal(offset(caption.style.transform), 2 * offset(inProgress));
    tv.advance(33170);
    assert.equal(caption.style.transform, "translateY(-800px)");
    assert.equal(tv.view().post, 1);
    tv.advance(2980);
    assert.equal(tv.view().post, 1);
    tv.advance(20);
    assert.equal(tv.view().post, 2);
    assert.equal(caption.textContent, "Updated");

    const noText = harness("tv");
    noText.apply([{ ...regular, short_description: "   " }, story]);
    assert.equal(noText.read("[data-tv-copy]").hidden, true);
    noText.advance(9999);
    assert.equal(noText.view().post, 2);
    noText.advance(1);
    assert.equal(noText.view().post, 1);
    noText.advance(6000);
    assert.equal(noText.view().slide, 2);
    assert.equal(noText.read("[data-tv-description]").style.transform, "translateY(0px)");
    noText.advance(9000);
    assert.equal(noText.view().post, 2);
    console.log("TV caption holds, overflow, resizing, blocked autoplay and both completion orders passed.");
}

async function testEditedStory() {
    const edited = {
        ...story,
        short_description: "",
        story_slides: [
            { ...story.story_slides[0], duration_ms: 9000, caption: "First frame" },
            { ...story.story_slides[2], duration_ms: 3000, caption: "Last frame" },
        ],
        story_audio_clip: { start: 40000, end: 55000, loop: false },
    };
    const kiosk = harness("kiosk");
    kiosk.allowAudio();
    kiosk.apply([edited, regular]);
    const audio = kiosk.audio[0];
    audio.duration = 80;
    await Promise.resolve();
    assert.equal(audio.currentTime, 40);
    assert.equal(audio.loop, false);
    assert.equal(kiosk.find("story-frame-caption").textContent, "First frame");
    kiosk.advance(3000);
    audio.currentTime = 43;
    kiosk.key(" ");
    assert.equal(audio.paused, true);
    kiosk.advance(10000);
    assert.equal(kiosk.view().slide, 1);
    kiosk.key(" ");
    assert.equal(audio.paused, false);
    assert.equal(audio.currentTime, 43);
    kiosk.gesture(90, 0);
    assert.equal(kiosk.find("story-frame-caption").textContent, "Last frame");
    assert.equal(audio.currentTime, 43);
    audio.currentTime = 55;
    audio.emit("timeupdate");
    assert.equal(audio.paused, true);
    kiosk.key(" ");
    kiosk.key(" ");
    assert.equal(audio.paused, true, "A completed excerpt stays silent through user pause and resume");
    kiosk.key("ArrowDown");
    assert.equal(audio.src, "");

    const tv = harness("tv");
    tv.allowAudio();
    tv.apply([{ ...edited, story_audio_clip: { start: 40000, end: 42000, loop: true } }, regular]);
    const looping = tv.audio[0];
    looping.duration = 80;
    await Promise.resolve();
    tv.advance(2000);
    assert.equal(looping.currentTime, 40);
    assert.equal(tv.view().slide, 1);
    tv.advance(6999);
    assert.equal(tv.view().slide, 1);
    tv.advance(1);
    assert.equal(tv.view().slide, 2);
    tv.advance(2999);
    assert.equal(tv.view().post, 1);
    tv.advance(1);
    assert.equal(tv.view().post, 2);
    assert.equal(looping.src, "");

    const blocked = harness("tv");
    blocked.apply([edited, regular]);
    await Promise.resolve();
    assert.equal(blocked.audio[0].paused, true);
    assert.equal(blocked.find("story-sound"), null);
    blocked.advance(12000);
    assert.equal(blocked.view().post, 2);
    console.log("Edited frame durations, overlays, one-shot and looping excerpts, pause, and blocked TV playback passed.");
}

async function testSoundtrackTimeline() {
    const shifted = {
        ...story, short_description: "",
        story_slides: [story.story_slides[0], story.story_slides[2]].map((frame) => ({ ...frame, duration_ms: 15000 })),
        story_audio_clip: { start: 70000, end: 95000, offset: 5000, loop: false },
    };
    const tv = harness("tv");
    tv.allowAudio();
    tv.apply([shifted]);
    const sound = tv.audio[0];
    sound.duration = 180;
    tv.advance(4999);
    assert.equal(sound.attempts, 0);
    tv.advance(1);
    assert.equal(sound.paused, false);
    assert.equal(sound.currentTime, 70);
    tv.advance(9999);
    assert.equal(tv.view().slide, 1);
    tv.advance(1);
    assert.equal(tv.view().slide, 2);
    tv.advance(15000);
    assert.equal(sound.paused, true);
    assert.equal(tv.view().slide, 1);
    tv.advance(5000);
    assert.equal(sound.attempts, 2);
    assert.equal(sound.currentTime, 70);

    const kiosk = harness("kiosk");
    kiosk.allowAudio();
    const shorter = {
        ...shifted, story_slides: [{ ...shifted.story_slides[0], duration_ms: 18000 }, shifted.story_slides[1]],
        story_audio_clip: { ...shifted.story_audio_clip, end: 72000 },
    };
    kiosk.apply([shorter, regular]);
    const excerpt = kiosk.audio[0];
    kiosk.advance(3000);
    kiosk.key(" ");
    kiosk.advance(40000);
    assert.equal(excerpt.attempts, 0);
    kiosk.key(" ");
    kiosk.advance(2000);
    assert.equal(excerpt.currentTime, 70);
    kiosk.advance(2000);
    assert.equal(excerpt.paused, true);
    kiosk.advance(11000);
    assert.equal(kiosk.view().slide, 2);
    kiosk.key("ArrowDown");
    assert.equal(excerpt.src, "");

    const longTv = harness("tv");
    longTv.allowAudio();
    longTv.read("[data-tv-description]").measuredHeight = 500;
    longTv.apply([{ ...shifted, short_description: Array(100).fill("Words").join(" "),
        story_audio_clip: { ...shifted.story_audio_clip, end: 72000, loop: true } }, regular]);
    const looping = longTv.audio[0];
    longTv.advance(7000);
    assert.equal(looping.paused, false);
    assert.equal(looping.currentTime, 70);
    longTv.advance(23000);
    assert.equal(longTv.view().post, shifted.id);
    assert.equal(longTv.view().slide, 2);
    assert.equal(looping.paused, true);
    console.log("Shifted soundtrack, silent lead-in, timeline pause, short excerpt, TV caption and restart passed.");
}

function testFiftySecondSoundtrack() {
    const clip = { start: 70000, end: 100000, loop: true };
    const sequence = {
        ...story, short_description: "",
        story_slides: Array.from({ length: 10 }, (_, index) => ({ image_tv: `photo-${index}`, duration_ms: 5000 })),
        story_audio_clip: clip,
    };
    for (const loop of [true, false]) {
        const tv = harness("tv");
        tv.allowAudio();
        tv.apply([{ ...sequence, story_audio_clip: { ...clip, loop } }, regular]);
        const sound = tv.audio[0];
        sound.duration = 180;
        assert.equal(sound.currentTime, 70);
        tv.advance(29999);
        assert.equal(tv.view().slide, 6);
        assert.equal(sound.paused, false);
        tv.advance(1);
        assert.equal(tv.view().slide, 7);
        assert.equal(sound.paused, !loop);
        if (loop) assert.equal(sound.currentTime, 70);
        tv.advance(19999);
        assert.equal(tv.view().slide, 10);
        assert.equal(sound.paused, !loop);
        tv.advance(1);
        assert.equal(sound.paused, true);
        assert.equal(tv.view().post, regular.id);
    }
    const preview = harness("kiosk");
    preview.allowAudio();
    const repeated = preview.seekSound(clip, 50000, 38000);
    assert.equal(repeated.currentTime, 78);
    assert.equal(repeated.paused, false);
    const silent = preview.seekSound({ ...clip, loop: false }, 50000, 38000);
    assert.equal(silent.paused, true);
    preview.advance(12000);
    assert.equal(repeated.paused, true);
    console.log("Ten-frame soundtrack, exact repeat boundary, partial repeat, direct seek and trailing silence passed.");
}

function testInactivityCountdown() {
    const kiosk = harness("kiosk");
    const warning = kiosk.read("[data-inactivity-warning]");
    const countdown = kiosk.read("[data-inactivity-warning-countdown]");
    const autoplay = kiosk.read("[data-autoplay-status]");
    kiosk.apply([regular]);
    kiosk.advance(150000);
    assert.equal(warning.hidden, true);
    assert.equal(autoplay.hidden, true);

    kiosk.apply([regular, story]);
    kiosk.advance(119999);
    assert.equal(warning.hidden, true);
    kiosk.advance(1);
    assert.equal(warning.hidden, false);
    assert.equal(Number(countdown.textContent), 30);
    kiosk.advance(29999);
    assert.equal(Number(countdown.textContent), 1);
    assert.equal(autoplay.hidden, true);
    kiosk.key("Tab");
    assert.equal(warning.hidden, true);
    kiosk.advance(119999);
    assert.equal(warning.hidden, true);
    assert.equal(autoplay.hidden, true);
    assert.equal(kiosk.view().post, regular.id);
    kiosk.advance(1);
    assert.equal(warning.hidden, false);
    assert.equal(Number(countdown.textContent), 30);
    kiosk.advance(29999);
    assert.equal(autoplay.hidden, true);
    kiosk.advance(1);
    assert.equal(warning.hidden, true);
    assert.equal(autoplay.hidden, false);
    kiosk.apply([regular]);
    assert.equal(autoplay.hidden, true);
    console.log("Single post, inactivity deadline, last-moment cancellation and full countdown passed.");
}

function testRepeatCurrentPost() {
    const kiosk = harness("kiosk");
    const repeat = kiosk.read("[data-repeat-post]");
    kiosk.apply([]);
    assert.equal(repeat.disabled, true);
    kiosk.apply([regular, story]);
    repeat.click();
    const cover = kiosk.find("photo-fill");
    kiosk.advance(180000);
    kiosk.gesture(0, 100, "touch");
    kiosk.wheel(0, 120);
    kiosk.key("ArrowDown");
    assert.equal(kiosk.find("photo-fill"), cover);
    assert.equal(kiosk.view().post, regular.id);
    assert.equal(repeat.getAttribute("aria-pressed"), "true");
    repeat.click();
    assert.equal(kiosk.view().post, regular.id);
    kiosk.key("ArrowDown");
    assert.equal(kiosk.view().post, story.id);

    for (const loop of [false, true]) {
        const display = harness("kiosk");
        const toggle = display.read("[data-repeat-post]");
        const topic = { id: 8, name: "Story" };
        const other = { id: 9, name: "Photo" };
        const edited = {
            ...story, tags: [topic],
            story_slides: [story.story_slides[0], story.story_slides[2]],
            story_audio_clip: { start: 8500, end: 11500, offset: 1000, loop },
        };
        display.allowAudio();
        display.apply([edited, { ...regular, tags: [other] }], [topic, other]);
        const sound = display.audio[0];
        sound.duration = 180;
        toggle.click();
        display.apply([{ ...regular, tags: [other] }, edited], [topic, other]);
        for (let cycle = 0; cycle < 2; cycle++) {
            assert.equal(display.view().slide, 1);
            assert.equal(sound.paused, true);
            display.advance(1000);
            assert.equal(sound.currentTime, 8.5);
            assert.equal(sound.paused, false);
            display.advance(4000);
            assert.equal(display.view().slide, 2);
            assert.equal(sound.paused, !loop);
            display.advance(5000);
        }
        assert.equal(display.audio.length, 1);
        display.read("[data-open-tags]").click();
        display.read("[data-all-tags]").children[0].click();
        assert.equal(toggle.getAttribute("aria-pressed"), "true");
        display.read("[data-open-tags]").click();
        display.read("[data-all-tags]").children[1].click();
        assert.equal(display.view().post, regular.id);
        assert.equal(toggle.getAttribute("aria-pressed"), "false");
        assert.equal(sound.src, "");
        display.apply([]);
        assert.equal(toggle.disabled, true);
    }
    console.log("Pinned photo, two story cycles with fresh audio and delay, filter retention and release passed.");
}

function testTextOnlyPosts() {
    const text = { id: 8, short_description: "Notice without a photo" };
    for (const screen of ["kiosk", "tv"]) {
        const display = harness(screen);
        const copy = display.read(screen === "kiosk" ? "[data-feed-copy]" : "[data-tv-copy]");
        const description = display.read(screen === "kiosk" ? "[data-feed-text]" : "[data-tv-description]");
        display.apply([text]);
        assert.equal(display.find("story-placeholder").hidden, true);
        assert.equal(display.requests().length, 0);
        assert.equal(description.textContent, text.short_description);
        assert.equal(copy.hidden, false);
        if (screen === "kiosk") {
            assert.equal(copy.inert, false);
            assert.equal(copy.dataset.textOnly, "true");
            display.tap();
            display.advance(4500);
            assert.equal(display.read("[data-feed-chrome]").inert, true);
            assert.equal(copy.inert, false);
        } else assert.equal(display.read("[data-tv-image]").hidden, true);
        display.apply([{ ...text, image_kiosk: "/added.jpg" }]);
        assert.equal(display.find("photo-front").src, "/added.jpg");
        if (screen === "kiosk") {
            assert.equal(copy.inert, true);
            assert.equal(copy.dataset.textOnly, "false");
        } else assert.equal(display.read("[data-tv-image]").hidden, false);
        display.apply([text]);
        assert.equal(display.find("photo-front"), null);
        assert.equal(display.find("story-placeholder").hidden, true);
        if (screen === "kiosk") assert.equal(copy.inert, false);
        else assert.equal(display.read("[data-tv-image]").hidden, true);
        assert.deepEqual(display.errors, []);
    }
}

async function testPhotoRecovery() {
    testTextOnlyPosts();
    for (const screen of ["kiosk", "tv"]) {
        const slow = harness(screen);
        slow.stall(regular.image_kiosk);
        slow.apply([regular]);
        const stale = slow.find("photo-front").onload;
        assert.equal(slow.receipt(), null, "A waiting photo must not acknowledge the publication");
        slow.advance(1199);
        assert.equal(slow.find("story-placeholder").hidden, true);
        slow.advance(1);
        assert.equal(slow.find("story-placeholder").hidden, false);
        slow.advance(10800);
        assert.equal(slow.receipt(), null);
        assert.equal(slow.find("story-placeholder").hidden, false);
        stale();
        assert.equal(slow.receipt(), null);
        slow.advance(3000);
        assert.equal(slow.receipt().post, regular.id);
        assert.equal(slow.find("story-placeholder").hidden, true);
        assert.ok(slow.requests().some(url => url.startsWith(regular.image_kiosk + "?photo_retry=")));
        slow.apply([{ id: 11, short_description: "Text only" }]);
        assert.equal(slow.receipt().post, 11);
        slow.apply([]);
        assert.equal(slow.receipt().post, null);

        const pending = harness(screen);
        let decode;
        pending.decode(regular.image_kiosk, new Promise(resolve => { decode = resolve; }));
        pending.apply([regular]);
        assert.equal(pending.receipt(), null, "Network completion is not image readiness");
        decode();
        await Promise.resolve();
        await Promise.resolve();
        assert.equal(pending.receipt().post, regular.id);
        const delayed = harness(screen);
        delayed.stall(regular.image_kiosk);
        delayed.apply([regular]);
        delayed.apply([]);
        delayed.advance(45000);
        assert.deepEqual(delayed.requests(), [regular.image_kiosk], "Never restart a withdrawn image");

        const display = harness(screen);
        const url = "/photo.jpg";
        const photo = { id: 8, short_description: "Keep reading", image_kiosk: url, image_tv: url };
        display.block(url);
        display.apply([photo]);
        assert.equal(display.receipt(), null);
        const placeholder = display.find("story-placeholder");
        assert.equal(placeholder.hidden, false);
        display.advance(8999);
        assert.equal(display.requests().filter(value => value.startsWith(url)).length, 2);
        display.unblock(url);
        display.advance(1);
        assert.equal(display.find("story-placeholder"), placeholder);
        assert.equal(placeholder.hidden, true);
        assert.equal(display.view().post, photo.id);
        display.apply([]);
        const previous = display.requests().length;
        display.advance(60000);
        assert.equal(display.requests().length, previous);

        const image = "/story.jpg";
        display.block(image);
        display.allowAudio();
        display.apply([{ ...story, story_slides: [{ image_kiosk: image, image_tv: image, duration_ms: 10000 }] }]);
        assert.equal(display.receipt(), null);
        const soundtrack = display.audio[0];
        const audioSource = soundtrack.src;
        display.unblock(image);
        display.advance(3000);
        assert.equal(display.receipt().post, story.id);
        assert.equal(display.find("story-placeholder").hidden, true);
        assert.equal(display.audio[0], soundtrack);
        assert.equal(soundtrack.src, audioSource);
        assert.equal(display.view().slide, 1);
    }
    console.log("Active feed and TV photos recover without a new snapshot, card or soundtrack.");
}

testStories().then(testFeedInputsAndInformation).then(testInactivityCountdown).then(testRepeatCurrentPost).then(testTvReading).then(testEditedStory).then(testSoundtrackTimeline).then(testFiftySecondSoundtrack).then(testPhotoRecovery).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
