function setupAudioWaveform(canvas, changed) {
    let source;
    let peaks;
    let pending;
    let view;
    let status = "";

    async function readWaveform(track, signal) {
        const response = await fetch(track.url, { signal });
        if (!response.ok) throw new Error();
        const bytes = await response.arrayBuffer();
        const context = new OfflineAudioContext(1, 1, 8000);
        const peaks = new Float32Array(Math.min(250000, Math.ceil(track.duration / 24)));
        const chunks = track.chunks?.length > 2 ? track.chunks : [[0, bytes.byteLength, 0]];
        for (const [start, end, time] of chunks) {
            signal.throwIfAborted();
            const audio = await context.decodeAudioData(bytes.slice(start, end));
            const channel = audio.getChannelData(0);
            for (let sample = 0; sample < channel.length; sample += 4) {
                const index = Math.min(peaks.length - 1, Math.floor(peaks.length * (time + 1000 * sample / audio.sampleRate) / track.duration));
                peaks[index] = Math.max(peaks[index], Math.abs(channel[sample]));
            }
        }
        return peaks;
    }

    function draw(left, width, scale, origin) {
        view = [left, width, scale, origin];
        const density = Math.min(2, window.devicePixelRatio || 1);
        const height = canvas.clientHeight;
        canvas.style.left = `${left}px`;
        canvas.style.width = `${width}px`;
        canvas.width = width * density;
        canvas.height = height * density;
        if (!peaks || !height || !width) return;
        const context = canvas.getContext("2d");
        context.scale(density, density);
        context.fillStyle = "#436ba0";
        for (let x = 0; x < width; x += 3) {
            const from = (left + x) / scale + origin;
            const to = from + 3 / scale;
            if (to <= 0 || from >= source.duration) continue;
            const first = Math.max(0, Math.floor(from * peaks.length / source.duration));
            const last = Math.min(peaks.length, Math.ceil(to * peaks.length / source.duration));
            let peak = 0;
            for (let index = first; index < last; index++) peak = Math.max(peak, peaks[index]);
            const bar = Math.max(1, peak * (height - 8));
            context.fillRect(x, (height - bar) / 2, 2, bar);
        }
    }

    return {
        draw,
        status: () => status,
        update(track) {
            if (track?.url === source?.url) return;
            pending?.abort();
            source = track;
            peaks = null;
            status = track ? track.duration ? "loading" : "failed" : "";
            if (!track?.duration) return;
            const controller = new AbortController();
            pending = controller;
            readWaveform(track, controller.signal).then((result) => {
                if (controller.signal.aborted) return;
                peaks = result;
                status = "";
                if (view) draw(...view);
                changed();
            }).catch(() => {
                if (controller.signal.aborted) return;
                status = "failed";
                changed();
            });
        },
    };
}
