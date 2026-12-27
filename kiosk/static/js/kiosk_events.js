const feed = document.querySelector("[data-post-feed]");
const feedScroll = feed.querySelector("[data-feed-scroll]");
const eventCard = feed.querySelector("[data-event-card]");
const previousPreview = feed.querySelector("[data-feed-previous]");
const nextPreview = feed.querySelector("[data-feed-next]");
const emptyState = feed.querySelector("[data-empty-state]");
const chrome = [...feed.querySelectorAll("[data-feed-chrome]")];
const caption = feed.querySelector("[data-feed-copy]");
const captionText = feed.querySelector("[data-feed-text]");
const moreButton = feed.querySelector("[data-open-copy]");
const copyModal = feed.querySelector("[data-copy-modal]");
const fullText = feed.querySelector("[data-full-text]");
const tagsModal = feed.querySelector("[data-tags-modal]");
const tagSearch = feed.querySelector("[data-tag-search]");
const allTags = feed.querySelector("[data-all-tags]");
const resetTags = feed.querySelector("[data-reset-tags]");
const tagsButton = feed.querySelector("[data-open-tags]");
const version = feed.querySelector("[data-content-version]");
const inactivityWarning = feed.querySelector("[data-inactivity-warning]");
const warningCountdown = feed.querySelector("[data-inactivity-warning-countdown]");
const autoplayStatus = feed.querySelector("[data-autoplay-status]");
const volumePanel = feed.querySelector("[data-volume-panel]");
const volumeLevel = feed.querySelector("[data-volume-level]");
const volumeValue = feed.querySelector("[data-volume-value]");
const volumeButton = feed.querySelector("[data-open-volume]");
const volumeIcon = feed.querySelector("[data-volume-icon]");
const settingsPanel = feed.querySelector("[data-settings-panel]");
const settingsButton = feed.querySelector("[data-open-settings]");
const repeatButton = feed.querySelector("[data-repeat-post]");
const informationButton = feed.querySelector("[data-open-information]");
const informationModal = feed.querySelector("[data-information-modal]");
const information = createFeedInformation(informationModal);
const pausedStatus = feed.querySelector("[data-feed-paused]");
const panels = [[volumeButton, volumePanel], [settingsButton, settingsPanel]];
const labels = feed.dataset;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const kioskPreview = labels.previewSnapshot;
const diagnostics = kioskPreview || document.documentElement?.hasAttribute?.("data-portable-display")
    ? { update() {}, clear() {}, failure() {} } : createDisplayDiagnostics("kiosk");
const inactivityWarningDelaySeconds = 120;
const inactivityWarningCountdownSeconds = 30;
const chromeDelayMs = 4500;
const holdDelayMs = 300;
const swipeThreshold = 48;
const pointerSlop = 10;
const wheelQuietMs = 200;
const repeatStorageKey = "kiosk.repeatPost";

let allEvents = [];
let events = [];
let tags = [];
let currentEventIndex = 0;
let selectedTagId = "all";
let kioskStory;
let cover;
let currentKey;
let slide;
let slideCount;
let settlingTimer;
let inactivityTimer;
let inactivityCountdownTimer;
let autoTimer;
let autoDeadline;
let autoRemaining;
let chromeTimer;
let autoplay = false;
let repeatingPostId = null;
let pointer;
let holdTimer;
let wheelTimer;
let wheelX = 0;
let wheelY = 0;
let wheelStepped = false;
let keyboardPaused = false;
let informationPaused = false;
let contentVersion;
let feedRevision;
let pendingSnapshot;
let rejectClickUntil = 0;
let autoMoving = false;
let moveDirection = 0;
let position = 0;
let audioBlocked = false;
let chromeVisible = false;
let sound = { volume: 100, muted: false };

try {
    const saved = !kioskPreview && JSON.parse(localStorage.getItem("kiosk.postSound"));
    if (Number.isFinite(saved?.volume) && saved.volume >= 0 && saved.volume <= 100 && typeof saved.muted === "boolean") {
        sound = saved;
    }
} catch {}

