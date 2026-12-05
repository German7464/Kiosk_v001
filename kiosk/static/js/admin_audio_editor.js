function setupAudioEditor(root, labels, change, stopStory) {
    const trim = root.querySelector("[data-trim-controls]");
    const canvas = root.querySelector("canvas");
    const track = canvas.parentElement;
    const band = track.querySelector("[data-wave-selection]");
    const handles = Array.from(track.querySelectorAll("[data-wave-handle]"));
    const fields = [root.querySelector("[data-time-start]"), root.querySelector("[data-time-end]")];
    const offset = root.querySelector("[data-time-offset]");
    const loop = root.querySelector("[data-loop-audio]");
    const listen = root.querySelector("[data-listen]");
    const status = root.querySelector("[data-audio-status]");
    let sound;
    let audition;
    let range;
    let waveform;
    let analysis;
    let selection;
    let pointer;

    function stop() {
        if (!audition) return;
        range?.destroy();
        audition.pause();
        audition.removeAttribute("src");
        audition.load();
        audition = range = null;
        listen.textContent = labels.listen;
    }

    function paint(peaks) {
        const context = canvas.getContext("2d");
        context.clearRect(0, 0, canvas.width, canvas.height);
        if (!peaks) return;
        context.fillStyle = "#6baefa";
        for (const [index, peak] of peaks.entries()) {
            const height = Math.max(1, peak * canvas.height);
            const left = index * canvas.width / peaks.length;
            context.fillRect(left, (canvas.height - height) / 2, 2, height);
        }
    }

    async function readWaveform(track, signal) {
        const response = await fetch(track.url, { signal });
        if (!response.ok) throw new Error();
        const bytes = await response.arrayBuffer();
        const context = new OfflineAudioContext(1, 1, 8000);
        const peaks = Array(128).fill(0);
        const chunks = track.chunks?.length > 2 ? track.chunks : [[0, bytes.byteLength, 0]];
        for (const [start, end, time] of chunks) {
            signal.throwIfAborted();
            const audio = await context.decodeAudioData(bytes.slice(start, end));
            const channel = audio.getChannelData(0);
            for (let sample = 0; sample < channel.length; sample += 4) {
                const index = Math.min(127, Math.floor(128 * (time + 1000 * sample / audio.sampleRate) / track.duration));
                peaks[index] = Math.max(peaks[index], Math.abs(channel[sample]));
            }
        }
        return peaks;
    }

    function displaySelection() {
        if (!sound?.duration) return;
        const [start, end] = selection.map((time) => 100 * time / sound.duration);
        band.style.left = start + "%";
        band.style.width = (end - start) + "%";
        handles[0].style.left = start + "%";
        handles[1].style.left = end + "%";
        fields.forEach((field, index) => { field.value = selection[index] / 1000; });
    }

    function limit(index, value) {
        return index === 0 ? Math.max(0, Math.min(selection[1] - 1, value))
            : Math.min(sound.duration, Math.max(selection[0] + 1, value));
    }

    function saveRange() {
        stop();
        change({ ...sound, start: selection[0], end: selection[1], loop: loop.checked });
    }

    function position(event, index) {
        const bounds = track.getBoundingClientRect();
        const relative = (event.clientX - pointer.offset - bounds.left) / bounds.width;
        selection[index] = limit(index, Math.round(relative * sound.duration));
        displaySelection();
    }

    handles.forEach((handle, index) => {
        handle.addEventListener("pointerdown", (event) => {
            if (!sound?.duration || event.button !== 0 || !event.isPrimary) return;
            const bounds = track.getBoundingClientRect();
            pointer = { id: event.pointerId, before: [...selection],
                offset: event.clientX - (bounds.left + bounds.width * selection[index] / sound.duration) };
            handle.setPointerCapture(event.pointerId);
        });
        handle.addEventListener("pointermove", (event) => {
            if (pointer?.id === event.pointerId) position(event, index);
        });
        handle.addEventListener("pointerup", (event) => {
            if (pointer?.id !== event.pointerId) return;
            pointer = null;
            saveRange();
        });
        handle.addEventListener("lostpointercapture", () => {
            if (!pointer) return;
            selection = pointer.before;
            pointer = null;
            displaySelection();
        });
        handle.addEventListener("keydown", (event) => {
            if (!sound?.duration || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
            event.preventDefault();
            selection[index] = limit(index, selection[index] + (event.key === "ArrowRight" ? 1 : -1) * (event.shiftKey ? 1000 : 100));
            displaySelection();
            saveRange();
        });
    });
    fields.forEach((field, index) => field.addEventListener("change", () => {
        if (Number.isFinite(field.valueAsNumber)) {
            selection[index] = limit(index, Math.round(field.valueAsNumber * 1000));
            saveRange();
        }
        displaySelection();
    }));
    loop.addEventListener("change", saveRange);
    offset.addEventListener("change", () => {
        if (!sound) return;
        const value = Number.isFinite(offset.valueAsNumber)
            ? Math.max(0, Math.min(1200000, Math.round(offset.valueAsNumber * 1000))) : sound.offset;
        stop();
        change({ ...sound, offset: value });
    });
    listen.addEventListener("click", () => {
        if (audition && !audition.paused) { stop(); return; }
        stopStory();
        stop();
        status.textContent = "";
        const current = new Audio(sound.url);
        audition = current;
        if (sound.duration) {
            range = createStoryAudioRange(current, { start: selection[0], end: selection[1], loop: false });
        }
        current.addEventListener("pause", () => {
            if (audition === current) listen.textContent = labels.listen;
        });
        current.addEventListener("error", () => {
            if (audition === current) status.textContent = labels.unavailable;
        });
        listen.textContent = labels.stop;
        current.play().catch(() => {
            if (audition === current) { stop(); status.textContent = labels.unavailable; }
        });
    });

    return {
        stop,
        update(audio) {
            const changed = sound?.source !== audio?.source;
            if (changed) {
                stop();
                analysis?.abort();
                analysis = null;
                waveform = null;
                paint(null);
            }
            sound = audio;
            trim.hidden = !audio;
            root.querySelector("[data-remove-audio]").hidden = !audio;
            root.querySelector("[data-pick-audio]").textContent = audio ? labels.replacedAudio : labels.addAudio;
            if (!audio) return;
            selection = [audio.start, audio.end ?? audio.duration];
            offset.value = audio.offset / 1000;
            loop.checked = audio.loop;
            for (const element of [...fields, ...handles, loop]) element.disabled = !audio.duration;
            status.textContent = audio.duration ? "" : labels.unknown;
            displaySelection();
            if (!root.hidden && audio.duration && !waveform && !analysis) {
                const controller = new AbortController();
                analysis = controller;
                readWaveform(audio, controller.signal).then((peaks) => {
                    if (controller.signal.aborted) return;
                    waveform = peaks;
                    paint(waveform);
                }).catch(() => {
                    if (!controller.signal.aborted) status.textContent = labels.unavailable;
                }).finally(() => { if (analysis === controller) analysis = null; });
            }
        },
    };
}
