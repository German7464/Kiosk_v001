const tvScreen = document.querySelector(".tv-screen");
const tvCard = document.querySelector("[data-tv-card]");
const tvImage = document.querySelector("[data-tv-image]");
const tvDescription = document.querySelector("[data-tv-description]");
const tvCopy = document.querySelector("[data-tv-copy]");
const tvVersion = document.querySelector("[data-tv-version]");
const tvEmptyState = document.querySelector("[data-tv-empty-state]");
const tvFullscreenButton = document.querySelector("[data-tv-fullscreen]");
const baseSlideDuration = Number(tvScreen.dataset.slideDuration);
const labels = tvScreen.dataset;
const tvDiagnostics = createDisplayDiagnostics("tv");

let tvEvents = [];
let tvEventIndex = 0;
let transitionTimer = null;
let slideTimer = null;
let tvStory = null;
let tvCover = null;
let tvSlide;
let tvSlideCount;

function fullscreenElement() {
    return document.fullscreenElement || document.webkitFullscreenElement || document.msFullscreenElement;
}

function fullscreenTarget() {
    return document.documentElement;
}

function fullscreenRequestHandler() {
    const target = fullscreenTarget();
    return target.requestFullscreen || target.webkitRequestFullscreen || target.msRequestFullscreen;
}

function fullscreenExitHandler() {
    return document.exitFullscreen || document.webkitExitFullscreen || document.msExitFullscreen;
}

function fullscreenSupported() {
    return Boolean(fullscreenRequestHandler());
}

function fullscreenCanExit() {
    return Boolean(fullscreenExitHandler());
}

function updateFullscreenButtonState() {
    if (!tvFullscreenButton) {
        return;
    }

    const isFullscreen = Boolean(fullscreenElement());
    const label = isFullscreen
        ? tvFullscreenButton.dataset.fullscreenExit
        : tvFullscreenButton.dataset.fullscreenEnter;

    tvFullscreenButton.setAttribute("aria-label", label);
    tvFullscreenButton.setAttribute("title", label);
    tvFullscreenButton.setAttribute("aria-pressed", String(isFullscreen));
}

function handleFullscreenResult(result) {
    if (result && typeof result.catch === "function") {
        result.catch(() => {});
    }
}

function toggleTvFullscreen() {
    if (!fullscreenSupported()) {
        return;
    }

    if (fullscreenElement()) {
        if (!fullscreenCanExit()) {
            return;
        }

        handleFullscreenResult(fullscreenExitHandler().call(document));
        return;
    }

    const target = fullscreenTarget();
    handleFullscreenResult(fullscreenRequestHandler().call(target));
}

function setupTvFullscreenButton() {
    if (!tvFullscreenButton) {
        return;
    }

    if (!fullscreenSupported()) {
        tvFullscreenButton.hidden = true;
        return;
    }

    tvFullscreenButton.addEventListener("click", toggleTvFullscreen);
    document.addEventListener("fullscreenchange", updateFullscreenButtonState);
    document.addEventListener("webkitfullscreenchange", updateFullscreenButtonState);
    document.addEventListener("msfullscreenchange", updateFullscreenButtonState);
    updateFullscreenButtonState();
}

function setTvEmptyMode(isEmpty) {
    tvScreen.classList.toggle("tv-screen--empty", isEmpty);
}

function scheduleNextTvEvent(event) {
    window.clearTimeout(slideTimer);

    if (tvEvents.length < 2) {
        return;
    }

    slideTimer = window.setTimeout(showNextTvEvent, postReadingDuration(event, baseSlideDuration));
}

function stopTvMedia() {
    tvStory?.destroy();
    tvCover?.destroy();
    tvStory = tvCover = null;
    tvSlide = tvSlideCount = null;
}

function setTvText(event) {
    const text = postText(event);
    tvDescription.textContent = text;
    tvCopy.hidden = !text;
}

function updateTvContext(event) {
    const position = tvEvents.findIndex((entry) => entry.id === event.id) + 1;
    if (position) tvDiagnostics.update(event.id, position, tvEvents.length, tvSlide, tvSlideCount);
}

