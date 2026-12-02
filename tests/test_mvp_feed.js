"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {mount} = require("../kiosk/static/js/page_display.js");

class Target {
    constructor() {
        this.listeners = new Map();
    }

    addEventListener(type, handler) {
        if (!this.listeners.has(type)) {
            this.listeners.set(type, new Set());
        }
        this.listeners.get(type).add(handler);
    }

    removeEventListener(type, handler) {
        this.listeners.get(type)?.delete(handler);
    }

    emit(type, properties = {}) {
        for (const handler of [...(this.listeners.get(type) || [])]) {
            handler({type, target: this, preventDefault() {}, ...properties});
        }
    }
}

class Element extends Target {
    constructor(ownerDocument, tagName) {
        super();
        this.ownerDocument = ownerDocument;
        this.tagName = tagName;
        this.children = [];
        this.attributes = new Map();
        this.paused = true;
        this.currentTime = 0;
        this.duration = 37;
    }

    appendChild(child) {
        this.children.push(child);
        child.parentNode = this;
    }

    replaceChildren(...children) {
        this.children.forEach((child) => { child.parentNode = null; });
        this.children = [];
        children.forEach((child) => this.appendChild(child));
    }

    setAttribute(name, value) { this.attributes.set(name, String(value)); }
    getAttribute(name) { return this.attributes.get(name) || null; }
    hasAttribute(name) { return this.attributes.has(name); }
    removeAttribute(name) { this.attributes.delete(name); }
    focus() { this.ownerDocument.activeElement = this; }
    play() {
        this.paused = false;
        return this.rejection ? Promise.reject(new Error("unsupported video")) : Promise.resolve();
    }
    pause() { this.paused = true; }
    load() { this.unloaded = !this.hasAttribute("src"); }
}

const media = Object.fromEntries(["one.jpg", "two.png", "three.jpeg", "clip.mp4"]
    .map((name) => ["/static/uploads/" + name, "static/uploads/" + name]));
const textPost = {id: 1, title: "First", full_description: "Full text", tag_ids: [4]};
const galleryPost = {id: 2, title: "Gallery", author_name: "Guest", gallery: Object.keys(media).slice(0, 3)};
const videoPost = {id: 3, title: "Video", video: "/static/uploads/clip.mp4"};

function prepare(options = {}) {
    const timers = new Map();
    const browser = Object.assign(new Target(), {
        setTimeout(callback, delay) {
            const id = Symbol();
            timers.set(id, {callback, delay});
            return id;
        },
        clearTimeout(id) { timers.delete(id); },
        crypto: require("node:crypto").webcrypto,
    });
    const document = Object.assign(new Target(), {
        defaultView: browser,
        createElement(tagName) { return new Element(this, tagName); },
    });
    const container = document.createElement("main");
    const controller = mount(container, {
        feed_version: 1, mode: "kiosk", events: [textPost, galleryPost, videoPost],
        tags: [{id: 4, name: "News"}], media, ...options,
    });

    function find(predicate, parent = container) {
        return predicate(parent) ? parent : parent.children.map((child) => find(predicate, child)).find(Boolean);
    }

    function button(label) {
        const node = find((item) => item.tagName === "button"
            && (item.textContent === label || item.getAttribute("aria-label") === label));
        assert.ok(node, label);
        return node;
    }

    function take(delay) {
        const timer = [...timers.entries()].find(([, value]) => value.delay === delay);
        assert.ok(timer, "Expected timer " + delay);
        timers.delete(timer[0]);
        timer[1].callback();
    }

    return {browser, document, container, find, button, take, timers, controller,
        click: (label) => button(label).emit("click"),
        delays: () => [...timers.values()].map(({delay}) => delay),
        post: () => controller.snapshot().postId,
        video: () => find((node) => node.tagName === "video"),
        byClass: (name) => find((node) => node.className?.split(" ").includes(name))};
}

test("offline feed language defaults to Russian and English leaves post text intact", () => {
    const ru = prepare({locale: "unsupported"});
    assert.ok(ru.button("Читать текст"));
    const en = prepare({locale: "en", events: [{...textPost, title: "Обратная связь"}]});
    assert.ok(en.button("Read more"));
    assert.equal(en.find((node) => node.tagName === "h1").textContent, "Обратная связь");
    assert.equal(en.find((node) => node.tagName === "section").getAttribute("lang"), "en");
});

