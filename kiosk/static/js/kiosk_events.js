const feed = document.querySelector("[data-post-feed]");
const feedScroll = feed.querySelector("[data-feed-scroll]");
const eventCard = feed.querySelector("[data-event-card]");
const previousPreview = feed.querySelector("[data-feed-previous]");
const nextPreview = feed.querySelector("[data-feed-next]");
const emptyState = feed.querySelector("[data-empty-state]");
const cardCounter = feed.querySelector("[data-card-counter]");
const previousButton = feed.querySelector("[data-previous-event]");
const nextButton = feed.querySelector("[data-next-event]");
const tagsModal = feed.querySelector("[data-tags-modal]");
const allTags = feed.querySelector("[data-all-tags]");
const resetTags = feed.querySelector("[data-reset-tags]");
const selectedTag = feed.querySelector("[data-selected-tag]");
const version = feed.querySelector("[data-content-version]");
const inactivityWarning = feed.querySelector("[data-inactivity-warning]");
const warningCountdown = feed.querySelector("[data-inactivity-warning-countdown]");
const autoplayStatus = feed.querySelector("[data-autoplay-status]");
const volumeDialog = feed.querySelector("[data-volume-dialog]");
const volumeLevel = feed.querySelector("[data-volume-level]");
const volumeValue = feed.querySelector("[data-volume-value]");
const soundButton = feed.querySelector("[data-sound-toggle]");
const labels = feed.dataset;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const inactivityWarningDelaySeconds = 120;
const inactivityWarningCountdownSeconds = 30;

let allEvents = [];
let events = [];
let tags = [];
let currentEventIndex = 0;
let selectedTagId = "all";
let kioskStory;
let currentPostText;
let currentKey;
let settlingTimer;
let inactivityTimer;
let inactivityCountdownTimer;
let autoTimer;
let autoplay = false;
let touchStart;
let autoMoving = false;
let position = 0;
let audioBlocked = false;
let sound = { volume: 100, muted: false };

try {
    const saved = JSON.parse(localStorage.getItem("kiosk.postSound"));
    if (Number.isFinite(saved?.volume) && saved.volume >= 0 && saved.volume <= 100 && typeof saved.muted === "boolean") {
        sound = saved;
    }
} catch {}

function updateSoundControls() {
    volumeLevel.value = sound.volume;
    volumeValue.textContent = `${sound.volume}%`;
    const quiet = sound.muted || audioBlocked || !sound.volume;
    const label = quiet ? labels.enableSound : labels.mute;
    soundButton.textContent = quiet ? "♩" : "♪";
    soundButton.setAttribute("aria-label", label);
    soundButton.title = label;
    soundButton.setAttribute("aria-pressed", String(sound.muted || !sound.volume));
}

function changeSound(play) {
    try {
        localStorage.setItem("kiosk.postSound", JSON.stringify(sound));
    } catch {}
    kioskStory?.setSound(sound.volume / 100, sound.muted, play);
    updateSoundControls();
}