function updateSoundControls() {
    const level = sound.muted ? 0 : sound.volume;
    volumeLevel.value = level;
    volumeValue.textContent = level + "%";
    const label = audioBlocked && level ? labels.enableSound : labels.volume;
    volumeIcon.src = level ? volumeIcon.dataset.on : volumeIcon.dataset.off;
    volumeButton.setAttribute("aria-label", label);
    volumeButton.title = label;
}

function changeSound() {
    try {
        if (!kioskPreview) localStorage.setItem("kiosk.postSound", JSON.stringify(sound));
    } catch {}
    kioskStory?.setSound(sound.volume / 100, sound.muted, sound.volume > 0);
    if (kioskPreview) {
        const audio = kioskStory?.snapshot().audio;
        if (!audio || audio.state === "failed") reportPreviewSound("failed");
        else reportPreviewSound(sound.muted || !sound.volume ? "muted" : "enabled");
    }
    updateSoundControls();
}

function controlsOpen() {
    return panels.some(([, panel]) => !panel.hidden) || Boolean(feed.querySelector("dialog[open]"));
}

function playbackPaused() {
    return Boolean(pointer?.held || keyboardPaused || informationPaused);
}

function updatePlaybackPause() {
    const paused = playbackPaused();
    kioskStory?.setPaused(paused);
    pausedStatus.hidden = !kioskStory || !paused || informationPaused;
    if (!paused && pendingSnapshot) {
        const snapshot = pendingSnapshot;
        pendingSnapshot = null;
        applyEventsData(snapshot);
    }
}

function showChrome(visible = true) {
    window.clearTimeout(chromeTimer);
    chromeVisible = visible;
    for (const element of chrome) element.inert = !visible && !(element === caption && caption.dataset.textOnly === "true");
    if (visible && !controlsOpen()) {
        chromeTimer = window.setTimeout(() => {
            if (!controlsOpen() && !feed.querySelector("[data-feed-chrome] :focus-visible")) showChrome(false);
        }, chromeDelayMs);
    }
}

function cancelTimers() {
    window.clearTimeout(inactivityTimer);
    window.clearInterval(inactivityCountdownTimer);
    window.clearTimeout(autoTimer);
    autoDeadline = undefined;
    inactivityWarning.hidden = true;
}

function resetInactivityTimer() {
    cancelTimers();
    autoRemaining = undefined;
    autoplay = false;
    autoplayStatus.hidden = true;
    if (autoMoving) {
        autoMoving = false;
        centerFeed();
    }
    if (repeatingPostId !== null || document.hidden || controlsOpen() || playbackPaused() || pointer || events.length < 2) return;
    inactivityTimer = window.setTimeout(showInactivityWarning, inactivityWarningDelaySeconds * 1000);
}

function showInactivityWarning() {
    if (controlsOpen() || playbackPaused() || pointer || document.hidden) return;
    const deadline = Date.now() + inactivityWarningCountdownSeconds * 1000;
    inactivityWarning.hidden = false;
    warningCountdown.textContent = inactivityWarningCountdownSeconds;
    inactivityCountdownTimer = window.setInterval(() => {
        const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        warningCountdown.textContent = seconds;
        if (!seconds) {
            cancelTimers();
            autoplay = true;
            autoplayStatus.hidden = false;
            kioskStory?.restartSlides();
            scheduleAutoplay();
        }
    }, 1000);
}

function scheduleAutoplay(delay) {
    window.clearTimeout(autoTimer);
    autoDeadline = undefined;
    if (repeatingPostId !== null || !autoplay || events.length < 2 || playbackPaused() || pointer || controlsOpen() || document.hidden) return;
    const wait = delay ?? postDisplayDuration(events[currentEventIndex], Number(labels.slideDuration));
    autoRemaining = undefined;
    autoDeadline = performance.now() + wait;
    autoTimer = window.setTimeout(() => {
        autoDeadline = undefined;
        moveEvent(1, true);
    }, wait);
}

function suspendFeedTimers() {
    if (autoDeadline !== undefined) autoRemaining = Math.max(0, autoDeadline - performance.now());
    if (autoMoving) {
        autoMoving = false;
        centerFeed();
        autoRemaining = 0;
    }
    cancelTimers();
}

