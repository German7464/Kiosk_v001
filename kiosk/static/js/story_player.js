const storySlideDuration = 5000;

function storyFrameDuration(frame) {
    const duration = frame?.duration_ms;
    return Number.isInteger(duration) && duration >= 1000 && duration <= 60000 ? duration : storySlideDuration;
}

function storyPlaylist(event, screen) {
    if (!Array.isArray(event.story_slides) || !event.story_slides.length) return null;
    const images = event.story_slides.map((slide) => screen === "tv"
        ? slide.image_tv || slide.image_kiosk
        : slide.image_kiosk || slide.image_tv);
    const audio = event.story_audio || "";
    const thumbnails = event.story_slides.map((slide) => slide.image_thumb);
    const frames = event.story_slides;
    const clip = event.story_audio_clip;
    return { images, thumbnails, audio, frames, clip, key: JSON.stringify([event.id, images, thumbnails, audio, clip,
        frames.map((frame) => [storyFrameDuration(frame), frame.caption || ""])]) };
}

function storyTimeline(frames, duration = storyFrameDuration) {
    let total = 0;
    const starts = frames.map((frame) => {
        const start = total;
        total += duration(frame);
        return start;
    });
    return { starts, total, indexAt(time) {
        const next = starts.findIndex((start) => start > time);
        return Math.max(0, (next < 0 ? starts.length : next) - 1);
    } };
}

function createStoryClock(total) {
    let position = 0;
    let started;
    function time() {
        return Math.min(total, started === undefined ? position : position + performance.now() - started);
    }
    return {
        time,
        seek(value) {
            position = Math.max(0, Math.min(total, value));
            if (started !== undefined) started = performance.now();
        },
        play() { if (started === undefined) started = performance.now(); },
        pause() { position = time(); started = undefined; },
        running: () => started !== undefined,
    };
}

function createStorySound(audio, url, clip, clock, total, onState, onError) {
    const offset = clip?.offset || 0;
    const start = clip?.start || 0;
    const length = clip?.end == null ? Infinity : clip.end - start;
    const loop = clip?.loop ?? true;
    const end = Math.min(total, loop ? Infinity : offset + length);
    let timer;
    let attempt = 0;
    let blocked = false;
    let enabled = true;
    let finished = false;
    let wasPlaying = false;
    let disposed = false;

    function pause() {
        attempt++;
        if (!audio.paused) audio.pause();
    }

    function sourceTime(time) {
        const elapsed = Math.max(0, time - offset);
        const span = Number.isFinite(length) ? length : audio.duration * 1000;
        return (start + (loop && span > 0 ? elapsed % span : elapsed)) / 1000;
    }

    function sync(seek = false, retry = false) {
        window.clearTimeout(timer);
        if (disposed || !clock.running()) { pause(); return; }
        const time = clock.time();
        if (time >= end || finished) { pause(); return; }
        if (time < offset) {
            pause();
            timer = window.setTimeout(() => sync(true), offset - time);
            return;
        }
        const loopAt = loop && Number.isFinite(length) ? offset + (Math.floor((time - offset) / length) + 1) * length : end;
        timer = window.setTimeout(() => sync(loopAt < end), Math.min(loopAt, end) - time);
        if (seek) audio.currentTime = sourceTime(time);
        if (!enabled || audio.error || (blocked && !retry)) return;
        if (!audio.paused) return;
        const current = ++attempt;
        audio.play()?.then(() => {
            if (disposed || current !== attempt) return;
            blocked = false;
            onState?.(false);
        }).catch(() => {
            if (disposed || current !== attempt) return;
            blocked = true;
            onState?.(true);
        });
    }

    function checkSourceEnd() {
        if (loop || !Number.isFinite(length) || audio.paused) return;
        if (audio.currentTime * 1000 >= start + length) {
            finished = true;
            sync();
        }
    }

    function ended() {
        if (loop && !audio.loop) sync(true);
        else if (!loop) {
            finished = true;
            sync();
        }
    }

    function playing() {
        const time = clock.time();
        if (time < offset || time >= end || !clock.running() || !enabled) { pause(); return; }
        const expected = sourceTime(time);
        if (Math.abs(audio.currentTime - expected) > .25) audio.currentTime = expected;
    }

    function failed() {
        onError?.("audio_failed");
        onState?.(true);
    }

    const events = { timeupdate: checkSourceEnd, ended, error: failed, playing };
    for (const [name, handler] of Object.entries(events)) audio.addEventListener(name, handler);
    audio.preload = "metadata";
    audio.loop = loop && !Number.isFinite(length);
    audio.src = url;

    return {
        seek() { finished = false; audio.currentTime = sourceTime(clock.time()); sync(); },
        pause() { wasPlaying = !audio.paused; sync(); },
        resume() { sync(false, wasPlaying); wasPlaying = false; },
        setSound(level, muted, requestPlay) {
            enabled = Boolean(level) && !muted;
            audio.volume = level;
            audio.muted = muted;
            if (!enabled) pause();
            else if (requestPlay) sync(audio.paused, true);
        },
        blocked: () => blocked,
        destroy() {
            disposed = true;
            window.clearTimeout(timer);
            pause();
            for (const [name, handler] of Object.entries(events)) audio.removeEventListener(name, handler);
            audio.removeAttribute("src");
            audio.load();
        },
    };
}

