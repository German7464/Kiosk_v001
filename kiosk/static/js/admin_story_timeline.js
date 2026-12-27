function setupStoryTimeline(root, labels, actions) {
    const find = (selector) => root.querySelector(selector);
    const scroll = find("[data-timeline-scroll]");
    const board = find("[data-timeline-board]");
    const ruler = find("[data-timeline-ruler]");
    const photos = find("[data-story-photos-list]");
    const template = root.parentElement.querySelector("[data-story-row]");
    const block = find("[data-audio-block]");
    const addAudio = find("[data-add-audio]");
    const musicButton = find("[data-select-audio]");
    const rowGrip = find("[data-drag-row]");
    const trimHandle = find("[data-trim-end]");
    const rowField = find("[data-row-start]");
    const clip = find("[data-audio-clip]");
    const repeats = find("[data-audio-repeats]");
    const quiet = find("[data-audio-quiet]");
    const tail = find("[data-audio-tail]");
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
    let playbackClip;
    let rowStart = 0;
    let origin = 0;
    let playbackIssue = false;
    const wave = setupAudioWaveform(find("[data-waveform]"), updateWarning);
    let selected = 0;
    let musicSelected = false;
    let time = 0;
    let pixels = Number(scale.value);
    let timeline = storyTimeline([]);
    let clock;
    let soundtrack;
    let animation;
    let gesture;

    function format(value, precise = false) {
        const duration = Math.round(Math.abs(value));
        const minutes = Math.floor(duration / 60000);
        const seconds = String(Math.floor(duration / second) % 60).padStart(2, "0");
        const fraction = precise && duration % second ? "." + String(duration % second).padStart(3, "0").replace(/0+$/, "") : "";
        return `${value < 0 ? "−" : ""}${minutes}:${seconds}${fraction}`;
    }

    function horizontalPosition(element, value) {
        element.style.left = `${(value - origin) * pixels}px`;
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
        horizontalPosition(playhead, rowStart + time);
        const x = (rowStart + time - origin) * pixels;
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
        if (playbackIssue) {
            playbackIssue = false;
            updateWarning();
        }
    }

    function tick() {
        markCursor(clock.time(), true);
        if (time >= timeline.total) stop();
        else animation = window.requestAnimationFrame(tick);
    }

    function start() {
        if (!timeline.total) return;
        stop();
        clock = createStoryClock(timeline.total);
        clock.seek(time >= timeline.total ? 0 : time);
        if (track) {
            soundtrack = createStorySound(new Audio(), track.url, playbackClip, clock, timeline.total, (blocked) => {
                playbackIssue = blocked;
                updateWarning();
            });
        }
        play.textContent = labels.pause;
        clock.play();
        soundtrack?.seek();
        tick();
    }

    function updateWarning() {
        let message = "";
        if (track) {
            if (timeline.total && track.offset >= timeline.total) message = labels.audio_outside;
            else if (playbackIssue || wave.status() === "failed") message = track.duration ? labels.unavailable : labels.unknown;
            else if (wave.status() === "loading") message = labels.waveLoading;
            else if (timeline.total && playbackClip?.end > rowStart + timeline.total) message = labels.audio_clipped;
        }
        if (warning.textContent !== message) warning.textContent = message;
        warning.hidden = !message;
    }

    function drawRuler() {
        const step = (pixels < .01 ? 10 : pixels < .03 ? 5 : pixels < .08 ? 2 : 1) * second;
        const first = Math.max(Math.floor(origin / step), Math.floor((scroll.scrollLeft / pixels + origin) / step) - 1);
        const last = Math.ceil(((scroll.scrollLeft + scroll.clientWidth) / pixels + origin) / step);
        const range = `${pixels}/${origin}/${first}/${last}`;
        if (ruler.dataset.range === range) return;
        ruler.dataset.range = range;
        const ticks = document.createDocumentFragment();
        for (let index = first; index <= last; index++) {
            if (index * step < origin) continue;
            const tick = document.createElement("span");
            tick.textContent = format(index * step);
            horizontalPosition(tick, index * step);
            ticks.append(tick);
        }
        ruler.replaceChildren(ticks);
    }

    function fittedEnd(start) {
        return Math.min(track.duration, start + Math.max(1, timeline.total));
    }

    function span(element, from, to) {
        element.hidden = to <= from;
        horizontalPosition(element, from);
        element.style.width = `${Math.max(0, to - from) * pixels}px`;
    }

    function drawRepeats() {
        const from = playbackClip?.end ?? track?.duration;
        const length = from - playbackClip?.start;
        const to = rowStart + timeline.total;
        if (!playbackClip?.loop || !(length > 0) || from >= to) {
            repeats.replaceChildren();
            repeats.classList.remove("timeline-repeat-pattern");
            return;
        }
        const small = length * pixels < 4;
        const left = pointAt(scroll.scrollLeft);
        const right = pointAt(scroll.scrollLeft + scroll.clientWidth);
        const first = Math.max(0, Math.floor((left - from) / length));
        const count = Math.ceil((Math.min(right, to) - from) / length);
        repeats.classList.toggle("timeline-repeat-pattern", small);
        if (small) {
            span(repeats, from, to);
            repeats.style.setProperty("--repeat-step", `${Math.max(1, length * pixels)}px`);
            repeats.replaceChildren();
            return;
        }
        repeats.hidden = false;
        repeats.style.left = "0";
        repeats.style.width = "100%";
        const nodes = document.createDocumentFragment();
        for (let index = first; index < count; index++) {
            const start = from + index * length;
            const node = document.createElement("span");
            node.className = "timeline-repeat";
            node.dataset.repeat = index + 2;
            span(node, start, Math.min(start + length, to));
            node.textContent = `↻ ${index + 2}`;
            nodes.append(node);
        }
        repeats.replaceChildren(nodes);
    }

    function drawVisible() {
        drawRuler();
        if (!track) return;
        wave.draw(scroll.scrollLeft, scroll.clientWidth, pixels, origin);
        drawRepeats();
    }

    function projectClip() {
        if (!track) return null;
        const start = gesture?.kind === "row" ? gesture.value : track.start;
        const end = gesture?.kind === "trim" ? gesture.value
            : track.fit && track.duration ? fittedEnd(start)
            : track.end == null ? null : track.end + start - track.start;
        return { ...track, start, end };
    }

    function trimLimit() {
        return Math.min(track.duration, rowStart + timeline.total);
    }

    function rowLimit() {
        const length = track.fit ? 1 : (track.end ?? track.duration) - track.start;
        return Math.max(0, track.duration - length);
    }

    function layout() {
        timeline = storyTimeline(frames, (frame) => frame === gesture?.frame && gesture.kind === "resize"
            ? gesture.value : frame.duration);
        playbackClip = projectClip();
        origin = -(track?.offset || 0);
        rowStart = (playbackClip?.start || 0) + origin;
        const rowEnd = rowStart + timeline.total;
        const sourceEnd = playbackClip?.end ?? track?.duration ?? rowEnd;
        const width = (Math.max(rowEnd, track?.duration || 0, sourceEnd, second) - origin) * pixels + 12;
        board.style.width = `${width}px`;
        horizontalPosition(photos, rowStart);
        horizontalPosition(rowGrip, rowStart);
        for (const [index, row] of Array.from(photos.children).entries()) {
            const length = (timeline.starts[index + 1] ?? timeline.total) - timeline.starts[index];
            row.style.width = `${pixels * length}px`;
            row.title = `${format(rowStart + timeline.starts[index], true)} · ${format(length, true)}`;
        }
        block.hidden = !track;
        addAudio.hidden = Boolean(track);
        musicButton.setAttribute("aria-label", track ? labels.selectMusic : labels.addAudio);
        const canMove = Boolean(track?.duration && timeline.total);
        rowGrip.hidden = find("[data-row-start-label]").hidden = !canMove;
        find("[data-audio-details]").hidden = !track;
        trimHandle.hidden = !canMove || trimLimit() <= track.start || !timeline.total;
        horizontalPosition(end, rowEnd);
        if (track) {
            if (canMove) {
                rowField.min = origin / second;
                rowField.max = Math.max(rowStart, rowLimit() + origin) / second;
                rowField.value = rowStart / second;
            }
            const start = playbackClip.start;
            span(quiet, rowStart, Math.min(rowEnd, start));
            span(clip, start, Math.max(start, sourceEnd));
            clip.classList.toggle("timeline-clip-outside", start >= rowEnd);
            span(tail, sourceEnd, playbackClip.loop ? sourceEnd : rowEnd);
            quiet.textContent = tail.textContent = labels.silence;
            horizontalPosition(trimHandle, sourceEnd);
            const summary = sourceEnd > start ? `${labels.excerpt} ${format(start, true)}–${format(sourceEnd, true)} · ${format(sourceEnd - start, true)}` : "";
            find("[data-audio-summary]").textContent = timeline.total ? summary : labels.addFrame;
        }
        updateWarning();
        cursor.max = timeline.total;
        cursor.disabled = restart.disabled = play.disabled = !timeline.total;
        drawVisible();
        markCursor(time);
    }

    function highlight(index, music) {
        selected = index;
        musicSelected = music;
        for (const [position, row] of Array.from(photos.children).entries()) {
            row.querySelector("[data-select-frame]").setAttribute("aria-pressed", String(!music && position === index));
        }
        block.classList.toggle("timeline-wave-selected", music);
        musicButton.setAttribute("aria-expanded", String(music));
    }

    function select(index, focus = false) {
        stop();
        highlight(index, false);
        markCursor(timeline.starts[index] || 0, true);
        if (focus) photos.children[index]?.querySelector("[data-select-frame]").focus({ preventScroll: true });
    }

    function scrub(value) {
        stop();
        markCursor(value, true);
        if (!musicSelected && frames.length) actions.selectFrame(timeline.indexAt(time), false, false);
    }

    function chooseMusic() {
        if (!track) { actions.pickAudio(); return; }
        stop();
        highlight(selected, !musicSelected);
        actions.selectAudio(musicSelected);
        markCursor(time);
    }

    function pointAt(x) {
        return x / pixels + origin;
    }

    function point(clientX) {
        return pointAt(clientX - board.getBoundingClientRect().left);
    }

    function startGesture(event, kind, index) {
        stop();
        const frame = frames[index];
        const original = kind === "row" ? track.start : kind === "trim" ? playbackClip.end ?? track.duration : frame.duration;
        gesture = { kind, index, frame, original, value: original, origin: point(event.clientX), clientX: event.clientX, to: index };
        if (frame) {
            actions.selectFrame(index, false, false);
            markCursor(timeline.starts[index]);
        }
    }

    function trimPosition(value) {
        let snapped = Math.round(value / 100) * 100;
        let closest = 6 / pixels;
        for (const boundary of [...timeline.starts, timeline.total]) {
            const position = rowStart + boundary;
            const distance = Math.abs(position - value);
            if (distance < closest) {
                snapped = position;
                closest = distance;
            }
        }
        return limit(snapped, track.start + 1, trimLimit());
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
                const center = rowStart + start + frames[step].duration / 2;
                if ((step < index && position < center) || (step > index && position > center)) {
                    target = step;
                    if (step < index) break;
                }
            }
            gesture.to = target;
            insert.hidden = target === index;
            horizontalPosition(insert, rowStart + (timeline.starts[target + Number(target > index)] ?? timeline.total));
            return;
        }
        const value = gesture.original + delta;
        if (gesture.kind === "resize") gesture.value = limit(Math.round(value / 100) * 100, 1000, 60000);
        else if (gesture.kind === "row") gesture.value = limit(Math.round(value / 100) * 100, 0, rowLimit());
        else gesture.value = trimPosition(value);
        layout();
    }

    function setStart(value) {
        const start = limit(Math.round(value), 0, rowLimit());
        const length = (track.end ?? track.duration) - track.start;
        actions.setAudio({ ...track, start, end: track.fit ? fittedEnd(start) : start + length });
        markCursor(time, true);
    }

    function setEnd(value) {
        const end = limit(Math.round(value), track.start + 1, trimLimit());
        const fit = !track.offset && end === track.start + timeline.total;
        actions.setAudio({ ...track, end, fit });
    }

    function finish(apply) {
        if (!gesture) return;
        const { kind, index, to, original, value } = gesture;
        gesture = null;
        insert.hidden = true;
        if (apply && kind === "reorder" && to !== index) actions.moveFrame(index, to, true);
        else if (apply && kind === "resize" && value !== original) actions.setDuration(value);
        else if (apply && kind === "row" && value !== original) setStart(value);
        else if (apply && kind === "trim" && value !== original) setEnd(value);
        else layout();
    }

    function bind(element, kind, index) {
        const listeners = {
            start: (event) => startGesture(event, kind, index),
            move: (event) => moveGesture(event.clientX),
            end: () => finish(true),
        };
        const target = interact(element);
        const autoScroll = { container: scroll, margin: 30, speed: 420 };
        if (kind === "resize") target.resizable({ edges: { right: "[data-resize-frame]" }, listeners, autoScroll });
        else target.draggable({ lockAxis: "x", listeners, autoScroll });
    }

    function adjustByKey(element, getValue, change) {
        element.addEventListener("keydown", (event) => {
            if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
            event.preventDefault();
            const delta = (event.key === "ArrowRight" ? 1 : -1) * (event.shiftKey ? second : 100);
            change(getValue() + delta);
        });
    }

    scroll.addEventListener("scroll", () => { if (gesture) moveGesture(gesture.clientX); else drawVisible(); });
    new ResizeObserver(drawVisible).observe(scroll);
    root.addEventListener("pointercancel", () => finish(false), true);
    root.closest("form").addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || !gesture) return;
        interact.stop();
        finish(false);
    });
    ruler.addEventListener("click", (event) => scrub(Math.round(point(event.clientX) - rowStart)));
    cursor.addEventListener("input", () => scrub(cursor.valueAsNumber));
    play.addEventListener("click", () => { if (clock) stop(); else start(); });
    restart.addEventListener("click", () => { markCursor(0, true); start(); });
    scale.addEventListener("change", () => { pixels = Number(scale.value); layout(); markCursor(time, true); });
    musicButton.addEventListener("click", chooseMusic);
    block.addEventListener("click", chooseMusic);
    addAudio.addEventListener("click", actions.pickAudio);
    bind(rowGrip, "row");
    bind(trimHandle, "trim");
    adjustByKey(rowGrip, () => track.start, setStart);
    adjustByKey(trimHandle, () => playbackClip.end ?? track.duration, setEnd);
    rowField.addEventListener("change", () => {
        if (Number.isFinite(rowField.valueAsNumber)) setStart(rowField.valueAsNumber * second - origin);
        else layout();
    });

    return {
        stop, select,
        cancel() {
            if (!gesture) return;
            finish(false);
            interact.stop();
        },
        refreshTrack(value) {
            stop();
            track = value;
            wave.update(track);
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
            wave.update(track);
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