function resumeFeedTimers() {
    if (pointer || playbackPaused()) return;
    if (autoplay) scheduleAutoplay(autoRemaining);
    else resetInactivityTimer();
}

function createTextElement(tagName, className, text) {
    const element = document.createElement(tagName);
    element.className = className;
    element.textContent = text;
    return element;
}

function createMedia(slot) {
    const media = document.createElement("div");
    media.className = "post-feed-media";
    slot.replaceChildren(media);
    return media;
}

function measureText() {
    moreButton.hidden = captionText.scrollHeight <= captionText.clientHeight + 1;
}

function setPostText(event, textOnly) {
    const text = event ? postText(event) : "";
    if (captionText.textContent !== text) {
        captionText.textContent = text;
        fullText.textContent = text;
    }
    caption.dataset.textOnly = String(textOnly);
    caption.inert = !chromeVisible && !textOnly;
    caption.hidden = !text;
    measureText();
}

function stopKioskMedia() {
    kioskStory?.destroy();
    cover?.destroy();
    kioskStory = cover = null;
    audioBlocked = false;
    currentKey = null;
    slide = slideCount = null;
}

function updateContext() {
    const event = events[currentEventIndex];
    if (event) diagnostics.update(event.id, currentEventIndex + 1, events.length, slide, slideCount);
    else diagnostics.clear();
}

function renderEvent(prepared = null) {
    const event = events[currentEventIndex];
    const playlist = event && storyPlaylist(event, "kiosk");
    setPostText(event, isTextOnlyPost(event, playlist));
    if (!event) {
        stopKioskMedia();
        if (emptyState.querySelector("p")) {
            const prefix = allEvents.length && selectedTagId !== "all" ? "filter" : "empty";
            emptyState.querySelector("h1").textContent = emptyState.dataset[prefix + "Title"];
            emptyState.querySelector("p").textContent = emptyState.dataset[prefix + "Description"];
        }
        eventCard.replaceChildren(emptyState);
        updateContext();
        updateSoundControls();
        pausedStatus.hidden = true;
        return;
    }
    const key = playlist?.key || JSON.stringify([event.id, event.image_kiosk, event.image_tv, event.image_thumb]);
    if (currentKey === key) {
        updateContext();
        return;
    }

    stopKioskMedia();
    currentKey = key;
    const media = prepared ? prepared.media : createMedia(eventCard);
    if (prepared) eventCard.replaceChildren(media);
    if (playlist) {
        kioskStory = mountStory(media, playlist, labels, {
            showPosition: false,
            fill: true,
            preparedFrame: prepared?.cover,
            onEnd: () => Boolean(kioskPreview) || repeatingPostId === event.id,
            onSlide(index, count) {
                slide = index;
                slideCount = count;
                updateContext();
            },
            onError: diagnostics.failure,
            externalSound: {
                level: sound.volume / 100,
                muted: sound.muted,
                onState(blocked) {
                    audioBlocked = blocked;
                    updateSoundControls();
                    if (!kioskPreview) return;
                    if (kioskStory?.snapshot().audio?.state === "failed") reportPreviewSound("failed");
                    else reportPreviewSound(blocked ? "blocked" : "enabled");
                },
            },
        });
    } else {
        updateContext();
        cover = prepared?.cover || createPhotoFrame(media, labels.imageArea, { fill: true });
        cover.show({ url: event.image_kiosk || event.image_tv, thumbnail: event.image_thumb }, null, {
            preserve: Boolean(prepared), retry: true, reportError: () => diagnostics.failure("image_failed"),
        });
    }
    updatePlaybackPause();
    updateSoundControls();
}

function neighborIndex(direction) {
    return (currentEventIndex + direction + events.length) % events.length;
}

const neighbors = [
    { slot: previousPreview, direction: -1 },
    { slot: nextPreview, direction: 1 },
];

