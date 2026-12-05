const storySlideDuration = 5000;

function storyPlaylist(event, screen) {
    if (!Array.isArray(event.story_slides) || !event.story_slides.length) return null;
    const images = event.story_slides.map((slide) => screen === "tv"
        ? slide.image_tv || slide.image_kiosk
        : slide.image_kiosk || slide.image_tv);
    const audio = event.story_audio || "";
    return { images, audio, key: JSON.stringify([event.id, images, audio]) };
}

function mountStory(container, playlist, labels, { onEnd, manual = false, externalSound } = {}) {
    let index = 0;
    let timer = null;
    let current = null;
    let prefetched = null;
    let disposed = false;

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
    container.textContent = "";
    const frame = append("div", "story-frame");
    const placeholder = append("span", "story-placeholder");
    placeholder.textContent = labels.imageArea;
    const progress = append("div", "story-progress");
    progress.setAttribute("aria-hidden", "true");
    const bar = append("div", "story-progress-fill", progress);
    const position = append("span", "story-position");
    const previous = manual && playlist.images.length > 1
        ? button("story-step story-previous", "‹", () => show(index - 1)) : null;
    const next = previous ? button("story-step story-next", "›", () => show(index + 1)) : null;
    if (previous) {
        previous.setAttribute("aria-label", labels.storyPrevious);
        next.setAttribute("aria-label", labels.storyNext);
    }

    const audio = playlist.audio ? document.createElement("audio") : null;
    const sound = audio && !externalSound ? button("story-sound", labels.storyEnableSound, toggleSound) : null;
    if (audio) {
        audio.loop = true;
        audio.src = playlist.audio;
        audio.addEventListener("playing", updateSound);
        audio.addEventListener("pause", updateSound);
        audio.addEventListener("error", () => {
            if (sound) {
                sound.disabled = true;
                sound.textContent = labels.storyAudioUnavailable;
            } else {
                externalSound.onState(true);
            }
        });
        if (externalSound) setSound(externalSound.level, externalSound.muted, true);
        else playSound();
    }

    function updateSound() {
        if (disposed || !sound || sound.disabled) return;
        sound.textContent = audio.paused ? labels.storyEnableSound : labels.storyMute;
    }

    function playSound() {
        const result = audio.play();
        if (result && typeof result.then === "function") {
            result.then(() => {
                if (!disposed && externalSound) externalSound.onState(false);
            }).catch(() => {
                if (!disposed && externalSound) externalSound.onState(true);
                updateSound();
            });
        }
    }

    function setSound(level, muted, requestPlay) {
        if (!audio || disposed) return;
        audio.volume = level;
        if (muted || !level) audio.pause();
        else if (requestPlay && audio.paused) playSound();
    }

    function toggleSound() {
        if (audio.paused) playSound();
        else audio.pause();
    }

    function release(image) {
        if (!image) return;
        image.onload = null;
        image.onerror = null;
        image.removeAttribute("src");
    }

    function show(nextIndex) {
        if (disposed || nextIndex < 0 || nextIndex >= playlist.images.length) return;
        window.clearTimeout(timer);
        index = nextIndex;
        const url = playlist.images[index];
        release(current);
        frame.textContent = "";
        current = url && prefetched && prefetched.url === url ? prefetched.image : null;
        if (prefetched && current !== prefetched.image) release(prefetched.image);
        prefetched = null;
        placeholder.hidden = Boolean(url);
        if (url) {
            const image = current || new Image();
            image.alt = "";
            image.draggable = false;
            image.onerror = () => {
                image.hidden = true;
                placeholder.hidden = false;
            };
            image.onload = () => { placeholder.hidden = true; };
            frame.appendChild(image);
            if (!current) image.src = url;
            if (image.complete && !image.naturalWidth) image.onerror();
            current = image;
        }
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
        position.textContent = `${index + 1} / ${playlist.images.length}`;
        bar.style.transition = "none";
        bar.style.transform = "scaleX(0)";
        bar.getBoundingClientRect();
        bar.style.transition = `transform ${storySlideDuration}ms linear`;
        bar.style.transform = "scaleX(1)";
        timer = window.setTimeout(() => {
            if (index + 1 < playlist.images.length) show(index + 1);
            else if (onEnd && onEnd()) show(0);
        }, storySlideDuration);
    }

    show(0);
    return {
        key: playlist.key,
        setSound,
        restartSlides() { show(0); },
        destroy() {
            disposed = true;
            window.clearTimeout(timer);
            release(current);
            if (prefetched) release(prefetched.image);
            if (audio) {
                audio.pause();
                audio.removeAttribute("src");
                audio.load();
            }
            container.classList.remove("story-player");
            container.textContent = "";
        },
    };
}