function controlsOpen() {
    return Boolean(feed.querySelector("dialog[open]"));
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

function showCover(media, source) {
    const placeholder = createTextElement("span", "post-image-placeholder", labels.imageArea);
    media.replaceChildren(placeholder);
    if (!source) return;
    const image = new Image();
    image.alt = "";
    image.draggable = false;
    image.decoding = "async";
    image.onerror = () => { image.hidden = true; placeholder.hidden = false; };
    image.onload = () => { placeholder.hidden = true; };
    image.src = source;
    media.appendChild(image);
}

function createPost(slot, event) {
    const post = document.createElement("div");
    post.className = "post-feed-card";
    const media = document.createElement("div");
    media.className = "post-feed-media";
    const copy = document.createElement("div");
    copy.className = "post-feed-copy";
    const text = createTextElement("p", "post-feed-text", postText(event) || labels.descriptionPlaceholder);
    if (slot === eventCard) text.tabIndex = 0;
    copy.append(createTextElement("p", "post-feed-caption", labels.postText), text);
    post.append(media, copy);
    slot.replaceChildren(post);
    return { media, text };
}

function stopKioskStory() {
    kioskStory?.destroy();
    kioskStory = null;
    audioBlocked = false;
    currentKey = null;
}

function renderEvent() {
    const event = events[currentEventIndex];
    previousButton.disabled = nextButton.disabled = events.length < 2;
    cardCounter.textContent = event ? `${currentEventIndex + 1} / ${events.length}` : "0 / 0";
    if (!event) {
        stopKioskStory();
        eventCard.replaceChildren(emptyState);
        return;
    }
    const playlist = storyPlaylist(event, "kiosk");
    const key = playlist?.key || JSON.stringify([event.id, event.image_kiosk]);
    if (currentKey === key) {
        const nextText = postText(event) || labels.descriptionPlaceholder;
        if (currentPostText.textContent !== nextText) currentPostText.textContent = nextText;
        return;
    }

    stopKioskStory();
    currentKey = key;
    const post = createPost(eventCard, event);
    currentPostText = post.text;
    if (playlist) {
        kioskStory = mountStory(post.media, playlist, labels, {
            manual: true,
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
        showCover(post.media, event.image_kiosk);
    }
    updateSoundControls();
}

function neighborIndex(direction) {
    return (currentEventIndex + direction + events.length) % events.length;
}

function renderNeighbors() {
    for (const [slot, direction] of [[previousPreview, -1], [nextPreview, 1]]) {
        slot.hidden = events.length < 2;
        if (slot.hidden) {
            slot.replaceChildren();
        } else {
            const event = events[neighborIndex(direction)];
            const key = JSON.stringify([event.id, event.image_kiosk, postText(event)]);
            if (slot.dataset.previewKey !== key || !slot.firstChild) {
                slot.dataset.previewKey = key;
                showCover(createPost(slot, event).media, event.image_kiosk || event.story_slides?.[0]?.image_kiosk);
            }
        }
    }
}

function centerFeed() {
    position = eventCard.offsetTop;
    feedScroll.scrollTo({ top: position, behavior: "instant" });
}

function syncFeed() {
    renderEvent();
    renderNeighbors();
    centerFeed();
}

function settleFeed() {
    window.clearTimeout(settlingTimer);
    if (events.length < 2 || touchStart) return;
    const delta = feedScroll.scrollTop - position;
    if (Math.abs(delta) < feedScroll.clientHeight / 2) {
        if (autoMoving) {
            autoMoving = false;
            scheduleAutoplay();
        }
        return;
    }
    autoMoving = false;
    currentEventIndex = neighborIndex(Math.sign(delta));
    syncFeed();
    scheduleAutoplay();
}

function moveEvent(direction, automatic = false) {
    if (events.length < 2 || controlsOpen()) return;
    if (!automatic) resetInactivityTimer();
    autoMoving = automatic;
    feedScroll.scrollTo({
        top: direction > 0 ? nextPreview.offsetTop : previousPreview.offsetTop,
        behavior: reducedMotion.matches ? "instant" : "smooth",
    });
}

function renderTags() {
    allTags.replaceChildren();
    if (!tags.length) {
        allTags.appendChild(createTextElement("p", "modal-empty", labels.noTags));
    }
    for (const tag of tags) {
        const button = createTextElement("button", "modal-tag", tag.name);
        button.type = "button";
        button.setAttribute("aria-pressed", String(String(tag.id) === selectedTagId));
        button.addEventListener("click", () => selectTag(String(tag.id)));
        allTags.appendChild(button);
    }
}

function applySelectedFilter(resetIndex) {
    const current = events[currentEventIndex];
    events = selectedTagId === "all" ? allEvents : allEvents.filter((event) =>
        (event.tags || []).some((tag) => String(tag.id) === selectedTagId));
    const previousIndex = current && !resetIndex ? events.findIndex((event) => event.id === current.id) : -1;
    currentEventIndex = Math.max(0, previousIndex);
    selectedTag.textContent = tags.find((tag) => String(tag.id) === selectedTagId)?.name || labels.allPosts;
    resetTags.disabled = selectedTagId === "all";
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
    version.textContent = `${labels.versionLabel} ${data.content_version}`;
    if (!tags.some((tag) => String(tag.id) === selectedTagId)) selectedTagId = "all";
    renderTags();
    applySelectedFilter(false);
    if (!couldAdvance && events.length > 1) resetInactivityTimer();
}

previousButton.addEventListener("click", () => moveEvent(-1));
nextButton.addEventListener("click", () => moveEvent(1));
resetTags.addEventListener("click", () => selectTag("all"));
feed.querySelector("[data-open-tags]").addEventListener("click", () => {
    tagsModal.showModal();
    resetInactivityTimer();
});
feed.querySelector("[data-open-volume]").addEventListener("click", () => {
    volumeDialog.showModal();
    resetInactivityTimer();
});
for (const dialog of feed.querySelectorAll("dialog")) dialog.addEventListener("close", resetInactivityTimer);

soundButton.addEventListener("click", () => {
    sound.muted = !(sound.muted || audioBlocked || !sound.volume);
    if (!sound.muted && !sound.volume) sound.volume = 35;
    changeSound(!sound.muted);
});
volumeLevel.addEventListener("input", () => {
    sound.volume = Number(volumeLevel.value);
    changeSound(!sound.muted && sound.volume > 0);
});

feedScroll.addEventListener("scrollend", settleFeed);
feedScroll.addEventListener("scroll", () => {
    window.clearTimeout(settlingTimer);
    settlingTimer = window.setTimeout(settleFeed, 160);
}, { passive: true });
feedScroll.addEventListener("touchstart", (event) => {
    if (event.touches.length !== 1 || event.target.closest(".post-feed-text")) {
        touchStart = null;
        return;
    }
    const point = event.touches[0];
    touchStart = { x: point.clientX, y: point.clientY };
}, { passive: true });

function finishSwipe(event) {
    const start = touchStart;
    touchStart = null;
    window.clearTimeout(settlingTimer);
    const point = event.changedTouches[0];
    if (start && point && events.length > 1) {
        const vertical = start.y - point.clientY;
        const horizontal = start.x - point.clientX;
        if (Math.abs(vertical) >= 56 && Math.abs(vertical) > Math.abs(horizontal) * 1.15) {
            window.requestAnimationFrame(() => moveEvent(Math.sign(vertical)));
            return;
        }
    }
    settlingTimer = window.setTimeout(settleFeed, 160);
}

feedScroll.addEventListener("touchend", finishSwipe, { passive: true });
feedScroll.addEventListener("touchcancel", finishSwipe, { passive: true });
new ResizeObserver(centerFeed).observe(feedScroll);
for (const name of ["pointerdown", "keydown", "wheel", "click"]) {
    window.addEventListener(name, resetInactivityTimer, { capture: true, passive: true });
}
window.addEventListener("keydown", (event) => {
    if (controlsOpen() || event.target.closest("input, textarea, .post-feed-text")) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        moveEvent(event.key === "ArrowDown" ? 1 : -1);
    }
});

document.addEventListener("visibilitychange", resetInactivityTimer);
window.addEventListener("pagehide", () => {
    cancelTimers();
    stopKioskStory();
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
});