function renderNeighbors() {
    for (const neighbor of neighbors) {
        const { slot, direction } = neighbor;
        slot.hidden = events.length < 2;
        const event = slot.hidden ? null : events[neighborIndex(direction)];
        const url = event && (event.image_thumb || event.image_kiosk || event.story_slides?.[0]?.image_kiosk);
        if (neighbor.url === url && neighbor.post === event?.id && (!event || neighbor.cover)) continue;
        neighbor.cover?.destroy();
        neighbor.cover = null;
        neighbor.media = null;
        neighbor.post = event?.id;
        neighbor.url = url;
        if (event) {
            neighbor.media = createMedia(slot);
            neighbor.cover = createPhotoFrame(neighbor.media, labels.imageArea, { fill: true });
            neighbor.cover.show({ url });
        } else {
            slot.replaceChildren();
        }
    }
}

function centerFeed() {
    moveDirection = 0;
    position = eventCard.offsetTop;
    feedScroll.scrollTo({ top: position, behavior: "instant" });
    feedScroll.classList.remove("is-dragging");
}

function syncFeed(direction) {
    const neighbor = neighbors.find((item) => item.direction === direction && item.cover && item.post === events[currentEventIndex]?.id);
    const prepared = neighbor ? { media: neighbor.media, cover: neighbor.cover } : null;
    if (neighbor) {
        neighbor.url = undefined;
        neighbor.cover = neighbor.media = null;
    }
    renderEvent(prepared);
    renderNeighbors();
    centerFeed();
}

function settleFeed() {
    window.clearTimeout(settlingTimer);
    if (events.length < 2 || pointer) return;
    const delta = feedScroll.scrollTop - position;
    if (repeatingPostId !== null) {
        if (delta) centerFeed();
        return;
    }
    if (!moveDirection || controlsOpen() || eventCard.offsetTop !== position) {
        if (delta) centerFeed();
        if (autoMoving) {
            autoMoving = false;
            scheduleAutoplay();
        }
        return;
    }
    if (delta * moveDirection < feedScroll.clientHeight / 2) {
        return;
    }
    autoMoving = false;
    const direction = moveDirection;
    currentEventIndex = neighborIndex(direction);
    syncFeed(direction);
    scheduleAutoplay();
}

function moveEvent(direction, automatic = false) {
    if (repeatingPostId !== null || events.length < 2 || controlsOpen()) return;
    if (!automatic) resetInactivityTimer();
    autoMoving = automatic;
    moveDirection = direction;
    const top = direction > 0 ? nextPreview.offsetTop : previousPreview.offsetTop;
    feedScroll.scrollTo({ top, behavior: reducedMotion.matches ? "instant" : "smooth" });
    if (Math.abs(feedScroll.scrollTop - top) < 1) settleFeed();
}

function renderTags() {
    allTags.replaceChildren();
    const search = tagSearch.value.trim().toLocaleLowerCase();
    const matches = tags.filter((tag) => tag.name.toLocaleLowerCase().includes(search));
    if (!matches.length) {
        allTags.appendChild(createTextElement("p", "modal-empty", tags.length ? labels.noResults : labels.noTags));
    }
    for (const tag of matches) {
        const button = createTextElement("button", "modal-tag", tag.name);
        button.type = "button";
        button.setAttribute("aria-pressed", String(String(tag.id) === selectedTagId));
        button.addEventListener("click", () => selectTag(String(tag.id)));
        allTags.appendChild(button);
    }
    resetTags.disabled = selectedTagId === "all";
    tagsButton.classList.toggle("is-filtered", selectedTagId !== "all");
    tagsButton.title = tags.find((tag) => String(tag.id) === selectedTagId)?.name || tagsButton.getAttribute("aria-label");
}

