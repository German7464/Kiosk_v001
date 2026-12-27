const tvScreen = document.querySelector(".tv-screen");
const tvCard = document.querySelector("[data-tv-card]");
const tvImage = document.querySelector("[data-tv-image]");
const tvDescription = document.querySelector("[data-tv-description]");
const tvCopy = document.querySelector("[data-tv-copy]");
const tvReadingWindow = document.querySelector("[data-tv-reading-window]");
const tvVersion = document.querySelector("[data-tv-version]");
const tvPostStatus = document.querySelector("[data-tv-post-status]");
const tvEmptyState = document.querySelector("[data-tv-empty-state]");
const tvFullscreenButton = document.querySelector("[data-tv-fullscreen]");
const labels = tvScreen.dataset;
const tvPreview = labels.previewSnapshot;
const tvDiagnostics = tvPreview || document.documentElement?.hasAttribute?.("data-portable-display")
    ? { update() {}, clear() {}, failure() {} } : createDisplayDiagnostics("tv");

let tvEvents = [];
let tvSound;
let tvRevision;
let tvPlayback = null;
let tvResumeId;
let slideTimer = null;
let tvStory = null;
let tvCover = null;
let tvSlide;
let tvSlideCount;
const tvPages = !tvPreview && typeof displayPages === "function" ? displayPages({
    boundary: () => !tvPlayback || (tvPlayback.mediaDone && tvPlayback.captionDone),
}) : null;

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

function stopTvMedia() {
    window.clearTimeout(slideTimer);
    tvStory?.destroy();
    tvCover?.destroy();
    tvStory = tvCover = null;
    tvSlide = tvSlideCount = null;
}

function stopTvPlayback() {
    tvPlayback?.stopCaption?.();
    tvPlayback = null;
    stopTvMedia();
}

function startTvCaption(playback) {
    playback.stopCaption?.();
    const text = playback.text;
    tvDescription.textContent = text;
    tvCopy.hidden = !text;
    tvCard.classList.toggle("tv-card--photo-only", !text);
    playback.captionDone = !text;
    playback.stopCaption = text ? playTvCaption(tvReadingWindow, tvDescription, () => {
        playback.captionDone = true;
        advanceTvWhenReady(playback);
    }) : null;
}

function updateTvContext(id) {
    const position = tvEvents.findIndex((entry) => entry.id === id) + 1;
    if (!position) return;
    const total = tvEvents.length;
    const status = `${position}/${total} · ID ${id}`;
    if (tvPostStatus.textContent !== status) tvPostStatus.textContent = status;
    tvPostStatus.hidden = false;
    tvDiagnostics.update(id, position, total, tvSlide, tvSlideCount);
}

function startTvMedia(event, playlist, playback) {
    stopTvMedia();

    function finishMedia() {
        playback.mediaDone = true;
        advanceTvWhenReady(playback);
    }

    if (playlist) {
        tvStory = mountStory(tvImage, playlist, labels, {
            fill: true,
            showSoundButton: false,
            externalSound: tvSound,
            onSlide(index, count) {
                tvSlide = index;
                tvSlideCount = count;
                updateTvContext(event.id);
            },
            onError: tvDiagnostics.failure,
            onEnd: finishMedia,
        });
        return;
    }
    updateTvContext(event.id);
    tvCover = createPhotoFrame(tvImage, labels.imageArea, {
        fill: true, onError: () => tvDiagnostics.failure("image_failed"),
    });
    tvCover.show({ url: event.image_tv || event.image_kiosk, thumbnail: event.image_thumb }, null, { retry: true });
    slideTimer = window.setTimeout(finishMedia, Number(labels.slideDuration) || 10000);
}