function createStoryAudioRange(audio, clip, replay) {
    let timer;
    let finished = false;
    const start = clip.start / 1000;
    const stop = clip.end / 1000;

    function seekToStart() {
        audio.currentTime = start;
    }

    function cancel() {
        window.clearTimeout(timer);
    }

    function update() {
        cancel();
        if (audio.paused || audio.seeking || finished) return;
        const end = Number.isFinite(audio.duration) ? Math.min(stop, audio.duration) : stop;
        if (audio.currentTime >= end) {
            endRange();
        } else {
            timer = window.setTimeout(update, Math.max(25, (end - audio.currentTime) * 1000 / (audio.playbackRate || 1)));
        }
    }

    function endRange() {
        if (finished) return;
        cancel();
        if (clip.loop) {
            seekToStart();
            if (audio.paused) replay?.();
            else update();
        } else {
            finished = true;
            audio.pause();
        }
    }

    const events = { playing: update, timeupdate: update, seeked: update, waiting: cancel, pause: cancel, ended: endRange };
    for (const [name, handler] of Object.entries(events)) audio.addEventListener(name, handler);
    seekToStart();
    return {
        finished: () => finished,
        destroy() {
            cancel();
            for (const [name, handler] of Object.entries(events)) audio.removeEventListener(name, handler);
        },
    };
}