function applySelectedFilter(resetIndex) {
    const current = events[currentEventIndex];
    const previousOrder = current && !resetIndex
        ? events.slice(currentEventIndex + 1).concat(events.slice(0, currentEventIndex)) : [];
    events = selectedTagId === "all" ? allEvents : allEvents.filter((event) =>
        (event.tags || []).some((tag) => String(tag.id) === selectedTagId));
    const indices = new Map(events.map((event, index) => [event.id, index]));
    const keepRepeat = repeatingPostId !== null && indices.has(repeatingPostId);
    if (!keepRepeat && repeatingPostId !== null) {
        setRepeatingPost(null);
        resetInactivityTimer();
    }
    const previousIndex = keepRepeat ? indices.get(repeatingPostId)
        : current && !resetIndex ? (indices.get(current.id) ?? -1) : -1;
    const next = previousIndex < 0 && previousOrder.find((event) => indices.has(event.id));
    currentEventIndex = Math.max(0, next ? indices.get(next.id) : previousIndex);
    const layoutChanged = events.length < 2 || !current;
    renderEvent();
    renderNeighbors();
    updateRepeatButton();
    if (resetIndex || (!pointer && layoutChanged) || eventCard.offsetTop !== position) centerFeed();
    if (events.length < 2) resetInactivityTimer();
    else if (autoplay && previousIndex < 0) scheduleAutoplay();
}

function storedRepeatPost() {
    try {
        const id = JSON.parse(localStorage.getItem(repeatStorageKey));
        if (Number.isSafeInteger(id) && id > 0) return id;
        if (id !== null) localStorage.removeItem(repeatStorageKey);
    } catch {}
    return null;
}

function setRepeatingPost(id) {
    repeatingPostId = id;
    try {
        if (id === null) localStorage.removeItem(repeatStorageKey);
        else localStorage.setItem(repeatStorageKey, String(id));
    } catch {}
}

function updateRepeatButton() {
    if (!repeatButton) return;
    repeatButton.disabled = !events[currentEventIndex];
    repeatButton.setAttribute("aria-pressed", String(repeatingPostId !== null));
}

repeatButton?.addEventListener("click", () => {
    const event = events[currentEventIndex];
    if (!event) return;
    setRepeatingPost(repeatingPostId === null ? event.id : null);
    resetInactivityTimer();
    centerFeed();
    updateRepeatButton();
    if (repeatingPostId !== null && kioskStory?.snapshot().remaining <= 0) kioskStory.restartSlides();
});

function selectTag(tagId) {
    selectedTagId = tagId;
    if (tagsModal.open) tagsModal.close();
    applySelectedFilter(true);
    renderTags();
    resetInactivityTimer();
}

function applyEventsData(data) {
    if (contentVersion === undefined && Number.isInteger(data.local_volume)
            && data.local_volume >= 0 && data.local_volume <= 100) {
        sound = { volume: data.local_volume, muted: false };
        updateSoundControls();
    }
    const allowed = data.local_revision && new Set(data.events.map(event => event.id));
    const withdrawn = allowed && allEvents.some(event => !allowed.has(event.id));
    if (withdrawn) {
        pendingSnapshot = null;
        if (informationModal?.open) informationModal.close();
    }
    if (!withdrawn && playbackPaused()) {
        pendingSnapshot = data;
        return;
    }
    const couldAdvance = events.length > 1;
    if (contentVersion === undefined && repeatButton) repeatingPostId = storedRepeatPost();
    allEvents = data.events;
    feedRevision = data.local_revision;
    tags = data.tags;
    contentVersion = data.content_version;
    version.textContent = labels.versionLabel + " " + contentVersion;
    if (!tags.some((tag) => String(tag.id) === selectedTagId)) selectedTagId = "all";
    renderTags();
    applySelectedFilter(false);
    if (!couldAdvance && events.length > 1) resetInactivityTimer();
}

function setPanel(openPanel = null) {
    for (const [button, panel] of panels) {
        panel.hidden = panel !== openPanel;
        button.setAttribute("aria-expanded", String(!panel.hidden));
    }
    resetInactivityTimer();
    showChrome();
}

tagsButton.addEventListener("click", () => {
    setPanel();
    tagSearch.value = "";
    renderTags();
    tagsModal.showModal();
    resetInactivityTimer();
});
tagSearch.addEventListener("input", renderTags);
resetTags.addEventListener("click", () => selectTag("all"));
moreButton.addEventListener("click", () => {
    setPanel();
    copyModal.showModal();
    resetInactivityTimer();
});
for (const dialog of feed.querySelectorAll("dialog")) {
    dialog.addEventListener("close", () => {
        if (dialog === informationModal && !dialog.open) {
            informationPaused = false;
            updatePlaybackPause();
            settingsButton.focus();
        }
        resetInactivityTimer();
        showChrome();
    });
}
informationButton.addEventListener("click", () => {
    setPanel();
    const audio = kioskStory?.snapshot().audio;
    informationPaused = true;
    updatePlaybackPause();
    const story = kioskStory?.snapshot();
    if (story) story.audio = audio;
    information.open({
        build: labels.buildVersion, version: contentVersion, post: events[currentEventIndex]?.id,
        position: currentEventIndex + 1, total: events.length,
        tag: tags.find((tag) => String(tag.id) === selectedTagId)?.name,
        story, image: cover?.snapshot(),
    });
});