test("TV advances through a timed gallery and the end of one muted video", () => {
    const view = prepare({mode: "tv"});
    assert.equal(view.post(), "1");
    assert.equal(view.byClass("kfeed__author").textContent, "Автор не указан");
    assert.equal(view.find((node) => node.tagName === "li").textContent, "News");
    assert.equal(view.byClass("kfeed__footer").hasAttribute("hidden"), true);
    assert.deepEqual(view.delays(), [10000]);
    view.take(10000);
    assert.equal(view.post(), "2");
    assert.equal(view.byClass("kfeed__author").textContent, "Guest");
    for (let frame = 0; frame < 3; frame++) {
        assert.equal(view.controller.snapshot().frame, frame);
        assert.equal(view.find((node) => node.tagName === "img").getAttribute("src"), Object.values(media)[frame]);
        view.take(5000);
    }
    assert.equal(view.post(), "3");
    const old = view.video();
    assert.equal(old.muted, true);
    assert.deepEqual(view.delays(), [8000]);
    old.emit("ended");
    assert.equal(view.post(), "1");
    assert.equal(old.unloaded, true);
    old.emit("ended");
    assert.equal(view.post(), "1");
    view.controller.destroy();
    assert.deepEqual(view.delays(), []);
    assert.deepEqual(view.container.children, []);
});

test("touch reading, horizontal and vertical swipe, pinned frame and release replacement", () => {
    const view = prepare({events: [galleryPost, textPost]});
    const area = view.byClass("kfeed__content");
    function swipe(x, y, target = area) {
        area.emit("pointerdown", {button: 0, pointerId: 7, clientX: 120, clientY: 120, target});
        area.emit("pointerup", {pointerId: 7, clientX: 120 + x, clientY: 120 + y});
    }
    view.click("Зафиксировать");
    assert.deepEqual(view.delays(), []);
    swipe(-100, 5);
    assert.deepEqual(view.controller.snapshot(), {postId: "2", pinned: true, frame: 1});
    view.controller.update({feed_version: 1, events: [textPost, galleryPost], media});
    assert.deepEqual(view.controller.snapshot(), {postId: "2", pinned: true, frame: 1});
    view.click("Снять фиксацию");
    assert.deepEqual(view.delays(), [20000]);
    view.take(20000);
    assert.deepEqual(view.delays(), [5000]);
    swipe(5, -100);
    assert.equal(view.post(), "1");
    view.click("Читать текст");
    assert.equal(view.byClass("kfeed__description").getAttribute("data-expanded"), "true");
    swipe(0, -100, {closest: () => true});
    assert.equal(view.post(), "1");
    view.byClass("kfeed__description").emit("scroll");
    assert.deepEqual(view.delays(), [20000]);
    view.controller.update({feed_version: 1, events: [galleryPost], media});
    assert.deepEqual(view.controller.snapshot(), {postId: "2", pinned: false, frame: 0});
});

test("pressing a feed control leaves the toolbar stable until its click", async () => {
    const reactions = [];
    const view = prepare({events: [videoPost, textPost], visitor: {
        react(payload) {
            reactions.push(payload);
            return Promise.resolve({liked: payload.liked});
        },
    }});
    const area = view.byClass("kfeed__content");
    const resume = view.button("Продолжить показ");
    const press = (label) => {
        const control = view.button(label);
        assert.equal(resume.hasAttribute("hidden"), true);
        area.emit("pointerdown", {button: 0, pointerId: 7, target: {closest: () => control}});
        assert.equal(resume.hasAttribute("hidden"), true);
        area.emit("pointerup", {pointerId: 7});
        control.emit("click");
    };

    press("Сердечко");
    await Promise.resolve();
    assert.equal(reactions.length, 1);
    assert.equal(reactions[0].post_id, "3");
    assert.equal(resume.hasAttribute("hidden"), false);
    view.click("Продолжить показ");

    press("Смотреть видео");
    assert.equal(view.controller.canReplace(), false);
    view.controller.destroy();
});

