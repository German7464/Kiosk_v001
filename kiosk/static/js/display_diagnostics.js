function createDisplayDiagnostics(screen) {
    let view;
    let last;
    let pending;
    let sending = false;
    let timer;

    async function send(payload) {
        try {
            const response = await fetch("/api/display/diagnostics", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content,
                },
                body: JSON.stringify(payload),
                signal: AbortSignal.timeout(2500),
                keepalive: true,
            });
            return response.ok;
        } catch {
            return false;
        }
    }

    function schedule(delay = 500) {
        if (sending || timer || !pending) return;
        timer = window.setTimeout(async () => {
            timer = null;
            sending = true;
            const current = pending;
            pending = null;
            const sent = await send({ view: current });
            sending = false;
            if (!sent && !pending && current === view) pending = current;
            schedule(sent ? 500 : 5000);
        }, delay);
    }

    return {
        update(post, position, total, slide, slides) {
            const next = { screen, post, position, total };
            if (slide) Object.assign(next, { slide, slides });
            const key = JSON.stringify(next);
            if (key !== last) {
                last = key;
                pending = view = next;
                schedule();
            }
        },
        clear() {
            view = pending = last = null;
        },
        failure(error) {
            if (view) void send({ view, error });
        },
    };
}