settingsButton.addEventListener("click", () => setPanel(settingsPanel.hidden ? settingsPanel : null));
volumeButton.addEventListener("click", () => {
    if (volumePanel.hidden && audioBlocked && !sound.muted && sound.volume > 0) changeSound();
    setPanel(volumePanel.hidden ? volumePanel : null);
});
volumeLevel.addEventListener("input", () => {
    sound.volume = Number(volumeLevel.value);
    sound.muted = false;
    changeSound();
});

feedScroll.addEventListener("click", (event) => {
    if (Date.now() < rejectClickUntil || event.target.closest("button, a, input")) return;
    if (chromeVisible) {
        setPanel();
        showChrome(false);
    } else {
        showChrome();
    }
});
feedScroll.addEventListener("scrollend", settleFeed);
feedScroll.addEventListener("scroll", () => {
    window.clearTimeout(settlingTimer);
    settlingTimer = window.setTimeout(settleFeed, 160);
}, { passive: true });

function dominantAxis(x, y) {
    return Math.abs(y) >= Math.abs(x) ? "y" : "x";
}

feedScroll.addEventListener("wheel", (event) => {
    if (event.ctrlKey || controlsOpen() || event.target.closest("button, a, input, textarea")) return;
    event.preventDefault();
    window.clearTimeout(wheelTimer);
    wheelTimer = window.setTimeout(() => {
        wheelX = wheelY = 0;
        wheelStepped = false;
    }, wheelQuietMs);
    if (wheelStepped || pointer || moveDirection) return;
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? feedScroll.clientHeight : 1;
    wheelX += event.deltaX * unit;
    wheelY += event.deltaY * unit;
    if (Math.max(Math.abs(wheelX), Math.abs(wheelY)) < 32) return;
    wheelStepped = true;
    if (dominantAxis(wheelX, wheelY) === "y") moveEvent(Math.sign(wheelY));
    else kioskStory?.step(Math.sign(wheelX));
}, { passive: false });

function canStartPointer(event) {
    return event.isPrimary && event.button === 0 && !controlsOpen()
        && !event.target.closest("button, a, input, textarea");
}

feedScroll.addEventListener("pointerdown", (event) => {
    if (pointer || !canStartPointer(event)) return;
    rejectClickUntil = 0;
    pointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
    suspendFeedTimers();
    if (moveDirection) centerFeed();
    feedScroll.setPointerCapture(event.pointerId);
    holdTimer = window.setTimeout(() => {
        pointer.held = true;
        updatePlaybackPause();
    }, holdDelayMs);
});

function trackPointer(event) {
    if (pointer?.id !== event.pointerId || pointer.held) return;
    const x = pointer.x - event.clientX;
    const y = pointer.y - event.clientY;
    if (!pointer.axis && Math.max(Math.abs(x), Math.abs(y)) < pointerSlop) return;
    window.clearTimeout(holdTimer);
    pointer.axis ??= dominantAxis(x, y);
    pointer.distance = pointer.axis === "y" ? y : x;
    if (pointer.axis === "y" && repeatingPostId === null && events.length > 1) {
        feedScroll.classList.add("is-dragging");
        feedScroll.scrollTo({ top: position + y, behavior: "instant" });
    }
}