function applyTvEvent(event) {
    const playlist = storyPlaylist(event, "tv");
    const mediaKey = playlist?.key || JSON.stringify([event.image_tv || event.image_kiosk, event.image_thumb]);
    const text = postText(event).trim();
    tvImage.hidden = isTextOnlyPost(event, playlist);
    tvCard.classList.toggle("tv-card--text-only", tvImage.hidden);
    if (tvPlayback?.id !== event.id) {
        stopTvPlayback();
        tvPlayback = { id: event.id };
    }
    const playback = tvPlayback;
    if (playback.text !== text) {
        playback.text = text;
        startTvCaption(playback);
    }
    if (playback.mediaKey !== mediaKey) {
        playback.mediaKey = mediaKey;
        playback.mediaDone = false;
        startTvMedia(event, playlist, playback);
    }
    updateTvContext(event.id);
    advanceTvWhenReady(playback);
}

function advanceTvWhenReady(playback) {
    if (tvPlayback !== playback || !playback.mediaDone || !playback.captionDone) return;
    tvPages?.boundary();
    if (tvEvents.length > 1) {
        const index = tvEvents.findIndex((event) => event.id === playback.id);
        applyTvEvent(tvEvents[(index + 1) % tvEvents.length]);
    } else if (tvStory) {
        playback.mediaDone = false;
        startTvCaption(playback);
        tvStory.restartSlides();
    }
}

function applyTvData(data) {
    if (Number.isInteger(data.local_volume) && data.local_volume >= 0 && data.local_volume <= 100) {
        tvSound = {
            level: data.local_volume / 100, muted: false,
            onState(blocked) {
                if (!tvPreview) return;
                if (tvStory?.snapshot().audio?.state === "failed") reportPreviewSound("failed");
                else reportPreviewSound(blocked ? "blocked" : "enabled");
            },
        };
    }
    const activeId = tvPlayback?.id;
    const previousIndex = tvEvents.findIndex((event) => event.id === activeId);
    const previousOrder = previousIndex < 0 ? [] : tvEvents.slice(previousIndex + 1).concat(tvEvents.slice(0, previousIndex));
    tvEvents = data.events;
    tvRevision = data.local_revision;
    tvVersion.textContent = `${labels.versionLabel} ${data.content_version}`;
    tvCard.hidden = !tvEvents.length;
    tvEmptyState.hidden = Boolean(tvEvents.length);

    if (tvEvents.length === 0) {
        tvPostStatus.hidden = true;
        stopTvPlayback();
        tvPages?.boundary();
        tvDiagnostics.clear();
    } else {
        const byId = new Map(tvEvents.map((event) => [event.id, event]));
        applyTvEvent(byId.get(activeId) || byId.get(previousOrder.find((event) => byId.has(event.id))?.id) || tvEvents[0]);
    }
}

setupTvFullscreenButton();

window.addEventListener("pagehide", () => {
    tvResumeId = tvPlayback?.id;
    stopTvPlayback();
    tvDiagnostics.clear();
});
window.addEventListener("pageshow", (event) => {
    if (event.persisted && tvEvents.length) {
        applyTvEvent(tvEvents.find((entry) => entry.id === tvResumeId) || tvEvents[0]);
    }
});

if (tvPreview) {
    applyTvData(JSON.parse(tvPreview));
    window.addEventListener("kiosk-preview-sound", event => {
        const audio = tvStory?.snapshot().audio;
        if (!audio || audio.state === "failed") return reportPreviewSound("failed");
        const muted = event.detail?.muted === true;
        if (tvSound) Object.assign(tvSound, { level: 1, muted });
        tvStory.setSound(1, muted, !muted);
        reportPreviewSound(muted ? "muted" : "enabled");
    });
} else watchDisplay(labels, {
    pages: tvPages,
    snapshot: true,
    apply: applyTvData,
    playback: () => renderedPost(tvRevision, tvPlayback?.id, tvCover, tvStory),
    onFailure: tvDiagnostics.pollFailed,
    onSuccess: tvDiagnostics.pollSucceeded,
    onError() {
        tvVersion.textContent = labels.versionUnavailable;
        if (!tvEvents.length) {
            tvCard.hidden = true;
            tvEmptyState.hidden = false;
        }
    },
});
