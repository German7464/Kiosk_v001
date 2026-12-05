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
const panels = [[volumeButton, volumePanel], [settingsButton, settingsPanel]];
const labels = feed.dataset;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const diagnostics = createDisplayDiagnostics("kiosk");
const inactivityWarningDelaySeconds = 120;
const inactivityWarningCountdownSeconds = 30;
const chromeDelayMs = 4500;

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
let chromeTimer;
let autoplay = false;
let touchStart;
let rejectClickUntil = 0;
let autoMoving = false;
let moveDirection = 0;
let position = 0;
let audioBlocked = false;
let chromeVisible = false;
let sound = { volume: 100, muted: false };

try {
    const saved = JSON.parse(localStorage.getItem("kiosk.postSound"));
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
        localStorage.setItem("kiosk.postSound", JSON.stringify(sound));
    } catch {}
    kioskStory?.setSound(sound.volume / 100, sound.muted, sound.volume > 0);
    updateSoundControls();
}

function controlsOpen() {
    return panels.some(([, panel]) => !panel.hidden) || Boolean(feed.querySelector("dialog[open]"));
}

function showChrome(visible = true) {
    window.clearTimeout(chromeTimer);
    chromeVisible = visible;
    for (const element of chrome) element.inert = !visible;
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
    inactivityWarning.hidden = true;
}

function resetInactivityTimer() {
    cancelTimers();
    autoplay = false;
    autoplayStatus.hidden = true;
    if (autoMoving) {
        autoMoving = false;
        centerFeed();
    }
    if (document.hidden || controlsOpen() || events.length < 2) return;
    inactivityTimer = window.setTimeout(showInactivityWarning, inactivityWarningDelaySeconds * 1000);
}

function showInactivityWarning() {
    if (controlsOpen() || document.hidden) return;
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

function scheduleAutoplay() {
    window.clearTimeout(autoTimer);
    if (!autoplay || events.length < 2 || controlsOpen() || document.hidden) return;
    const event = events[currentEventIndex];
    autoTimer = window.setTimeout(() => moveEvent(1, true), postDisplayDuration(event, Number(labels.slideDuration)));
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

function setPostText(event) {
    const text = event ? postText(event) : "";
    if (captionText.textContent !== text) {
        captionText.textContent = text;
        fullText.textContent = text;
    }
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
    setPostText(event);
    if (!event) {
        stopKioskMedia();
        eventCard.replaceChildren(emptyState);
        updateContext();
        updateSoundControls();
        return;
    }
    const playlist = storyPlaylist(event, "kiosk");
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
                },
            },
        });
    } else {
        updateContext();
        cover = prepared?.cover || createPhotoFrame(media, labels.imageArea, { fill: true });
        cover.show({ url: event.image_kiosk || event.image_tv, thumbnail: event.image_thumb }, null, {
            preserve: Boolean(prepared), reportError: () => diagnostics.failure("image_failed"),
        });
    }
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
    if (events.length < 2 || touchStart) return;
    const delta = feedScroll.scrollTop - position;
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
    if (events.length < 2 || controlsOpen()) return;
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
    events = selectedTagId === "all" ? allEvents : allEvents.filter((event) =>
        (event.tags || []).some((tag) => String(tag.id) === selectedTagId));
    const previousIndex = current && !resetIndex ? events.findIndex((event) => event.id === current.id) : -1;
    currentEventIndex = Math.max(0, previousIndex);
    const layoutChanged = events.length < 2 || !current;
    renderEvent();
    renderNeighbors();
    if (resetIndex || (!touchStart && layoutChanged) || eventCard.offsetTop !== position) centerFeed();
    if (events.length < 2) resetInactivityTimer();
    else if (autoplay && previousIndex < 0) scheduleAutoplay();
}

function selectTag(tagId) {
    selectedTagId = tagId;
    if (tagsModal.open) tagsModal.close();
    applySelectedFilter(true);
    renderTags();
    resetInactivityTimer();
}

function applyEventsData(data) {
    const couldAdvance = events.length > 1;
    allEvents = data.events;
    tags = data.tags;
    version.textContent = labels.versionLabel + " " + data.content_version;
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
        resetInactivityTimer();
        showChrome();
    });
}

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
feedScroll.addEventListener("wheel", (event) => {
    if (event.ctrlKey || Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;
    event.preventDefault();
    if (!moveDirection) moveEvent(Math.sign(event.deltaY));
}, { passive: false });

feedScroll.addEventListener("touchstart", (event) => {
    if (event.touches.length !== 1) {
        touchStart = null;
        return;
    }
    if (moveDirection) centerFeed();
    const point = event.touches[0];
    touchStart = { x: point.clientX, y: point.clientY, horizontal: false };
}, { passive: true });

feedScroll.addEventListener("touchmove", (event) => {
    if (!touchStart || event.touches.length !== 1) return;
    const point = event.touches[0];
    const x = Math.abs(touchStart.x - point.clientX);
    const y = Math.abs(touchStart.y - point.clientY);
    if (x >= 10 && x > y) touchStart.horizontal = true;
    if (touchStart.horizontal && event.cancelable) event.preventDefault();
}, { passive: false });

feedScroll.addEventListener("touchend", (event) => {
    const start = touchStart;
    touchStart = null;
    window.clearTimeout(settlingTimer);
    if (!start) return;
    const point = event.changedTouches[0];
    const vertical = start.y - point.clientY;
    const horizontal = start.x - point.clientX;
    const isVertical = Math.abs(vertical) >= Math.abs(horizontal);
    const distance = Math.max(Math.abs(vertical), Math.abs(horizontal));
    if (distance > 8) {
        rejectClickUntil = Date.now() + 400;
        if (event.cancelable) event.preventDefault();
    }
    if (distance < 48 || !isVertical || controlsOpen()) {
        centerFeed();
        if (distance >= 48 && !isVertical && !controlsOpen()) kioskStory?.step(Math.sign(horizontal));
    } else {
        moveEvent(Math.sign(vertical));
    }
}, { passive: false });
feedScroll.addEventListener("touchcancel", () => {
    touchStart = null;
    rejectClickUntil = Date.now() + 400;
    centerFeed();
}, { passive: true });

new ResizeObserver(() => {
    centerFeed();
    measureText();
    if (autoMoving) {
        autoMoving = false;
        scheduleAutoplay();
    }
}).observe(feedScroll);
for (const name of ["pointerdown", "keydown", "wheel", "click"]) {
    window.addEventListener(name, resetInactivityTimer, { capture: true, passive: true });
}
window.addEventListener("keydown", (event) => {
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
    if (controlsOpen() || event.target.closest("input, textarea")) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        moveEvent(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        kioskStory?.step(event.key === "ArrowRight" ? 1 : -1);
    } else if (event.key === " " && event.target === feedScroll) {
        event.preventDefault();
        showChrome(!chromeVisible);
    }
});

document.addEventListener("visibilitychange", resetInactivityTimer);
window.addEventListener("pagehide", () => {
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
watchDisplay(labels, {
    snapshot: true,
    apply: applyEventsData,
    onError() { version.textContent = labels.versionUnavailable; },
    onFailure() { diagnostics.failure("update_failed"); },
});
