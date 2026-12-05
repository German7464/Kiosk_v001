function setupStoryTimeline(root, labels, actions) {
    const find = (selector) => root.querySelector(selector);
    const scroll = find("[data-timeline-scroll]");
    const board = find("[data-timeline-board]");
    const ruler = find("[data-timeline-ruler]");
    const photos = find("[data-story-photos-list]");
    const template = root.parentElement.querySelector("[data-story-row]");
    const block = find("[data-audio-block]");
    const name = find("[data-audio-name]");
    const overflow = find("[data-audio-overflow]");
    const repeat = find("[data-audio-repeat]");
    const end = find("[data-timeline-end]");
    const insert = find("[data-timeline-insertion]");
    const playhead = find("[data-timeline-playhead]");
    const cursor = find("[data-story-cursor]");
    const timeLabel = find("[data-story-time]");
    const warning = find("[data-timeline-warning]");
    const play = find("[data-play-story]");
    const restart = find("[data-play-start]");
    const scale = find("[data-time-scale]");
    const limit = (value, min, max) => Math.max(min, Math.min(max, value));
    const second = 1000;
    let frames = [];
    let track;
    let selected = 0;
    let musicSelected = false;
    let time = 0;
    let pixels = Number(scale.value);
    let timeline = storyTimeline([]);
    let clock;
    let soundtrack;
    let animation;
    let gesture;
    let lastDrag = -Infinity;

    function format(value, precise = false) {
        const duration = Math.max(0, Math.round(value));
        const minutes = Math.floor(duration / 60000);
        const seconds = String(Math.floor(duration / second) % 60).padStart(2, "0");
        const fraction = precise && duration % second ? "." + String(duration % second).padStart(3, "0").replace(/0+$/, "") : "";
        return `${minutes}:${seconds}${fraction}`;
    }

    function horizontalPosition(element, value) {
        element.style.left = `${value * pixels}px`;
    }

    function markCursor(value, follow = false) {
        time = limit(value, 0, timeline.total);
        cursor.value = time;
        const shown = clock ? Math.floor(time / 100) * 100 : time;
        const summary = `${format(shown, true)} / ${format(timeline.total, true)}`;
        if (timeLabel.textContent !== summary) {
            timeLabel.textContent = summary;
            cursor.setAttribute("aria-valuetext", summary);
        }
        horizontalPosition(playhead, time);
        const x = time * pixels;
        if (follow && (x < scroll.scrollLeft || x > scroll.scrollLeft + scroll.clientWidth - 12)) {
            scroll.scrollLeft = Math.max(0, x - Math.min(42, scroll.clientWidth / 3));
        }
        actions.showFrame(timeline.indexAt(time));
    }

    function stop() {
        window.cancelAnimationFrame(animation);
        soundtrack?.destroy();
        soundtrack = null;
        clock = null;
        play.textContent = labels.play;
    }

    function tick() {
        markCursor(clock.time(), true);
        if (time >= timeline.total) stop();
        else animation = window.requestAnimationFrame(tick);
    }

    function start() {
        if (!timeline.total) return;
        stop();
        actions.stopExcerpt();
        clock = createStoryClock(timeline.total);
        clock.seek(time >= timeline.total ? 0 : time);
        if (track) {
            soundtrack = createStorySound(new Audio(), track.url, track, clock, timeline.total, (blocked) => {
                if (blocked) warningText(labels.unavailable);
            });
        }
        play.textContent = labels.pause;
        clock.play();
        soundtrack?.seek();
        tick();
    }

    function warningText(message) {
        warning.textContent = message;
        warning.hidden = !message;
    }

    function drawRuler() {
        const step = (pixels < .03 ? 5 : pixels < .08 ? 2 : 1) * second;
        const first = Math.max(0, Math.floor(scroll.scrollLeft / (step * pixels)) - 1);
        const last = Math.ceil((scroll.scrollLeft + scroll.clientWidth) / (step * pixels));
        const range = `${pixels}/${first}/${last}`;
        if (ruler.dataset.range === range) return;
        ruler.dataset.range = range;
        const ticks = document.createDocumentFragment();
        for (let index = first; index <= last; index++) {
            const tick = document.createElement("span");
            tick.textContent = format(index * step);
            horizontalPosition(tick, index * step);
            ticks.append(tick);
        }
        ruler.replaceChildren(ticks);
    }

    function layout() {
        timeline = storyTimeline(frames, (frame) => frame === gesture?.frame && gesture.kind === "resize"
            ? gesture.value : frame.duration);
        const offset = gesture?.kind === "audio" ? gesture.value : track?.offset || 0;
        const length = track ? (track.end ?? track.duration ?? (track.start + timeline.total)) - track.start : 0;
        const audioEnd = offset + length;
        const visibleEnd = Math.max(0, Math.min(length, timeline.total - offset));
        const width = Math.max(timeline.total, audioEnd, track ? offset + second : 0, second) * pixels + 12;
        board.style.width = `${width}px`;
        drawRuler();
        for (const [index, row] of Array.from(photos.children).entries()) {
            const length = (timeline.starts[index + 1] ?? timeline.total) - timeline.starts[index];
            row.style.width = `${pixels * length}px`;
            row.title = `${format(timeline.starts[index], true)} · ${format(length, true)}`;
        }
        block.hidden = !track;
        repeat.hidden = !track?.loop || audioEnd >= timeline.total;
        horizontalPosition(end, timeline.total);
        if (track) {
            horizontalPosition(block, offset);
            block.style.width = `${Math.max(4, length * pixels)}px`;
            name.textContent = track.loop ? `♪ ${labels.music} ↻` : `♪ ${labels.music}`;
            const label = `${labels.selectMusic} · ${format(offset, true)}`;
            block.title = label;
            block.setAttribute("aria-label", label);
            overflow.hidden = visibleEnd >= length;
            horizontalPosition(overflow, visibleEnd);
            horizontalPosition(repeat, audioEnd);
            repeat.style.width = `${Math.max(0, timeline.total - audioEnd) * pixels}px`;
            repeat.textContent = "↻";
            repeat.title = labels.repeat;
        }
        warningText(!track ? "" : offset >= timeline.total ? labels.audio_outside
            : visibleEnd < length ? labels.audio_clipped : "");
        cursor.max = timeline.total;
        cursor.disabled = restart.disabled = play.disabled = !timeline.total;
        markCursor(time);
    }

    function highlight(index, music) {
        selected = index;
        musicSelected = music;
        for (const [position, row] of Array.from(photos.children).entries()) {
            row.querySelector("[data-select-frame]").setAttribute("aria-pressed", String(!music && position === index));
        }
        block.setAttribute("aria-pressed", String(music));
        find("[data-select-audio]").setAttribute("aria-pressed", String(music));
    }

    function select(index, focus = false) {
        stop();
        highlight(index, false);
        markCursor(timeline.starts[index] || 0, true);
        if (focus) photos.children[index]?.querySelector("[data-select-frame]").focus({ preventScroll: true });
    }

    function scrub(value) {
        stop();
        actions.stopExcerpt();
        markCursor(value, true);
        if (!musicSelected && frames.length) actions.selectFrame(timeline.indexAt(time), false, false);
    }

    function chooseMusic() {
        stop();
        highlight(selected, true);
        actions.selectAudio();
    }

    function point(clientX) {
        return (clientX - board.getBoundingClientRect().left) / pixels;
    }

    function snapped(value) {
        const target = timeline.starts.find((start) => Math.abs(start - value) * pixels <= 11);
        return target ?? value;
    }

    function startGesture(event, kind, index) {
        stop();
        actions.stopExcerpt();
        const frame = frames[index];
        const original = kind === "audio" ? track.offset : frame.duration;
        gesture = { kind, index, frame, original, value: original, origin: point(event.clientX), clientX: event.clientX, to: index };
        if (kind === "audio") {
            highlight(selected, true);
            actions.selectAudio();
        } else {
            actions.selectFrame(index, false, false);
            markCursor(timeline.starts[index]);
        }
    }

    function moveGesture(clientX) {
        if (!gesture) return;
        gesture.clientX = clientX;
        const position = point(clientX);
        const delta = position - gesture.origin;
        if (gesture.kind === "reorder") {
            const { index } = gesture;
            let target = index;
            for (const [step, start] of timeline.starts.entries()) {
                if ((step < index && position < start + frames[step].duration / 2) ||
                    (step > index && position > start + frames[step].duration / 2)) {
                    target = step;
                    if (step < index) break;
                }
            }
            gesture.to = target;
            insert.hidden = target === index;
            horizontalPosition(insert, timeline.starts[target + Number(target > index)] ?? timeline.total);
            return;
        }
        if (gesture.kind === "resize") gesture.value = limit(Math.round((gesture.original + delta) / 100) * 100, 1000, 60000);
        else gesture.value = limit(Math.round(snapped(gesture.original + delta)), 0, 1200000);
        layout();
    }

    function finish(apply) {
        if (!gesture) return;
        const { kind, index, to, original, value } = gesture;
        gesture = null;
        lastDrag = performance.now();
        insert.hidden = true;
        if (apply && kind === "reorder" && to !== index) actions.moveFrame(index, to, true);
        else if (apply && kind === "resize" && value !== original) actions.setDuration(value);
        else if (apply && kind === "audio" && value !== original) actions.setAudioOffset(value);
        else layout();
    }

    function bind(element, kind, index) {
        const listeners = {
            start: (event) => startGesture(event, kind, index),
            move: (event) => moveGesture(event.clientX),
            end: () => finish(true),
        };
        const interaction = interact(element);
        const autoScroll = { container: scroll, margin: 30, speed: 420 };
        if (kind === "resize") interaction.resizable({ edges: { right: "[data-resize-frame]" }, listeners, autoScroll });
        else interaction.draggable({
            allowFrom: kind === "reorder" ? "[data-drag-frame]" : null,
            lockAxis: "x", listeners, autoScroll,
            modifiers: kind === "audio" ? [interact.modifiers.snap({
                range: 11,
                targets: [(x, y) => {
                    if (!gesture) return null;
                    const left = board.getBoundingClientRect().left + window.scrollX;
                    const delta = gesture.origin - gesture.original;
                    return { x: left + (snapped((x - left) / pixels - delta) + delta) * pixels, y };
                }],
            })] : [],
        });
    }

    scroll.addEventListener("scroll", () => {
        drawRuler();
        if (gesture) moveGesture(gesture.clientX);
    });
    new ResizeObserver(drawRuler).observe(scroll);
    root.addEventListener("pointercancel", () => finish(false), true);
    root.closest("form").addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || !gesture) return;
        interact.stop();
        finish(false);
    });
    ruler.addEventListener("click", (event) => scrub(Math.round(point(event.clientX))));
    cursor.addEventListener("input", () => scrub(cursor.valueAsNumber));
    play.addEventListener("click", () => { if (clock) stop(); else start(); });
    restart.addEventListener("click", () => { markCursor(0, true); start(); });
    scale.addEventListener("change", () => { pixels = Number(scale.value); layout(); markCursor(time, true); });
    find("[data-select-audio]").addEventListener("click", chooseMusic);
    block.addEventListener("click", () => { if (performance.now() - lastDrag >= 200) chooseMusic(); });
    bind(block, "audio");

    return {
        stop, select,
        refreshTrack(value) {
            stop();
            track = value;
            layout();
        },
        refreshDurations() { stop(); layout(); },
        refreshImages(imageFor) {
            for (const [index, row] of Array.from(photos.children).entries()) row.querySelector("img").src = imageFor(frames[index]);
        },
        highlight,
        render(state, index, imageFor) {
            stop();
            root.hidden = state.mode !== "story";
            frames = root.hidden ? [] : state.frames;
            track = root.hidden ? null : state.audio;
            for (const row of photos.children) {
                interact(row).unset();
                interact(row.querySelector("[data-drag-frame]")).unset();
            }
            photos.replaceChildren();
            for (const [position, frame] of frames.entries()) {
                const row = template.content.firstElementChild.cloneNode(true);
                const button = row.querySelector("[data-select-frame]");
                button.querySelector("img").src = imageFor(frame);
                button.querySelector("[data-frame-number]").textContent = position + 1;
                button.setAttribute("aria-label", `${labels.frames} ${position + 1}`);
                button.addEventListener("click", () => actions.selectFrame(position));
                button.addEventListener("keydown", (event) => {
                    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
                    event.preventDefault();
                    const target = position + (event.key === "ArrowRight" ? 1 : -1);
                    if (target < 0 || target >= frames.length) return;
                    if (event.altKey) actions.moveFrame(position, target, true);
                    else actions.selectFrame(target, true);
                });
                const grip = row.querySelector("[data-drag-frame]");
                grip.hidden = frames.length < 2;
                bind(grip, "reorder", position);
                bind(row, "resize", position);
                photos.append(row);
            }
            layout();
            select(index);
        },
    };
}
