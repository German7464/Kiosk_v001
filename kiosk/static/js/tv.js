const tvScreen = document.querySelector(".tv-screen");
const tvCard = document.querySelector("[data-tv-card]");
const tvImage = document.querySelector("[data-tv-image]");
const tvDate = document.querySelector("[data-tv-date]");
const tvTitle = document.querySelector("[data-tv-title]");
const tvPlace = document.querySelector("[data-tv-place]");
const tvDescription = document.querySelector("[data-tv-description]");
const tvVersion = document.querySelector("[data-tv-version]");
const tvEmptyState = document.querySelector("[data-tv-empty-state]");
const tvFullscreenButton = document.querySelector("[data-tv-fullscreen]");
const baseSlideDuration = Number(tvScreen.dataset.slideDuration);
const minSlideDuration = 8000;
const maxSlideDuration = 24000;
const labels = tvScreen.dataset;

let tvEvents = [];
let tvEventIndex = 0;
let transitionTimer = null;
let slideTimer = null;
let imageRequest = 0;
let tvStory = null;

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

function eventTextLength(event) {
    return [event.title, event.short_description, event.place]
        .filter(Boolean)
        .join(" ")
        .length;
}

function slideDurationForEvent(event) {
    const readingTime = eventTextLength(event) * 70;
    return Math.min(maxSlideDuration, Math.max(minSlideDuration, baseSlideDuration + readingTime));
}

function scheduleNextTvEvent(event) {
    window.clearTimeout(slideTimer);

    if (tvEvents.length < 2) {
        return;
    }

    slideTimer = window.setTimeout(showNextTvEvent, slideDurationForEvent(event));
}

function stopTvStory() {
    if (tvStory) {
        tvStory.destroy();
        tvStory = null;
    }
}

function setTvText(event) {
    tvDate.textContent = event.event_date || labels.datePlaceholder;
    tvTitle.textContent = event.title;
    tvPlace.textContent = event.place || labels.placePlaceholder;
    tvDescription.textContent = event.short_description || labels.descriptionPlaceholder;
}

function applyTvEvent(event) {
    const playlist = event.story_slides && storyPlaylist(event, "tv");
    if (tvStory && playlist && tvStory.key === playlist.key) {
        setTvText(event);
        return;
    }
    stopTvStory();
    imageRequest += 1;
    window.clearTimeout(slideTimer);
    window.clearTimeout(transitionTimer);
    tvCard.classList.remove("is-visible");

    transitionTimer = window.setTimeout(() => {
        setTvText(event);
        if (playlist) {
            tvImage.style.backgroundImage = "";
            tvStory = mountStory(tvImage, playlist, labels, {
                onEnd() {
                    if (tvEvents.length === 1) return true;
                    showNextTvEvent();
                    return false;
                },
            });
        } else {
            setTvImage(event.image_tv || event.image_kiosk);
            scheduleNextTvEvent(event);
        }
        tvCard.classList.add("is-visible");
    }, 220);
}

function showTvImagePlaceholder() {
    tvImage.style.backgroundImage = "";
    tvImage.innerHTML = `<span>${labels.imageArea}</span>`;
}

function setTvImage(imageUrl) {
    const request = ++imageRequest;
    if (!imageUrl) {
        showTvImagePlaceholder();
        return;
    }

    const image = new Image();
    image.onload = () => {
        if (request !== imageRequest) {
            return;
        }
        tvImage.innerHTML = "";
        tvImage.style.backgroundImage = `url("${imageUrl}")`;
    };
    image.onerror = () => {
        if (request === imageRequest) {
            showTvImagePlaceholder();
        }
    };
    image.src = imageUrl;
}

function showNextTvEvent() {
    if (tvEvents.length === 0) {
        stopTvStory();
        return;
    }

    applyTvEvent(tvEvents[tvEventIndex]);
    tvEventIndex = (tvEventIndex + 1) % tvEvents.length;
}

function applyTvData(data) {
    const currentEvent = tvEvents[(tvEventIndex + tvEvents.length - 1) % tvEvents.length];
    tvEvents = data.events;
    tvVersion.textContent = `${labels.versionLabel} ${data.content_version}`;
    window.clearTimeout(slideTimer);

    if (tvEvents.length === 0) {
        window.clearTimeout(transitionTimer);
        imageRequest += 1;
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
        applyTvEvent(tvEvents[currentIndex]);
    }
}

setupTvFullscreenButton();

window.addEventListener("pagehide", stopTvStory);
window.addEventListener("pageshow", (event) => {
    if (event.persisted && tvEvents.length) {
        applyTvEvent(tvEvents[(tvEventIndex + tvEvents.length - 1) % tvEvents.length]);
    }
});

watchDisplay(labels, {
    snapshot: true,
    apply: applyTvData,
    onError() {
        tvVersion.textContent = labels.versionUnavailable;
        tvCard.hidden = true;
        tvEmptyState.hidden = false;
        setTvEmptyMode(true);
    },
});