test("manual play, seek, volume, fullscreen, pause and completion have independent timers", () => {
    const view = prepare({events: [videoPost, textPost]});
    const video = view.video();
    video.emit("loadedmetadata");
    view.click("Смотреть видео");
    assert.equal(view.controller.canReplace(), false);
    assert.equal(video.muted, false);
    view.controller.next();
    assert.equal(view.post(), "3");
    view.click("Уменьшить громкость");
    assert.equal(video.volume, 0.9);
    view.click("Без звука");
    assert.equal(video.muted, true);
    view.click("Вернуть звук");
    assert.equal(video.muted, false);
    assert.equal(video.volume, 0.9);
    const seek = view.byClass("kfeed__seek");
    seek.value = "12.5";
    seek.emit("input");
    assert.equal(video.currentTime, 12.5);
    view.click("Полный экран");
    assert.equal(view.byClass("kfeed__media").getAttribute("data-fullscreen"), "true");
    view.document.emit("keydown", {key: "Escape"});
    assert.equal(view.byClass("kfeed__media").hasAttribute("data-fullscreen"), false);
    assert.equal(video.paused, true);
    assert.equal(video.currentTime, 12.5);
    assert.equal(view.controller.canReplace(), true);
    view.click("Смотреть видео");
    assert.equal(video.currentTime, 12.5);
    view.click("Пауза");
    assert.deepEqual(view.delays(), [60000]);
    view.take(60000);
    assert.equal(video.muted, true);
    view.click("Смотреть видео");
    video.emit("ended");
    assert.deepEqual(view.delays(), [15000]);
    view.take(15000);
    assert.equal(view.post(), "1");
});

test("manual failure stays until retry, visibility silences and pinned completion holds", async () => {
    const view = prepare({events: [videoPost, textPost]});
    view.click("Смотреть видео");
    const old = view.video();
    view.take(8000);
    assert.equal(view.post(), "3");
    assert.ok(view.byClass("kfeed__status").textContent.includes("Повторить"));
    view.click("Повторить");
    assert.equal(old.unloaded, true);
    old.emit("ended");
    assert.equal(view.post(), "3");
    const video = view.video();
    view.document.hidden = true;
    view.document.emit("visibilitychange");
    assert.equal(video.muted, true);
    assert.equal(video.paused, true);
    assert.deepEqual(view.delays(), []);
    view.document.hidden = false;
    view.document.emit("visibilitychange");
    view.click("Пуск");
    view.click("Зафиксировать");
    video.emit("ended");
    assert.deepEqual(view.delays(), []);
    view.click("Снять фиксацию");
    assert.deepEqual(view.delays(), [15000]);

    const failing = prepare({mode: "tv", events: [videoPost]});
    failing.video().emit("error");
    assert.equal(failing.byClass("kfeed__missing").textContent, "Видео недоступно");
    assert.deepEqual(failing.delays(), []);

    const refused = prepare({mode: "tv", events: [videoPost, textPost]});
    refused.video().rejection = true;
    refused.document.emit("visibilitychange");
    await Promise.resolve();
    assert.equal(refused.post(), "1");
});

test("verified-only media URL and empty feed representations", () => {
    const empty = prepare({events: []});
    assert.equal(empty.byClass("kfeed__title").textContent, "Публикаций пока нет");
    assert.deepEqual(empty.delays(), []);
    const invalid = prepare({events: [videoPost], media: {[videoPost.video]: "https://other.invalid/video.mp4"}});
    assert.equal(invalid.video(), undefined);
    assert.equal(invalid.byClass("kfeed__missing").textContent, "Видео недоступно");
});