function applyTvEvent(event) {
    const playlist = event.story_slides && storyPlaylist(event, "tv");
    if (tvStory && playlist && tvStory.key === playlist.key) {
        setTvText(event);
        updateTvContext(event);
        return;
    }
    stopTvMedia();
    window.clearTimeout(slideTimer);
    window.clearTimeout(transitionTimer);
    tvCard.classList.remove("is-visible");

    transitionTimer = window.setTimeout(() => {
        setTvText(event);
        if (playlist) {
            tvStory = mountStory(tvImage, playlist, labels, {
                fill: true,
                onSlide(index, count) {
                    tvSlide = index;
                    tvSlideCount = count;
                    updateTvContext(event);
                },
                onError: tvDiagnostics.failure,
                onEnd() {
                    if (tvEvents.length === 1) return true;
                    showNextTvEvent();
                    return false;
                },
            });
        } else {
            updateTvContext(event);
            tvCover = createPhotoFrame(tvImage, labels.imageArea, { fill: true, onError: () => tvDiagnostics.failure("image_failed") });
            tvCover.show({ url: event.image_tv || event.image_kiosk, thumbnail: event.image_thumb });
            scheduleNextTvEvent(event);
        }
        tvCard.classList.add("is-visible");
    }, 220);
}

function showNextTvEvent() {
    if (tvEvents.length === 0) {
        stopTvMedia();
        return;
    }

    applyTvEvent(tvEvents[tvEventIndex]);
    tvEventIndex = (tvEventIndex + 1) % tvEvents.length;
}

function applyTvData(data) {
    const currentEvent = tvEvents[(tvEventIndex + tvEvents.length - 1) % tvEvents.length];
    const wasRotating = tvEvents.length > 1;
    tvEvents = data.events;
    tvVersion.textContent = `${labels.versionLabel} ${data.content_version}`;
    if (tvEvents.length < 2) window.clearTimeout(slideTimer);

    if (tvEvents.length === 0) {
        window.clearTimeout(transitionTimer);
        stopTvMedia();
        tvDiagnostics.clear();
        tvCard.hidden = true;
        tvEmptyState.hidden = false;
        setTvEmptyMode(true);
        return;
    }

    tvCard.hidden = false;
    tvEmptyState.hidden = true;
    setTvEmptyMode(false);

    const currentIndex = currentEvent ? tvEvents.findIndex((event) => event.id === currentEvent.id) : -1;
    tvEventIndex = currentIndex >= 0 ? (currentIndex + 1) % tvEvents.length : 0;

    if (currentIndex < 0) {
        showNextTvEvent();
    } else {
        const updated = tvEvents[currentIndex];
        if (tvCover && currentEvent.image_tv === updated.image_tv && currentEvent.image_kiosk === updated.image_kiosk
            && currentEvent.image_thumb === updated.image_thumb
            && !storyPlaylist(updated, "tv") && tvCard.classList.contains("is-visible")) {
            setTvText(updated);
            updateTvContext(updated);
            if (!wasRotating) scheduleNextTvEvent(updated);
        } else {
            applyTvEvent(updated);
        }
    }
}

setupTvFullscreenButton();

window.addEventListener("pagehide", () => {
    window.clearTimeout(slideTimer);
    window.clearTimeout(transitionTimer);
    stopTvMedia();
    tvDiagnostics.clear();
});
window.addEventListener("pageshow", (event) => {
    if (event.persisted && tvEvents.length) {
        applyTvEvent(tvEvents[(tvEventIndex + tvEvents.length - 1) % tvEvents.length]);
    }
});

watchDisplay(labels, {
    snapshot: true,
    apply: applyTvData,
    onFailure() { tvDiagnostics.failure("update_failed"); },
    onError() {
        tvVersion.textContent = labels.versionUnavailable;
        if (!tvEvents.length) {
            tvCard.hidden = true;
            tvEmptyState.hidden = false;
            setTvEmptyMode(true);
        }
    },
});
