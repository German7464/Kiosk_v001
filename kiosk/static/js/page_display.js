"use strict";

(function (global) {
    const PAGE_SCHEMA = 1;
    const MAX_GRID_SIZE = 128;
    const MAX_PLACEMENTS = 256;
    const MAX_TRANSITION_MS = 86400000;
    const UNAVAILABLE = "Content unavailable";
    const EMPTY = "No content";

    function isRecord(value) {
        return Boolean(value) && typeof value === "object" && !Array.isArray(value);
    }

    function own(object, key) {
        return Object.prototype.hasOwnProperty.call(object, key);
    }

    function asText(value, fallback) {
        return typeof value === "string" ? value : (fallback || "");
    }

    function asIdentifier(value) {
        if (typeof value === "string" && value.length > 0 && value.length <= 200) {
            return value;
        }
        if (Number.isSafeInteger(value) && value >= 0) {
            return String(value);
        }
        return "";
    }

    function eventIdentifier(value) {
        if (Number.isSafeInteger(value) && value > 0) {
            return String(value);
        }
        if (typeof value === "string" && /^[1-9]\d*$/.test(value)) {
            return value;
        }
        return "";
    }

    function boundedInteger(value, minimum, maximum, fallback) {
        if (!Number.isInteger(value)) {
            return fallback;
        }
        return Math.min(maximum, Math.max(minimum, value));
    }

    function normalizeMode(value, target) {
        const requested = asText(value).trim().toLowerCase();
        if (requested === "tv" || requested === "kiosk") {
            return requested;
        }
        return asText(target).toLowerCase().startsWith("tv-") ? "tv" : "kiosk";
    }

    function normalizePage(rawPage, index) {
        if (!isRecord(rawPage)) {
            return null;
        }
        const columns = boundedInteger(rawPage.columns, 1, MAX_GRID_SIZE, 12);
        const rows = boundedInteger(rawPage.rows, 1, MAX_GRID_SIZE, 8);
        const placements = [];
        const rawPlacements = Array.isArray(rawPage.placements) ? rawPage.placements : [];
        rawPlacements.slice(0, MAX_PLACEMENTS).forEach((rawPlacement) => {
            if (!isRecord(rawPlacement)) {
                return;
            }
            const blockId = asIdentifier(rawPlacement.block);
            if (!blockId) {
                return;
            }
            const x = boundedInteger(rawPlacement.x, 0, columns - 1, 0);
            const y = boundedInteger(rawPlacement.y, 0, rows - 1, 0);
            const width = boundedInteger(rawPlacement.w, 1, columns - x, 1);
            const height = boundedInteger(rawPlacement.h, 1, rows - y, 1);
            placements.push({blockId, x, y, width, height});
        });
        return {
            id: asIdentifier(rawPage.id) || `page-${index + 1}`,
            name: asText(rawPage.name, `Page ${index + 1}`),
            columns,
            rows,
            placements,
        };
    }

    function indexRecords(value) {
        const result = new Map();
        if (!isRecord(value)) {
            return result;
        }
        Object.keys(value).forEach((key) => {
            const id = asIdentifier(key);
            if (id && isRecord(value[key])) {
                result.set(id, value[key]);
            }
        });
        return result;
    }

    function eventLookup(events) {
        const result = new Map();
        if (!Array.isArray(events)) {
            return result;
        }
        events.forEach((event) => {
            if (!isRecord(event)) {
                return;
            }
            const id = eventIdentifier(event.id);
            if (id && !result.has(id)) {
                result.set(id, event);
            }
        });
        return result;
    }

    function tagLookup(tags) {
        const result = new Map();
        if (!Array.isArray(tags)) {
            return result;
        }
        tags.forEach((tag) => {
            if (!isRecord(tag) || typeof tag.name !== "string") {
                return;
            }
            const id = eventIdentifier(tag.id);
            if (id && !result.has(tag.name)) {
                result.set(tag.name, id);
            }
        });
        return result;
    }

    function transitionDelay(value) {
        const seconds = typeof value === "number" ? value : Number(value);
        if (!Number.isFinite(seconds) || seconds <= 0) {
            return 0;
        }
        return Math.min(MAX_TRANSITION_MS, seconds * 1000);
    }

    function create(documentObject, tagName, className, text) {
        const node = documentObject.createElement(tagName);
        if (className) {
            node.className = className;
        }
        if (typeof text === "string") {
            node.textContent = text;
        }
        return node;
    }

    function setHidden(node, hidden) {
        if (hidden) {
            node.setAttribute("hidden", "");
        } else if (typeof node.removeAttribute === "function") {
            node.removeAttribute("hidden");
        } else {
            node.hidden = false;
        }
    }

    function safeMediaPath(value) {
        if (typeof value !== "string" || value.length === 0 || value.length > 2048) {
            return null;
        }
        if (value !== value.trim() || /[\u0000-\u001f\u007f\\?#]/.test(value)) {
            return null;
        }
        if (value.startsWith("//") || value.startsWith("#") || /^[a-z][a-z0-9+.-]*:/i.test(value)) {
            return null;
        }
        return value;
    }

    function mediaPath(media, reference) {
        if (!media || typeof reference !== "string" || !reference) {
            return null;
        }
        let value = null;
        if (typeof media.get === "function") {
            value = media.get(reference);
        } else if (isRecord(media) && own(media, reference)) {
            value = media[reference];
        }
        return safeMediaPath(value);
    }

    function displayMediaAvailability(event, mode, media) {
        const fields = mode === "tv"
            ? ["image_tv", "image_kiosk", "image_thumb"]
            : ["image_kiosk", "image_thumb", "image_tv"];
        let referenced = false;
        for (const field of fields) {
            const reference = event[field];
            if (typeof reference !== "string" || !reference) {
                continue;
            }
            referenced = true;
            const path = mediaPath(media, reference);
            if (path) {
                return {available: true, path};
            }
        }
        return referenced ? {available: false, path: null} : null;
    }

    const FEED_TIMING = Object.freeze({
        card: 10000, frame: 5000, reading: 20000, paused: 60000,
        ended: 15000, stalled: 8000, formWarning: 75000, formExpiry: 90000,
    });

    const FEED_EN = Object.freeze({
      "Без заголовка": "Untitled",
      "Автор не указан": "Author not specified",
      "Лента публикаций": "Feed",
      "Управление лентой": "Feed controls",
      "Обратная связь": "Feedback",
      "Свернуть текст": "Collapse text",
      "Читать текст": "Read more",
      "Снять фиксацию": "Unpin",
      "Зафиксировать": "Pin",
      "Пауза": "Pause",
      "Повторить": "Retry",
      "Пуск": "Play",
      "Без звука": "Mute",
      "Вернуть звук": "Unmute",
      "Видео недоступно. Нажмите «Повторить».": "Video unavailable. Select Retry.",
      "Видео недоступно": "Video unavailable",
      "Изображение недоступно": "Image unavailable",
      "Публикаций пока нет": "No posts yet",
      "Реакция недоступна без связи с сервером.": "Reactions require a server connection.",
      "Реакция не подтверждена. Проверьте связь и попробуйте ещё раз.": "Reaction not confirmed. Check your connection and try again.",
      "Через 15 секунд форма очистится.": "This form will clear in 15 seconds.",
      "Сервер недоступен. Сообщение не отправлено.": "Server unavailable. Message not sent.",
      "Сообщение отправлено.": "Message sent.",
      "Сообщение не отправлено. Попробуйте ещё раз.": "Message not sent. Try again.",
      "Продолжить показ": "Resume slideshow",
      "Предыдущий пост": "Previous post",
      "Следующий пост": "Next post",
      "Сердечко": "Like",
      "Смотреть видео": "Watch video",
      "Уменьшить громкость": "Lower volume",
      "Увеличить громкость": "Raise volume",
      "Позиция видео": "Video position",
      "Предыдущее изображение": "Previous image",
      "Следующее изображение": "Next image",
      "Полный экран": "Full screen",
      "Закрыть видео": "Close video",
      "Сообщение": "Message",
      "Отправить": "Send",
      "Закрыть": "Close",
      "Вернуться к сообщению": "Keep editing",
      "Удалить сообщение": "Discard message",
      "Удалить набранное сообщение?": "Discard this message?"
    });

    function feedEntries(options, mode, t) {
        const labels = new Map((Array.isArray(options.tags) ? options.tags : [])
            .filter(isRecord).map((tag) => [eventIdentifier(tag.id), asText(tag.name)]));
        const seen = new Set();

        function resolve(reference, extension) {
            if (typeof reference !== "string"
                || !/^\/static\/uploads\/(?:[a-z0-9_-]+\/)*[a-z0-9_.-]+\.[a-z0-9]+$/i.test(reference)
                || !extension.test(reference)) {
                return null;
            }
            return mediaPath(options.media, reference);
        }

        return (Array.isArray(options.events) ? options.events : []).flatMap((event) => {
            if (!isRecord(event)) {
                return [];
            }
            const id = eventIdentifier(event.id);
            if (!id || seen.has(id)) {
                return [];
            }
            seen.add(id);
            const gallery = (Array.isArray(event.gallery) ? event.gallery : []).slice(0, 3)
                .map((reference) => resolve(reference, /\.(?:jpeg|jpg|png)$/i));
            const legacy = displayMediaAvailability(event, mode, options.media);
            const video = resolve(event.video, /\.mp4$/i);
            const short = asText(event.short_description);
            const full = asText(event.text) || asText(event.full_description) || asText(event.description) || short;
            return [{
                id, title: asText(event.title, t("Без заголовка")),
                author: asText(event.author_name).trim() || t("Автор не указан"),
                short: short || full, full, gallery: gallery.length ? gallery : (legacy ? [legacy.path] : []),
                video, missingVideo: Boolean(event.video && !video),
                tags: (Array.isArray(event.tag_ids) ? event.tag_ids.map((value) => labels.get(eventIdentifier(value)))
                    : (Array.isArray(event.tags) ? event.tags.map((tag) => asText(tag)) : [])).filter(Boolean),
            }];
        });
    }

    function mountFeed(container, initial, documentObject) {
        const windowObject = documentObject.defaultView;
        const locale = initial.locale === "en" ? "en" : "ru";
        const t = (label) => locale === "en" ? (FEED_EN[label] || label) : label;
        const root = create(documentObject, "section", "kpd kfeed");
        root.setAttribute("lang", locale);
        const content = create(documentObject, "div", "kfeed__content");
        const card = create(documentObject, "article", "kfeed__card");
        const title = create(documentObject, "h1", "kfeed__title");
        const author = create(documentObject, "p", "kfeed__author");
        const description = create(documentObject, "p", "kfeed__description");
        const tags = create(documentObject, "ul", "kfeed__tags");
        const stage = create(documentObject, "div", "kfeed__media");
        const asset = create(documentObject, "div", "kfeed__asset");
        const controls = create(documentObject, "div", "kfeed__video-controls");
        const galleryControls = create(documentObject, "div", "kfeed__gallery-controls");
        const footer = create(documentObject, "nav", "kfeed__footer");
        const status = create(documentObject, "p", "kfeed__status");
        const modal = create(documentObject, "div", "kfeed__modal");
        const listeners = [];
        const timers = new Map();
        const likes = new Map();
        const pendingLikes = new Map();
        let options = initial;
        let mode;
        let entries = [];
        let index = 0;
        let frame = 0;
        let pinned = false;
        let reading = false;
        let expandedText = false;
        let destroyed = false;
        let player = null;
        let manual = null;
        let dialog = null;
        let queued = null;
        let pointer = null;
        let session = null;
        let volume = 100;
        let lastVolume = 100;
        let manualPosition = 0;
        let nativeFullscreen = false;
        let failure = false;
        let suspended = false;

        root.setAttribute("aria-label", t("Лента публикаций"));
        footer.setAttribute("aria-label", t("Управление лентой"));
        description.setAttribute("tabindex", "0");
        status.setAttribute("role", "status");
        modal.setAttribute("role", "dialog");
        modal.setAttribute("aria-modal", "true");
        modal.setAttribute("aria-label", t("Обратная связь"));

        function listen(node, type, callback, options) {
            node.addEventListener(type, callback, options);
            return () => node.removeEventListener(type, callback, Boolean(options?.capture));
        }

        function on(node, type, callback, options) {
            listeners.push(listen(node, type, callback, options));
        }

        function button(label, event, ariaLabel) {
            const node = create(documentObject, "button", "kfeed__button", label);
            node.type = "button";
            if (ariaLabel) {
                node.setAttribute("aria-label", ariaLabel);
            }
            on(node, "click", event);
            return node;
        }

        function append(parent, ...nodes) {
            for (const node of nodes) {
                parent.appendChild(node);
            }
        }

        function clearTimer(name) {
            if (timers.has(name)) {
                windowObject.clearTimeout(timers.get(name));
                timers.delete(name);
            }
        }

        function later(name, delay, callback) {
            clearTimer(name);
            if (destroyed || (inactive() && name !== "formWarn" && name !== "formExpire")) {
                return;
            }
            timers.set(name, windowObject.setTimeout(() => {
                timers.delete(name);
                if (!destroyed) {
                    callback();
                }
            }, delay));
        }

        function nextId() {
            const crypto = windowObject.crypto;
            if (!crypto || typeof crypto.getRandomValues !== "function") {
                throw new Error("Visitor session unavailable");
            }
            return Array.from(crypto.getRandomValues(new Uint8Array(16)),
                (value) => value.toString(16).padStart(2, "0")).join("");
        }

        function current() {
            return entries[index];
        }

        function inactive() {
            return suspended || Boolean(documentObject.hidden);
        }

        function canReplace() {
            return !destroyed && !dialog && (!manual || manual.phase === "ended");
        }

        function snapshot() {
            return {postId: current()?.id || null, pinned, frame};
        }

        function safeBoundary() {
            if (!canReplace()) {
                return false;
            }
            if (queued) {
                const next = queued;
                queued = null;
                apply(next, snapshot());
                return true;
            }
            if (typeof options.onSafeBoundary === "function") {
                options.onSafeBoundary(snapshot());
            }
            return false;
        }

        function note(text) {
            status.textContent = text;
            setHidden(status, !text);
        }

        function closeSession() {
            session = null;
            likes.clear();
            pendingLikes.clear();
            note("");
            refreshControls();
        }

        function displayDescription() {
            const entry = current();
            description.textContent = entry ? (expandedText ? entry.full : entry.short) : "";
            description.setAttribute("data-expanded", String(expandedText));
            moreButton.setAttribute("aria-expanded", String(expandedText));
            moreButton.textContent = expandedText ? t("Свернуть текст") : t("Читать текст");
            setHidden(moreButton, !entry || mode === "tv" || (!expandedText && !entry.full));
            setHidden(description, !description.textContent);
        }

        function refreshControls() {
            const entry = current();
            const playing = manual?.phase === "playing";
            const busy = Boolean(dialog || playing);
            previousButton.disabled = busy || entries.length < 2;
            nextButton.disabled = busy || entries.length < 2;
            pinButton.textContent = pinned ? t("Снять фиксацию") : t("Зафиксировать");
            pinButton.setAttribute("aria-pressed", String(pinned));
            likeButton.setAttribute("aria-pressed", String(Boolean(entry && likes.get(entry.id))));
            likeButton.textContent = entry && likes.get(entry.id) ? "♥" : "♡";
            likeButton.disabled = !entry || pendingLikes.get(entry.id)?.busy === true;
            setHidden(pinButton, !entry);
            setHidden(continueButton, !entry || (!pinned && !reading && !manual));
            setHidden(likeButton, !entry);
            setHidden(watchButton, !entry?.video || Boolean(manual));
            setHidden(galleryControls, mode === "tv" || !entry || entry.gallery.length < 2);
            galleryCount.textContent = entry?.gallery.length ? (frame + 1) + " / " + entry.gallery.length : "";
            setHidden(controls, !manual);
            playButton.textContent = playing ? t("Пауза") : (manual?.phase === "error" ? t("Повторить") : t("Пуск"));
            muteButton.textContent = volume ? t("Без звука") : t("Вернуть звук");
            muteButton.setAttribute("aria-pressed", String(volume === 0));
            volumeText.textContent = volume + "%";
        }

        function schedule() {
            clearTimer("cycle");
            if (inactive() || dialog || !current()) {
                return;
            }
            if (manual) {
                if (!pinned && manual.phase === "ended") {
                    later("cycle", FEED_TIMING.ended, () => {
                        closeSession();
                        showPost(index + 1);
                    });
                } else if (!pinned && manual.phase !== "playing") {
                    later("cycle", FEED_TIMING.paused, resumeCycle);
                }
                return;
            }
            if (pinned) {
                return;
            }
            if (reading) {
                later("cycle", FEED_TIMING.reading, resumeCycle);
                return;
            }
            if (!current().video || failure) {
                if (failure && entries.length === 1 && current().gallery.length <= 1) {
                    return;
                }
                later("cycle", current().gallery.length > 1 ? FEED_TIMING.frame : FEED_TIMING.card, () => {
                    if (frame + 1 < current().gallery.length) {
                        showFrame(frame + 1);
                    } else {
                        showPost(index + 1);
                    }
                });
            }
        }

        function activity() {
            if (mode === "tv" || dialog || !current()) {
                return;
            }
            if (!manual) {
                reading = true;
                stopPlayback();
            }
            refreshControls();
            schedule();
        }

        function resumeCycle() {
            if (dialog) {
                return;
            }
            reading = false;
            pinned = false;
            const wasManual = Boolean(manual);
            if (wasManual) {
                manualPosition = Number(player?.node.currentTime) || 0;
                manual = null;
                leaveFullscreen();
            }
            closeSession();
            if (wasManual && safeBoundary()) {
                return;
            }
            if (wasManual && failure) {
                showAsset();
            } else {
                syncPlayback();
            }
            refreshControls();
            schedule();
        }


        function clearPlayer() {
            if (player) {
                const previous = player;
                player = null;
                previous.dispose.forEach((remove) => remove());
                previous.node.pause();
                previous.node.removeAttribute("src");
                previous.node.load();
            }
            clearTimer("stall");
        }

        function stopPlayback() {
            if (player) {
                player.playRequest += 1;
                player.node.muted = true;
                player.node.pause();
            }
            clearTimer("stall");
        }

        function syncPlayback() {
            if (!player || failure) {
                return;
            }
            if (inactive() || dialog || (manual ? manual.phase !== "playing" : pinned || reading)) {
                stopPlayback();
                return;
            }
            startPlayback();
        }

        function watchProgress() {
            if (!player || inactive() || dialog) {
                return;
            }
            const active = player;
            const position = Number(active.node.currentTime);
            if (position > active.progress + 0.02 || position < active.progress) {
                active.progress = position;
                clearTimer("stall");
            }
            if (!timers.has("stall")) {
                later("stall", FEED_TIMING.stalled, () => {
                    if (player === active) {
                        mediaFailed(active);
                    }
                });
            }
        }

        function startPlayback() {
            const active = player;
            const request = ++active.playRequest;
            active.node.muted = !manual || volume === 0;
            active.node.volume = volume / 100;
            const failed = () => {
                if (active === player && request === active.playRequest) {
                    mediaFailed(active);
                }
            };
            try {
                const started = active.node.play();
                started?.catch(failed);
                if (active === player) {
                    watchProgress();
                }
            } catch (_) {
                failed();
            }
        }

        function updateVideoTime() {
            const node = player?.node;
            const duration = Number(node?.duration) || 0;
            const position = Number(node?.currentTime) || 0;
            seek.disabled = !Number.isFinite(duration) || duration <= 0;
            seek.max = seek.disabled ? "0" : String(duration);
            seek.value = String(position);
            function clock(seconds) {
                const amount = Math.floor(seconds);
                return Math.floor(amount / 60) + ":" + String(amount % 60).padStart(2, "0");
            }
            videoTime.textContent = clock(position) + " / " + clock(seek.disabled ? 0 : duration);
        }

        function mediaFailed(active) {
            if (active !== player) {
                return;
            }
            stopPlayback();
            failure = true;
            if (manual) {
                manual.phase = "error";
                manualPosition = Number(active.node.currentTime) || 0;
                note(t("Видео недоступно. Нажмите «Повторить»."));
                refreshControls();
                schedule();
            } else if (dialog || reading || pinned || inactive() || entries.length === 1) {
                clearPlayer();
                asset.replaceChildren(create(documentObject, "span", "kfeed__missing", t("Видео недоступно")));
                schedule();
            } else {
                showPost(index + 1);
            }
        }

        function videoEnded(active) {
            if (active !== player) {
                return;
            }
            clearTimer("stall");
            if (dialog || inactive()) {
                return;
            }
            if (!manual) {
                if (!reading && !pinned) {
                    showPost(index + 1);
                }
                return;
            }
            manual.phase = "ended";
            if (!safeBoundary()) {
                refreshControls();
                schedule();
            }
        }

        function showAsset() {
            clearPlayer();
            failure = false;
            asset.replaceChildren();
            const entry = current();
            if (entry?.video) {
                const node = create(documentObject, "video", "kfeed__picture");
                const active = {node, dispose: [], progress: -1, playRequest: 0};
                player = active;
                function bind(type, handler) {
                    active.dispose.push(listen(node, type, () => {
                        if (player === active) {
                            handler();
                        }
                    }));
                }
                bind("error", () => mediaFailed(active));
                bind("ended", () => videoEnded(active));
                bind("timeupdate", () => {
                    updateVideoTime();
                    if (!node.paused && !node.ended) {
                        watchProgress();
                    }
                });
                bind("loadedmetadata", () => {
                    if (manual && manualPosition && Number.isFinite(node.duration)) {
                        node.currentTime = Math.min(manualPosition, node.duration);
                    }
                    updateVideoTime();
                });
                node.preload = "auto";
                node.muted = true;
                node.setAttribute("playsinline", "");
                node.setAttribute("aria-label", entry.title);
                node.setAttribute("src", entry.video);
                asset.appendChild(node);
                syncPlayback();
            } else if (entry?.missingVideo) {
                asset.appendChild(create(documentObject, "span", "kfeed__missing", t("Видео недоступно")));
            } else if (entry?.gallery.length) {
                const image = entry.gallery[frame] ? create(documentObject, "img", "kfeed__picture") : null;
                if (image) {
                    image.setAttribute("alt", entry.title);
                    image.setAttribute("referrerpolicy", "no-referrer");
                    image.setAttribute("src", entry.gallery[frame]);
                    image.addEventListener("error", () => {
                        if (image.parentNode === asset) {
                            asset.replaceChildren(create(documentObject, "span", "kfeed__missing", t("Изображение недоступно")));
                        }
                    }, {once: true});
                    asset.appendChild(image);
                } else {
                    asset.appendChild(create(documentObject, "span", "kfeed__missing", t("Изображение недоступно")));
                }
            }
            setHidden(stage, !entry || !entry.video && !entry.missingVideo && !entry.gallery.length);
        }

        function showFrame(value) {
            const count = current()?.gallery.length || 0;
            if (!count) {
                return;
            }
            frame = (value + count) % count;
            showAsset();
            refreshControls();
            schedule();
        }

        function renderPost() {
            const entry = current();
            card.setAttribute("data-post-id", entry?.id || "");
            title.textContent = entry?.title || t("Публикаций пока нет");
            author.textContent = entry?.author || "";
            setHidden(author, !entry);
            tags.replaceChildren(...(entry?.tags || []).map((name) => create(documentObject, "li", "", name)));
            setHidden(tags, !entry?.tags.length);
            displayDescription();
            showAsset();
            refreshControls();
            schedule();
        }

        function showPost(value, initiated = false) {
            if (!entries.length || dialog || (initiated && manual?.phase === "playing")) {
                return;
            }
            pinned = false;
            reading = initiated;
            manual = null;
            manualPosition = 0;
            leaveFullscreen();
            index = (value + entries.length) % entries.length;
            frame = 0;
            expandedText = false;
            description.scrollTop = 0;
            note("");
            renderPost();
            safeBoundary();
        }

        function setVolume(value) {
            volume = Math.max(0, Math.min(100, value));
            if (volume) {
                lastVolume = volume;
            }
            if (player && manual && !inactive() && !dialog) {
                player.node.volume = volume / 100;
                player.node.muted = volume === 0;
            }
            refreshControls();
            schedule();
        }

        function manualPlay() {
            if (!current()?.video || dialog) {
                return;
            }
            const previousPhase = manual?.phase;
            if (previousPhase === "playing") {
                manual.phase = "paused";
                stopPlayback();
            } else {
                manual = {phase: "playing"};
                note("");
                if (!player || failure) {
                    showAsset();
                } else {
                    if (previousPhase === "ended" || player.node.ended) {
                        player.node.currentTime = 0;
                    } else if (!previousPhase && manualPosition && Number.isFinite(player.node.duration)) {
                        player.node.currentTime = Math.min(manualPosition, player.node.duration);
                    }
                    startPlayback();
                }
            }
            refreshControls();
            schedule();
        }

        function leaveFullscreen() {
            stage.removeAttribute("data-fullscreen");
            nativeFullscreen = false;
            if (documentObject.fullscreenElement === stage && typeof documentObject.exitFullscreen === "function") {
                documentObject.exitFullscreen().catch(() => {});
            }
        }

        function toggleFullscreen() {
            if (stage.getAttribute("data-fullscreen") === "true") {
                leaveFullscreen();
            } else {
                stage.setAttribute("data-fullscreen", "true");
                if (typeof stage.requestFullscreen === "function") {
                    stage.requestFullscreen().then(() => {
                        if (stage.getAttribute("data-fullscreen") === "true") {
                            nativeFullscreen = true;
                        } else {
                            leaveFullscreen();
                        }
                    }).catch(() => {});
                }
            }
            schedule();
        }

        function closeVideo() {
            if (!manual) {
                return false;
            }
            manualPosition = Number(player?.node.currentTime) || 0;
            manual = null;
            reading = true;
            stopPlayback();
            leaveFullscreen();
            note("");
            refreshControls();
            schedule();
            safeBoundary();
            return true;
        }


        async function react() {
            const entry = current();
            if (!entry || pendingLikes.get(entry.id)?.busy) {
                return;
            }
            activity();
            if (typeof options.visitor?.react !== "function") {
                note(t("Реакция недоступна без связи с сервером."));
                return;
            }
            let request;
            let activeSession;
            try {
                activeSession = session ||= nextId();
                const liked = !likes.get(entry.id);
                request = pendingLikes.get(entry.id);
                if (!request || request.liked !== liked) {
                    const payload = {post_id: entry.id, session: activeSession, liked, request_id: nextId()};
                    request = {payload, liked, busy: false};
                    pendingLikes.set(entry.id, request);
                }
                request.busy = true;
                refreshControls();
                const result = await options.visitor.react(request.payload);
                if (destroyed || activeSession !== session) {
                    return;
                }
                if (result?.liked !== liked) {
                    throw new Error("Reaction not confirmed");
                }
                likes.set(entry.id, liked);
                pendingLikes.delete(entry.id);
                note("");
            } catch (_) {
                if (!destroyed && (!activeSession || activeSession === session)) {
                    note(t("Реакция не подтверждена. Проверьте связь и попробуйте ещё раз."));
                }
            } finally {
                if (request) {
                    request.busy = false;
                }
                if (!destroyed) {
                    refreshControls();
                }
            }
        }

        function warnForm() {
            if (!dialog) {
                return;
            }
            formWarning.textContent = "";
            later("formWarn", FEED_TIMING.formWarning, () => {
                formWarning.textContent = t("Через 15 секунд форма очистится.");
            });
            later("formExpire", FEED_TIMING.formExpiry, () => closeForm(true));
        }

        function openForm() {
            if (dialog) {
                return;
            }
            dialog = {request: null, busy: false};
            setHidden(discard, true);
            stopPlayback();
            leaveFullscreen();
            setHidden(modal, false);
            content.inert = true;
            formInput.value = "";
            formStatus.textContent = "";
            formSend.disabled = false;
            formInput.focus();
            warnForm();
            schedule();
        }

        function closeForm(force) {
            if (!dialog) {
                return false;
            }
            if (!force && formInput.value.trim()) {
                setHidden(discard, false);
                discardKeep.focus();
                return true;
            }
            dialog = null;
            clearTimer("formWarn");
            clearTimer("formExpire");
            formInput.value = "";
            formStatus.textContent = "";
            formWarning.textContent = "";
            content.inert = false;
            setHidden(modal, true);
            feedbackButton.focus();
            if (!safeBoundary()) {
                syncPlayback();
                schedule();
            }
            return true;
        }

        async function sendFeedback() {
            const box = dialog;
            const value = formInput.value.trim();
            if (!box || box.busy || !value || value.length > 1000) {
                return;
            }
            warnForm();
            if (typeof options.visitor?.feedback !== "function") {
                formStatus.textContent = t("Сервер недоступен. Сообщение не отправлено.");
                return;
            }
            try {
                const activeSession = session ||= nextId();
                if (!box.request || box.request.text !== value) {
                    box.request = {session: activeSession, text: value, request_id: nextId()};
                }
                box.busy = true;
                formSend.disabled = true;
                const result = await options.visitor.feedback(box.request);
                if (dialog !== box || destroyed) {
                    return;
                }
                if (result?.accepted !== true && result?.success !== true) {
                    throw new Error("Feedback not confirmed");
                }
                if (formInput.value.trim() === value) {
                    formInput.value = "";
                }
                formStatus.textContent = t("Сообщение отправлено.");
                box.request = null;
            } catch (_) {
                if (!destroyed && dialog === box) {
                    formStatus.textContent = t("Сообщение не отправлено. Попробуйте ещё раз.");
                }
            } finally {
                if (!destroyed && dialog === box) {
                    box.busy = false;
                    formSend.disabled = false;
                }
            }
        }

        function handleBack() {
            return closeForm(false) || closeVideo();
        }

        function apply(next, state) {
            options = isRecord(next) ? next : {};
            mode = normalizeMode(options.mode, options.page?.target);
            entries = feedEntries(options, mode, t);
            const selected = entries.findIndex((entry) => entry.id === state?.postId);
            index = Math.max(0, selected);
            pinned = mode === "kiosk" && selected >= 0 && state.pinned === true;
            frame = selected >= 0 ? boundedInteger(state.frame, 0,
                Math.max(0, (current()?.gallery.length || 0) - 1), 0) : 0;
            manual = null;
            manualPosition = 0;
            reading = false;
            expandedText = false;
            description.scrollTop = 0;
            root.setAttribute("data-mode", mode);
            setHidden(footer, mode === "tv");
            leaveFullscreen();
            closeSession();
            renderPost();
        }

        function update(next) {
            if (destroyed || next?.feed_version !== 1) {
                return false;
            }
            if (!canReplace()) {
                queued = next;
                return false;
            }
            apply(next, snapshot());
            return true;
        }

        function destroy() {
            if (destroyed) {
                return;
            }
            destroyed = true;
            queued = null;
            dialog = null;
            leaveFullscreen();
            clearPlayer();
            for (const name of timers.keys()) {
                clearTimer(name);
            }
            listeners.forEach((remove) => remove());
            if (root.parentNode === container) {
                container.replaceChildren();
            }
        }

        const moreButton = button(t("Читать текст"), () => {
            expandedText = !expandedText;
            displayDescription();
            activity();
        });
        const pinButton = button(t("Зафиксировать"), () => {
            pinned = !pinned;
            activity();
        });
        const continueButton = button(t("Продолжить показ"), resumeCycle);
        const previousButton = button(t("Предыдущий пост"), () => showPost(index - 1, true));
        const nextButton = button(t("Следующий пост"), () => showPost(index + 1, true));
        const likeButton = button("♡", react, t("Сердечко"));
        const feedbackButton = button(t("Обратная связь"), openForm);
        const watchButton = button(t("Смотреть видео"), manualPlay);
        const playButton = button(t("Пуск"), manualPlay);
        const muteButton = button(t("Без звука"), () => setVolume(volume ? 0 : lastVolume));
        const volumeDown = button("−", () => setVolume(volume - 10), t("Уменьшить громкость"));
        const volumeUp = button("+", () => setVolume(volume + 10), t("Увеличить громкость"));
        const volumeText = create(documentObject, "output", "kfeed__volume");
        const videoTime = create(documentObject, "output", "kfeed__time");
        const seek = create(documentObject, "input", "kfeed__seek");
        seek.type = "range";
        seek.min = "0";
        seek.step = "0.1";
        seek.setAttribute("aria-label", t("Позиция видео"));
        on(seek, "input", () => {
            if (player && manual && !seek.disabled) {
                player.node.currentTime = Number(seek.value);
                manualPosition = Number(seek.value);
                updateVideoTime();
                schedule();
            }
        });
        const galleryCount = create(documentObject, "output", "kfeed__gallery-count");
        const stepImage = (distance) => {
            activity();
            showFrame(frame + distance);
        };
        append(galleryControls, button("←", () => stepImage(-1), t("Предыдущее изображение")),
            galleryCount, button("→", () => stepImage(1), t("Следующее изображение")));
        append(controls, playButton, seek, videoTime, muteButton, volumeDown, volumeText, volumeUp,
            button(t("Полный экран"), toggleFullscreen), button(t("Закрыть видео"), closeVideo));
        append(stage, asset, galleryControls, controls);
        const copy = create(documentObject, "div", "kfeed__copy");
        append(copy, author, title, description, moreButton, tags);
        append(card, stage, copy);
        append(footer, previousButton, nextButton, pinButton, continueButton, watchButton, likeButton, feedbackButton);
        append(content, card, footer, status);

        const formInput = create(documentObject, "textarea", "kfeed__form-input");
        formInput.maxLength = 1000;
        formInput.setAttribute("aria-label", t("Сообщение"));
        const formStatus = create(documentObject, "p", "", "");
        formStatus.setAttribute("role", "status");
        const formWarning = create(documentObject, "p", "", "");
        formWarning.setAttribute("role", "status");
        const formActions = create(documentObject, "div", "kfeed__form-actions");
        const formSend = button(t("Отправить"), sendFeedback);
        const formClose = button(t("Закрыть"), () => closeForm(false));
        append(formActions, formSend, formClose);
        const discard = create(documentObject, "div", "kfeed__discard");
        const discardKeep = button(t("Вернуться к сообщению"), () => {
            setHidden(discard, true);
            formInput.focus();
        });
        const discardDrop = button(t("Удалить сообщение"), () => closeForm(true));
        append(discard, create(documentObject, "p", "", t("Удалить набранное сообщение?")),
            discardKeep, discardDrop);
        const formPanel = create(documentObject, "div", "kfeed__form");
        append(formPanel, create(documentObject, "h2", "", t("Обратная связь")),
            formInput, formWarning, formStatus, formActions, discard);
        append(modal, formPanel);
        setHidden(modal, true);
        append(root, content, modal);
        container.replaceChildren(root);

        on(modal, "input", warnForm);
        on(modal, "pointerdown", warnForm);
        on(modal, "keydown", warnForm);
        on(description, "scroll", () => {
            if (expandedText) {
                activity();
            }
        }, {passive: true});
        on(content, "pointerdown", (event) => {
            if (event.button !== 0 || mode === "tv" || dialog || manual) {
                return;
            }
            if (event.target?.closest?.("button, input, textarea, .kfeed__description[data-expanded='true']")) {
                return;
            }
            activity();
            pointer = {id: event.pointerId, x: event.clientX, y: event.clientY};
        });
        on(content, "pointercancel", () => { pointer = null; });
        on(content, "pointerup", (event) => {
            const start = pointer;
            pointer = null;
            if (!start || start.id !== event.pointerId || dialog || manual) {
                return;
            }
            const x = event.clientX - start.x, y = event.clientY - start.y;
            activity();
            if (Math.abs(y) >= 48 && Math.abs(y) > Math.abs(x) * 1.15) {
                showPost(index + (y < 0 ? 1 : -1), true);
            } else if (Math.abs(x) >= 48 && Math.abs(x) > Math.abs(y) * 1.15) {
                stepImage(x < 0 ? 1 : -1);
            }
        });
        on(documentObject, "fullscreenchange", () => {
            if (nativeFullscreen && documentObject.fullscreenElement !== stage) {
                closeVideo();
            }
        });
        on(documentObject, "keydown", (event) => {
            if (event.key === "Escape" && handleBack()) {
                event.preventDefault();
            }
        });
        function changeAvailability() {
            if (inactive() && manual?.phase === "playing") {
                manual.phase = "paused";
                refreshControls();
            }
            syncPlayback();
            schedule();
        }
        on(documentObject, "visibilitychange", changeAvailability);
        on(windowObject, "pagehide", destroy);
        apply(initial, initial.feed_state);
        return {destroy, update, snapshot, canReplace, handleBack,
            suspend: () => { suspended = true; changeAvailability(); },
            resume: () => { suspended = false; changeAvailability(); },
            next: () => showPost(index + 1, true), previous: () => showPost(index - 1, true)};
    }

    function mount(container, options) {
        if (!container || typeof container.replaceChildren !== "function") {
            throw new TypeError("KioskPageDisplay requires a container element");
        }
        const documentObject = container.ownerDocument || (typeof document !== "undefined" ? document : null);
        if (!documentObject || typeof documentObject.createElement !== "function") {
            throw new TypeError("KioskPageDisplay requires a document");
        }
        const windowObject = documentObject.defaultView || (typeof window !== "undefined" ? window : null);
        const bootstrap = isRecord(options) ? options : {};
        if (bootstrap.feed_version === 1) {
            return mountFeed(container, bootstrap, documentObject);
        }
        const page = isRecord(bootstrap.page) ? bootstrap.page : null;
        const mode = normalizeMode(bootstrap.mode, page && page.target);
        const target = asText(page && page.target, "display").slice(0, 200);
        const orientation = /(?:^|-)portrait(?:-|$)/i.test(target) ? "portrait" : "landscape";
        const root = create(documentObject, "div", "kpd");
        const stage = create(documentObject, "div", "kpd__stage");
        const navigation = create(documentObject, "nav", "kpd__nav");
        const listeners = [];
        const blockBodies = [];
        let selectedIndex = 0;
        let autoTimer = null;
        let destroyed = false;
        let resizeObserver = null;
        let pointerStart = null;
        let pages = [];
        let blocks = new Map();
        let datasets = new Map();
        let eventsById = new Map();
        let tagsByName = new Map();
        const media = bootstrap.media;
        let transitionMilliseconds = 0;
        let pageNameNode = null;
        let pageCounterNode = null;

        root.setAttribute("data-mode", mode);
        root.setAttribute("data-target", target || "display");
        root.setAttribute("data-orientation", orientation);
        root.setAttribute("role", "region");
        root.setAttribute("aria-label", target ? `${target} display` : "Display");
        if (mode === "kiosk") {
            root.setAttribute("tabindex", "0");
        }
        navigation.setAttribute("aria-label", "Pages");
        setHidden(navigation, true);
        root.appendChild(stage);
        root.appendChild(navigation);
        container.replaceChildren(root);

        function listen(targetNode, type, handler, listenerOptions) {
            if (!targetNode || typeof targetNode.addEventListener !== "function") {
                return;
            }
            targetNode.addEventListener(type, handler, listenerOptions);
            listeners.push({
                target: targetNode,
                type,
                handler,
                capture: Boolean(listenerOptions && listenerOptions.capture),
            });
        }

        function clearAutoTimer() {
            if (autoTimer !== null && windowObject && typeof windowObject.clearTimeout === "function") {
                windowObject.clearTimeout(autoTimer);
            }
            autoTimer = null;
        }

        function documentHidden() {
            return Boolean(documentObject.hidden);
        }

        function scheduleAutoTransition() {
            clearAutoTimer();
            if (destroyed || mode !== "tv" || pages.length < 2 || transitionMilliseconds <= 0
                || documentHidden() || !windowObject || typeof windowObject.setTimeout !== "function") {
                return;
            }
            autoTimer = windowObject.setTimeout(() => {
                autoTimer = null;
                if (!destroyed) {
                    showPage(selectedIndex + 1);
                }
            }, transitionMilliseconds);
        }

        function refreshOverflow() {
            blockBodies.forEach((entry) => {
                const body = entry.body;
                const overflowing = Number(body.scrollHeight) > Number(body.clientHeight) + 1
                    || Number(body.scrollWidth) > Number(body.clientWidth) + 1;
                entry.element.setAttribute("data-overflow", overflowing ? "true" : "false");
            });
        }

        function fallbackNode(message) {
            return create(documentObject, "p", "kpd-block__fallback", message);
        }

        function buildMedia(event, title) {
            const availability = displayMediaAvailability(event, mode, media);
            if (!availability) {
                return null;
            }
            const mediaNode = create(documentObject, "div", "kpd-event__media");
            if (!availability.available) {
                mediaNode.appendChild(create(documentObject, "span", "kpd-event__media-placeholder", "Image unavailable"));
                return mediaNode;
            }
            const image = create(documentObject, "img", "kpd-event__image");
            image.setAttribute("src", availability.path);
            image.setAttribute("alt", title);
            image.setAttribute("loading", "lazy");
            image.setAttribute("decoding", "async");
            image.setAttribute("referrerpolicy", "no-referrer");
            const replaceImage = () => {
                if (image.parentNode && typeof image.replaceWith === "function") {
                    image.replaceWith(create(documentObject, "span", "kpd-event__media-placeholder", "Image unavailable"));
                }
            };
            listen(image, "error", replaceImage, {once: true});
            mediaNode.appendChild(image);
            return mediaNode;
        }

        function buildEvent(event) {
            const item = create(documentObject, "li", "kpd-event");
            const id = eventIdentifier(event.id);
            if (id) {
                item.setAttribute("data-event-id", id);
            }
            const titleText = asText(event.title, "Untitled event");
            const mediaNode = buildMedia(event, titleText);
            if (mediaNode) {
                item.appendChild(mediaNode);
            }
            const copy = create(documentObject, "div", "kpd-event__copy");
            const meta = create(documentObject, "div", "kpd-event__meta");
            const dateText = asText(event.event_date);
            const placeText = asText(event.place);
            if (dateText) {
                meta.appendChild(create(documentObject, "span", "kpd-event__date", dateText));
            }
            if (placeText) {
                meta.appendChild(create(documentObject, "span", "kpd-event__place", placeText));
            }
            if (meta.childNodes.length > 0) {
                copy.appendChild(meta);
            }
            copy.appendChild(create(documentObject, "h3", "kpd-event__title", titleText));
            const descriptionText = asText(event.short_description) || asText(event.full_description);
            if (descriptionText) {
                copy.appendChild(create(documentObject, "p", "kpd-event__description", descriptionText));
            }
            item.appendChild(copy);
            return item;
        }

        function resolveBlockEvents(block, dataset) {
            if (!Array.isArray(dataset.events)) {
                return {state: "unavailable", events: []};
            }
            const ids = [];
            for (const value of dataset.events) {
                const id = eventIdentifier(value);
                if (!id) {
                    return {state: "unavailable", events: []};
                }
                ids.push(id);
            }
            const loaded = ids.map((id) => eventsById.get(id)).filter(Boolean);
            if (ids.length > 0 && loaded.length === 0) {
                return {state: "unavailable", events: []};
            }
            const requestedTags = Array.isArray(block.tags) ? block.tags : [];
            let filtered = loaded;
            if (requestedTags.length > 0) {
                if (!requestedTags.every((name) => typeof name === "string")) {
                    return {state: "unavailable", events: []};
                }
                const selectedTags = new Set();
                requestedTags.forEach((name) => {
                    const tagId = tagsByName.get(name);
                    if (tagId) {
                        selectedTags.add(tagId);
                    }
                });
                if (selectedTags.size === 0) {
                    filtered = [];
                } else {
                    filtered = loaded.filter((event) => Array.isArray(event.tag_ids)
                        && event.tag_ids.some((tagId) => selectedTags.has(eventIdentifier(tagId))));
                }
            }
            if (Number.isInteger(block.limit) && block.limit >= 0) {
                filtered = filtered.slice(0, block.limit);
            }
            return {state: filtered.length > 0 ? "ready" : "empty", events: filtered};
        }

        function buildBlock(blockId, placement) {
            const block = blocks.get(blockId);
            const blockNode = create(documentObject, "article", "kpd-block");
            blockNode.setAttribute("data-block-id", blockId);
            blockNode.setAttribute("data-grid-x", String(placement.x));
            blockNode.setAttribute("data-grid-y", String(placement.y));
            blockNode.setAttribute("data-grid-width", String(placement.width));
            blockNode.setAttribute("data-grid-height", String(placement.height));
            blockNode.style.setProperty("grid-column", `${placement.x + 1} / span ${placement.width}`);
            blockNode.style.setProperty("grid-row", `${placement.y + 1} / span ${placement.height}`);
            if (!block) {
                blockNode.setAttribute("data-state", "unavailable");
                blockNode.appendChild(fallbackNode(UNAVAILABLE));
                return blockNode;
            }
            const appearance = block.appearance === "list" ? "list" : "cards";
            blockNode.className = `kpd-block kpd-block--${appearance}`;
            blockNode.setAttribute("data-appearance", appearance);
            if (block.schema !== undefined && block.schema !== PAGE_SCHEMA) {
                blockNode.setAttribute("data-state", "unavailable");
                blockNode.appendChild(fallbackNode(UNAVAILABLE));
                return blockNode;
            }
            const header = create(documentObject, "header", "kpd-block__header");
            header.appendChild(create(documentObject, "h2", "kpd-block__title", asText(block.name, "Content")));
            blockNode.appendChild(header);
            const body = create(documentObject, "div", "kpd-block__body");
            blockNode.appendChild(body);
            const datasetId = asIdentifier(block.dataset);
            const dataset = datasetId ? datasets.get(datasetId) : null;
            if (!datasetId || !dataset || (dataset.schema !== undefined && dataset.schema !== PAGE_SCHEMA)
                || dataset.module !== "events") {
                blockNode.setAttribute("data-state", "unavailable");
                body.appendChild(fallbackNode(UNAVAILABLE));
                return blockNode;
            }
            const resolved = resolveBlockEvents(block, dataset);
            if (resolved.state === "unavailable") {
                blockNode.setAttribute("data-state", "unavailable");
                body.appendChild(fallbackNode(UNAVAILABLE));
                return blockNode;
            }
            if (resolved.state === "empty") {
                blockNode.setAttribute("data-state", "empty");
                body.appendChild(fallbackNode(EMPTY));
                return blockNode;
            }
            blockNode.setAttribute("data-state", "ready");
            const list = create(documentObject, "ul", "kpd-events");
            resolved.events.forEach((event) => list.appendChild(buildEvent(event)));
            body.appendChild(list);
            blockBodies.push({element: blockNode, body});
            return blockNode;
        }

        function buildPage(pageData) {
            const section = create(documentObject, "section", "kpd-page");
            section.setAttribute("data-page-id", pageData.id);
            section.setAttribute("data-page-name", pageData.name);
            const grid = create(documentObject, "div", "kpd-grid");
            grid.setAttribute("data-columns", String(pageData.columns));
            grid.setAttribute("data-rows", String(pageData.rows));
            grid.style.setProperty("--kpd-columns", String(pageData.columns));
            grid.style.setProperty("--kpd-rows", String(pageData.rows));
            if (pageData.placements.length === 0) {
                const emptyNode = create(documentObject, "p", "kpd-page__fallback", UNAVAILABLE);
                emptyNode.style.setProperty("grid-column", "1 / -1");
                emptyNode.style.setProperty("grid-row", "1 / -1");
                grid.appendChild(emptyNode);
            } else {
                pageData.placements.forEach((placement) => {
                    grid.appendChild(buildBlock(placement.blockId, placement));
                });
            }
            section.appendChild(grid);
            return section;
        }

        function updateNavigation() {
            if (!pageNameNode || !pageCounterNode || pages.length === 0) {
                return;
            }
            const current = pages[selectedIndex];
            pageNameNode.textContent = current.name;
            pageCounterNode.textContent = `${selectedIndex + 1} / ${pages.length}`;
        }

        function showPage(index) {
            if (destroyed || pages.length === 0) {
                return false;
            }
            selectedIndex = ((Math.trunc(index) % pages.length) + pages.length) % pages.length;
            blockBodies.length = 0;
            stage.replaceChildren(buildPage(pages[selectedIndex]));
            updateNavigation();
            refreshOverflow();
            scheduleAutoTransition();
            return true;
        }

        function bindNavigation() {
            if (pages.length < 2) {
                return;
            }
            const previousButton = create(documentObject, "button", "kpd__nav-button");
            previousButton.setAttribute("type", "button");
            previousButton.setAttribute("aria-label", "Previous page");
            previousButton.textContent = "Previous";
            const position = create(documentObject, "div", "kpd__position");
            pageNameNode = create(documentObject, "span", "kpd__page-name");
            pageCounterNode = create(documentObject, "span", "kpd__counter");
            pageCounterNode.setAttribute("aria-live", "polite");
            position.appendChild(pageNameNode);
            position.appendChild(pageCounterNode);
            const nextButton = create(documentObject, "button", "kpd__nav-button");
            nextButton.setAttribute("type", "button");
            nextButton.setAttribute("aria-label", "Next page");
            nextButton.textContent = "Next";
            navigation.appendChild(previousButton);
            navigation.appendChild(position);
            navigation.appendChild(nextButton);
            setHidden(navigation, mode !== "kiosk");
            listen(previousButton, "click", () => showPage(selectedIndex - 1));
            listen(nextButton, "click", () => showPage(selectedIndex + 1));
        }

        function bindKioskGestures() {
            if (mode !== "kiosk") {
                return;
            }
            listen(stage, "pointerdown", (event) => {
                if (event.button !== undefined && event.button !== 0) {
                    return;
                }
                pointerStart = {x: event.clientX, y: event.clientY, id: event.pointerId};
            }, {passive: true});
            listen(stage, "pointerup", (event) => {
                if (!pointerStart || (pointerStart.id !== undefined && event.pointerId !== undefined
                    && pointerStart.id !== event.pointerId)) {
                    pointerStart = null;
                    return;
                }
                const deltaX = Number(event.clientX) - Number(pointerStart.x);
                const deltaY = Number(event.clientY) - Number(pointerStart.y);
                pointerStart = null;
                if (Math.abs(deltaX) >= 48 && Math.abs(deltaX) > Math.abs(deltaY) * 1.25) {
                    showPage(selectedIndex + (deltaX < 0 ? 1 : -1));
                }
            }, {passive: true});
            listen(stage, "pointercancel", () => {
                pointerStart = null;
            }, {passive: true});
            listen(root, "keydown", (event) => {
                if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
                    return;
                }
                if (typeof event.preventDefault === "function") {
                    event.preventDefault();
                }
                showPage(selectedIndex + (event.key === "ArrowRight" ? 1 : -1));
            });
        }

        function bindRuntimeObservers() {
            if (!windowObject || typeof windowObject.addEventListener !== "function") {
                return;
            }
            listen(windowObject, "resize", refreshOverflow, {passive: true});
            listen(windowObject, "pagehide", clearAutoTimer);
            listen(windowObject, "pageshow", scheduleAutoTransition);
            listen(documentObject, "visibilitychange", () => {
                if (documentHidden()) {
                    clearAutoTimer();
                } else {
                    scheduleAutoTransition();
                }
            });
            if (typeof windowObject.ResizeObserver === "function") {
                resizeObserver = new windowObject.ResizeObserver(refreshOverflow);
                resizeObserver.observe(stage);
            }
        }

        function destroy() {
            if (destroyed) {
                return;
            }
            destroyed = true;
            clearAutoTimer();
            if (resizeObserver && typeof resizeObserver.disconnect === "function") {
                resizeObserver.disconnect();
            }
            resizeObserver = null;
            while (listeners.length > 0) {
                const entry = listeners.pop();
                if (entry.target && typeof entry.target.removeEventListener === "function") {
                    entry.target.removeEventListener(entry.type, entry.handler, entry.capture);
                }
            }
            blockBodies.length = 0;
            if (root.parentNode && typeof root.parentNode.removeChild === "function") {
                root.parentNode.removeChild(root);
            } else if (typeof root.remove === "function") {
                root.remove();
            }
        }

        const controller = {
            destroy,
            next: () => showPage(selectedIndex + 1),
            previous: () => showPage(selectedIndex - 1),
            showPage: (index) => showPage(index),
        };

        if (!page || page.schema !== PAGE_SCHEMA || !Array.isArray(page.pages)) {
            stage.appendChild(create(documentObject, "p", "kpd-page__fallback", UNAVAILABLE));
            return controller;
        }

        pages = page.pages.map(normalizePage).filter(Boolean);
        blocks = indexRecords(page.blocks);
        datasets = indexRecords(page.datasets);
        eventsById = eventLookup(bootstrap.events);
        tagsByName = tagLookup(bootstrap.tags);
        transitionMilliseconds = transitionDelay(page.transition_seconds);

        if (pages.length === 0) {
            stage.appendChild(create(documentObject, "p", "kpd-page__fallback", UNAVAILABLE));
            return controller;
        }

        const requestedPage = asIdentifier(page.start_page);
        let initialIndex = pages.findIndex((entry) => entry.id === requestedPage);
        if (initialIndex < 0 && Number.isInteger(page.start_page)
            && page.start_page >= 0 && page.start_page < pages.length) {
            initialIndex = page.start_page;
        }
        selectedIndex = initialIndex >= 0 ? initialIndex : 0;

        bindNavigation();
        bindKioskGestures();
        bindRuntimeObservers();
        showPage(selectedIndex);
        return controller;
    }

    const api = {mount};
    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (global) {
        global.KioskPageDisplay = api;
    }
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : null));