test("visitor state is only confirmed by server responses and clears on automatic resume", async () => {
    const attempts = [];
    const view = prepare({visitor: {
        async react(request) {
            attempts.push(request);
            if (attempts.length === 1) {
                throw new Error("offline");
            }
            return {liked: request.liked};
        },
    }});
    const heart = view.button("Сердечко");
    heart.emit("click");
    await Promise.resolve();
    assert.equal(heart.getAttribute("aria-pressed"), "false");
    assert.ok(view.byClass("kfeed__status").textContent.includes("не подтверждена"));
    heart.emit("click");
    await Promise.resolve();
    assert.equal(heart.getAttribute("aria-pressed"), "true");
    assert.deepEqual(attempts[0], attempts[1]);
    assert.match(attempts[0].request_id, /^[0-9a-f]{32}$/);
    heart.emit("click");
    await Promise.resolve();
    assert.equal(heart.getAttribute("aria-pressed"), "false");
    assert.equal(attempts[2].session, attempts[0].session);
    assert.notEqual(attempts[2].request_id, attempts[0].request_id);
    heart.emit("click");
    await Promise.resolve();
    assert.equal(heart.getAttribute("aria-pressed"), "true");
    view.take(20000);
    assert.equal(heart.getAttribute("aria-pressed"), "false");
    heart.emit("click");
    await Promise.resolve();
    assert.notEqual(attempts[4].session, attempts[0].session);
});

test("feedback retains text on refusal, retries exactly, restores the card and protects discard", async () => {
    const attempts = [];
    const received = [];
    const view = prepare({events: [videoPost, textPost], onSafeBoundary: (snapshot) => received.push(snapshot),
        visitor: {async feedback(request) {
            attempts.push(request);
            if (attempts.length < 2) {
                throw new Error("offline");
            }
            return {accepted: true};
        }},
    });
    view.click("Смотреть видео");
    const clip = view.video();
    clip.currentTime = 27.1;
    view.click("Обратная связь");
    const form = view.byClass("kfeed__form-input");
    form.value = "Would like more news";
    assert.equal(clip.paused, true);
    assert.equal(view.controller.canReplace(), false);
    assert.deepEqual(view.delays(), [75000, 90000]);
    view.click("Отправить");
    await Promise.resolve();
    assert.equal(form.value, "Would like more news");
    view.click("Отправить");
    await Promise.resolve();
    assert.equal(form.value, "");
    assert.deepEqual(attempts[0], attempts[1]);
    assert.deepEqual(Object.keys(attempts[0]).sort(), ["request_id", "session", "text"]);
    view.click("Закрыть");
    assert.equal(clip.paused, false);
    assert.equal(clip.currentTime, 27.1);

    view.click("Обратная связь");
    form.value = "Draft";
    view.click("Закрыть");
    assert.equal(view.byClass("kfeed__discard").hasAttribute("hidden"), false);
    view.click("Вернуться к сообщению");
    assert.equal(view.byClass("kfeed__discard").hasAttribute("hidden"), true);
    view.take(75000);
    assert.ok(view.find((node) => node.textContent === "Через 15 секунд форма очистится."));
    view.take(90000);
    assert.equal(form.value, "");
    assert.equal(clip.currentTime, 27.1);
    view.controller.handleBack();
    assert.equal(view.controller.canReplace(), true);
    assert.equal(received[0].postId, "3");
});

test("queued release applies after its dialog and suspend keeps current position", () => {
    const view = prepare({events: [galleryPost, textPost]});
    view.click("Зафиксировать");
    view.click("Следующее изображение");
    view.click("Обратная связь");
    assert.equal(view.controller.update({
        feed_version: 1, events: [{...galleryPost, title: "Refreshed"}, textPost], media,
    }), false);
    assert.equal(view.byClass("kfeed__title").textContent, "Gallery");
    view.click("Закрыть");
    assert.equal(view.byClass("kfeed__title").textContent, "Refreshed");
    assert.deepEqual(view.controller.snapshot(), {postId: "2", pinned: true, frame: 1});
    view.controller.suspend();
    assert.deepEqual(view.delays(), []);
    view.controller.resume();
    assert.deepEqual(view.controller.snapshot(), {postId: "2", pinned: true, frame: 1});
    const auto = prepare({mode: "tv", events: [videoPost, textPost]});
    auto.controller.suspend();
    assert.equal(auto.video().paused, true);
    assert.deepEqual(auto.delays(), []);
    auto.controller.resume();
    assert.equal(auto.video().paused, false);
    assert.equal(auto.video().muted, true);
    assert.deepEqual(auto.delays(), [8000]);
});