function mountStory(container, playlist, labels, {
    onEnd, onSlide, onError, manual = false, showPosition = true, showSoundButton = true,
    fill = false, externalSound, preparedFrame,
} = {}) {
    let index = 0;
    let timer = null;
    let startedAt;
    let elapsed = 0;
    let slideFinished = false;
    let paused = false;
    let independentSlides = false;
    let prefetched = null;
    let disposed = false;
    let preserve = Boolean(preparedFrame);
    let audioStarted = false;
    let pausedAudio;

    function append(tag, className, parent = container) {
        const element = document.createElement(tag);
        element.className = className;
        parent.appendChild(element);
        return element;
    }

    function button(className, label, action) {
        const element = append("button", className);
        element.type = "button";
        element.textContent = label;
        element.addEventListener("click", action);
        return element;
    }

    container.classList.add("story-player");
    const frame = preparedFrame || createPhotoFrame(container, labels.imageArea, { fill });
    const caption = playlist.frames?.some((entry) => entry.caption) ? append("p", "story-frame-caption") : null;
    const progress = append("div", "story-progress");
    progress.setAttribute("aria-hidden", "true");
    const bars = playlist.images.map(() =>
        append("div", "story-progress-fill", append("div", "story-progress-segment", progress)));
    const position = showPosition ? append("span", "story-position") : null;
    const previous = manual && playlist.images.length > 1
        ? button("story-step story-previous", "‹", () => step(-1)) : null;
    const next = previous ? button("story-step story-next", "›", () => step(1)) : null;
    if (previous) {
        previous.setAttribute("aria-label", labels.storyPrevious);
        next.setAttribute("aria-label", labels.storyNext);
    }

    const audio = playlist.audio ? document.createElement("audio") : null;
    const timeline = storyTimeline(playlist.images.map((_, index) => playlist.frames?.[index]));
    const clock = createStoryClock(timeline.total);
    const sound = audio && showSoundButton && !externalSound
        ? button("story-sound", labels.storyEnableSound, toggleSound) : null;
    const soundtrack = audio && createStorySound(audio, playlist.audio, playlist.clip, clock, timeline.total, (blocked) => {
        externalSound?.onState(blocked);
        updateSound();
    }, onError);
    let localMuted = false;
    if (audio) {
        audio.addEventListener("playing", () => {
            audioStarted = true;
            updateSound();
        });
        audio.addEventListener("pause", updateSound);
        audio.addEventListener("error", () => {
            if (sound) {
                sound.disabled = true;
                sound.textContent = labels.storyAudioUnavailable;
            }
        });
        if (externalSound) soundtrack.setSound(externalSound.level, externalSound.muted, false);
    }

    function updateSound() {
        if (disposed || !sound || sound.disabled) return;
        sound.textContent = audio.paused ? labels.storyEnableSound : labels.storyMute;
    }

    function setSound(level, muted, requestPlay) {
        if (!disposed) soundtrack?.setSound(level, muted, requestPlay);
    }

    function toggleSound() {
        localMuted = !audio.paused;
        setSound(1, localMuted, !localMuted);
    }

    function release(image) {
        if (!image) return;
        image.onload = null;
        image.onerror = null;
        image.removeAttribute("src");
    }

    function slideElapsed() {
        if (!independentSlides) return Math.max(0, Math.min(slideDuration(), clock.time() - timeline.starts[index]));
        return startedAt === undefined ? elapsed : Math.min(slideDuration(), elapsed + performance.now() - startedAt);
    }

    function slideDuration() {
        return storyFrameDuration(playlist.frames?.[index]);
    }

    function startSlideTimer() {
        const remaining = slideDuration() - slideElapsed();
        const bar = bars[index];
        bar.getBoundingClientRect();
        bar.style.transition = `transform ${remaining}ms linear`;
        bar.style.transform = "scaleX(1)";
        startedAt = performance.now();
        timer = window.setTimeout(() => {
            elapsed = slideDuration();
            startedAt = undefined;
            slideFinished = true;
            if (!independentSlides && clock.time() >= timeline.total) {
                if (index + 1 < playlist.images.length) show(playlist.images.length - 1, true);
                if (onEnd && onEnd()) restartSlides();
            } else if (index + 1 < playlist.images.length) {
                show(independentSlides ? index + 1 : Math.max(index + 1, timeline.indexAt(clock.time())));
            }
            else if (onEnd && onEnd()) restartSlides();
        }, Math.ceil(remaining));
    }

    function audioSnapshot() {
        if (!audio) return null;
        let state = "stopped";
        if (audio.error) state = "failed";
        else if (audio.muted || !audio.volume) state = "muted";
        else if (soundtrack.blocked()) state = "blocked";
        else if (!audio.paused) state = audioStarted ? "playing" : "loading";
        else if (pausedAudio?.state === "playing") state = "paused";
        return { url: playlist.audio, currentTime: audio.currentTime, duration: audio.duration, volume: audio.muted ? 0 : audio.volume, state };
    }

    function setPaused(value) {
        if (disposed || paused === value) return;
        paused = value;
        if (paused) {
            elapsed = slideElapsed();
            startedAt = undefined;
            window.clearTimeout(timer);
            const bar = bars[index];
            bar.style.transition = "none";
            bar.style.transform = `scaleX(${elapsed / slideDuration()})`;
            pausedAudio = audioSnapshot();
            clock.pause();
            soundtrack?.pause();
        } else {
            clock.play();
            if (!slideFinished) startSlideTimer();
            soundtrack?.resume();
            pausedAudio = null;
        }
    }

    function show(nextIndex, finished = false) {
        if (disposed || nextIndex < 0 || nextIndex >= playlist.images.length) return;
        window.clearTimeout(timer);
        elapsed = 0;
        startedAt = undefined;
        slideFinished = finished;
        index = nextIndex;
        if (caption) {
            caption.textContent = playlist.frames[index].caption || "";
            caption.hidden = !caption.textContent;
        }
        const url = playlist.images[index];
        const current = url && prefetched && prefetched.url === url ? prefetched.image : null;
        if (prefetched && current !== prefetched.image) release(prefetched.image);
        prefetched = null;
        onSlide?.(index + 1, playlist.images.length);
        frame.show({ url, thumbnail: playlist.thumbnails?.[index] }, current, {
            preserve, reportError: () => onError?.("image_failed"),
        });
        preserve = false;
        const nextUrl = playlist.images[index + 1];
        if (nextUrl && nextUrl !== url) {
            const image = new Image();
            prefetched = { url: nextUrl, image };
            image.src = nextUrl;
        }
        if (previous) {
            previous.disabled = index === 0;
            next.disabled = index === playlist.images.length - 1;
        }
        if (position) position.textContent = `${index + 1} / ${playlist.images.length}`;
        for (const [step, bar] of bars.entries()) {
            bar.style.transition = "none";
            bar.style.transform = `scaleX(${step < index ? 1 : step === index ? slideElapsed() / slideDuration() : 0})`;
        }
        if (!paused && !finished) startSlideTimer();
    }

    function step(direction) {
        const target = index + direction;
        if (target < 0 || target >= playlist.images.length) return;
        independentSlides = true;
        show(target);
    }

    function restartSlides() {
        independentSlides = false;
        clock.seek(0);
        if (!paused) clock.play();
        soundtrack?.seek();
        show(0);
    }

    restartSlides();
    return {
        key: playlist.key,
        setSound,
        setPaused,
        snapshot() {
            const elapsed = slideElapsed();
            return {
                slide: index + 1, total: playlist.images.length, elapsed,
                remaining: slideDuration() - elapsed, image: frame.snapshot(),
                audio: audioSnapshot(),
            };
        },
        step,
        restartSlides,
        destroy() {
            disposed = true;
            window.clearTimeout(timer);
            frame.destroy();
            if (prefetched) release(prefetched.image);
            soundtrack?.destroy();
            container.classList.remove("story-player");
            container.textContent = "";
        },
    };
}
