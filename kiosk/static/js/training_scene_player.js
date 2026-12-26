(() => {
    const preview = document.querySelector("[data-preview-snapshot]");
    if (!preview || window === window.parent) return;
    if (preview.dataset.displayScreen === "tv") {
        window.TrainingPlayer = {
            snapshot: () => ({ id: tvPlayback?.id, image: tvCover?.snapshot() }),
        };
        return;
    }

    function ensurePlaying() {
        const state = kioskStory?.snapshot();
        if (state && state.slide === state.total && !state.remaining) kioskStory.restartSlides();
    }

    window.TrainingPlayer = {
        snapshot() {
            const story = kioskStory?.snapshot();
            return {
                id: events[currentEventIndex]?.id, count: events.length, tag: selectedTagId,
                image: story?.image || cover?.snapshot(), paused: playbackPaused(), story,
            };
        },
        next: () => moveEvent(1),
        filter() {
            selectTag("2");
        },
        pause(value) {
            if (value) ensurePlaying();
            keyboardPaused = value;
            if (value) suspendFeedTimers();
            updatePlaybackPause();
            if (!value) resumeFeedTimers();
        },
        volume(value) {
            ensurePlaying();
            sound = { volume: Math.max(0, Math.min(100, value)), muted: false };
            changeSound();
        },
    };
})();