function finishPointer(canceled = false) {
    if (!pointer) return;
    const { id, held, axis, distance } = pointer;
    pointer = null;
    window.clearTimeout(holdTimer);
    window.clearTimeout(settlingTimer);
    if (feedScroll.hasPointerCapture(id)) feedScroll.releasePointerCapture(id);
    if (canceled || held || axis) rejectClickUntil = Date.now() + 400;
    if (!canceled && Math.abs(distance) >= swipeThreshold && axis === "y" && repeatingPostId === null && events.length > 1 && !controlsOpen()) {
        moveEvent(Math.sign(distance));
    } else {
        centerFeed();
        if (!canceled && Math.abs(distance) >= swipeThreshold && axis === "x" && !controlsOpen()) {
            kioskStory?.step(Math.sign(distance));
        }
    }
    if (held) {
        updatePlaybackPause();
        resumeFeedTimers();
    } else {
        resetInactivityTimer();
    }
}

feedScroll.addEventListener("pointermove", trackPointer);
feedScroll.addEventListener("contextmenu", (event) => {
    if (event.pointerType === "touch") event.preventDefault();
});
feedScroll.addEventListener("pointerup", (event) => {
    if (pointer?.id !== event.pointerId) return;
    trackPointer(event);
    finishPointer();
});
for (const name of ["pointercancel", "lostpointercapture"]) {
    feedScroll.addEventListener(name, (event) => {
        if (pointer?.id === event.pointerId) finishPointer(true);
    });
}
window.addEventListener("blur", () => finishPointer(true));

new ResizeObserver(() => {
    if (!pointer) centerFeed();
    measureText();
    if (autoMoving) {
        autoMoving = false;
        scheduleAutoplay();
    }
}).observe(feedScroll);
function pauseShortcut(event) {
    return event?.key === " " && (event.target === feedScroll || event.target === document.body) && !controlsOpen();
}

for (const name of ["pointerdown", "keydown", "wheel", "click"]) {
    window.addEventListener(name, (event) => {
        if (name === "pointerdown" && event && feedScroll.contains(event.target) && canStartPointer(event)) return;
        if (name === "keydown" && pauseShortcut(event)) return;
        if (name === "click" && event && feedScroll.contains(event.target) && Date.now() < rejectClickUntil) return;
        resetInactivityTimer();
    }, { capture: true, passive: true });
}
window.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && pointer) {
        event.preventDefault();
        finishPointer(true);
        return;
    }
    if (event.key === "Escape" && panels.some(([, panel]) => !panel.hidden) && !feed.querySelector("dialog[open]")) {
        const [button] = panels.find(([, panel]) => !panel.hidden);
        setPanel();
        button.focus();
        return;
    }
    if (event.key === "Tab") {
        showChrome();
        return;
    }
    if (controlsOpen() || pointer || event.target.closest("input, textarea, button, a")) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        moveEvent(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        kioskStory?.step(event.key === "ArrowRight" ? 1 : -1);
    } else if (pauseShortcut(event)) {
        event.preventDefault();
        if (event.repeat) return;
        keyboardPaused = !keyboardPaused;
        if (keyboardPaused) suspendFeedTimers();
        updatePlaybackPause();
        if (!keyboardPaused) resumeFeedTimers();
    }
});

document.addEventListener("visibilitychange", () => {
    if (document.hidden) finishPointer(true);
    resetInactivityTimer();
});
window.addEventListener("pagehide", () => {
    finishPointer(true);
    cancelTimers();
    stopKioskMedia();
    diagnostics.clear();
});
window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
        syncFeed();
        resetInactivityTimer();
    }
});

updateSoundControls();
if (kioskPreview) {
    applyEventsData(JSON.parse(kioskPreview));
    showChrome();
    window.addEventListener("kiosk-preview-sound", event => {
        sound = { volume: sound.volume || 100, muted: event.detail?.muted === true };
        changeSound();
    });
} else watchDisplay(labels, {
    pages: typeof displayPages === "function" ? displayPages({
        idle: () => !pointer && !moveDirection && !playbackPaused() && !controlsOpen() && inactivityWarning.hidden,
    }) : null,
    snapshot: true,
    apply: applyEventsData,
    playback: () => renderedPost(feedRevision, events[currentEventIndex]?.id, cover, kioskStory),
    onError() { version.textContent = labels.versionUnavailable; },
    onFailure: diagnostics.pollFailed,
    onSuccess: diagnostics.pollSucceeded,
});
