"use strict";

(function () {
    const surface = document.getElementById("page-display");
    const source = document.getElementById("page-data");
    try {
        const data = JSON.parse(source.textContent);
        const media = Object.create(null);
        function addMedia(reference) {
            if (typeof reference === "string" && reference.startsWith("/static/uploads/")) {
                media[reference] = reference.slice(1);
            }
        }
        for (const event of Array.isArray(data.events) ? data.events : []) {
            if (!event) continue;
            for (const field of ["image_kiosk", "image_tv", "image_thumb"]) {
                addMedia(event[field]);
            }
            if (data.feed_version === 1) {
                if (Array.isArray(event.gallery)) event.gallery.forEach(addMedia);
                addMedia(event.video);
            }
        }
        const target = data.page && typeof data.page.target === "string" ? data.page.target : "";
        function mount(state, paused, language) {
            if (data.feed_version === 1) document.documentElement.lang = language === "en" ? "en" : "ru";
            window.kioskPage = window.KioskPageDisplay.mount(surface, {
                page: data.page,
                events: data.events,
                tags: data.tags,
                mode: target.startsWith("tv-") ? "tv" : "kiosk",
                media,
                feed_version: data.feed_version,
                feed_state: state,
                locale: document.documentElement.lang
            });
            if (paused) window.kioskPage.suspend();
            return Boolean(window.kioskPage);
        }
        if (data.feed_version === 1) {
            window.startKioskFeed = (state, paused, language) => {
                delete window.startKioskFeed;
                return mount(state, paused, language);
            };
        } else {
            mount(null, false);
        }
    } catch (error) {
        if (surface) surface.textContent = "Content unavailable";
    }
})();
