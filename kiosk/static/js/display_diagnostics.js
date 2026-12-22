function createDisplayDiagnostics(screen) {
    if (document.documentElement?.hasAttribute?.("data-public-display")) {
        return { update() {}, clear() {}, failure() {}, pollFailed() {}, pollSucceeded() {} };
    }
    const prefix = "kiosk:diagnostics:" + screen;
    const limit = 48;
    const identifier = /^[0-9a-f]{32}$/;
    const eventCodes = new Set(["image_failed", "audio_failed", "update_failed", "connection_lost", "connection_restored"]);
    const createId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
    let device = createId();
    let queue = [];
    let outage = null;
    let failureCount = 0;
    let view = null;
    let dirty = true;
    let timer;
    let sending = false;
    let csrf = document.querySelector('meta[name="csrf-token"]')?.content;

    try {
        const saved = localStorage.getItem(prefix + ":id");
        if (identifier.test(saved)) device = saved;
        else localStorage.setItem(prefix + ":id", device);
        const previous = JSON.parse(localStorage.getItem(prefix + ":pending"));
        queue = (previous?.queue || []).filter(event => event && eventCodes.has(event.error)).slice(-limit);
        if (identifier.test(previous?.outage)) outage = previous.outage;
    } catch {}

    function save() {
        try {
            localStorage.setItem(prefix + ":pending", JSON.stringify({ queue, outage }));
        } catch {}
    }

    async function send(payload) {
        const request = new AbortController();
        const timeout = window.setTimeout(() => request.abort(), 2500);
        try {
            const response = await fetch("/api/display/diagnostics", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf || "" },
                body: JSON.stringify({ device, screen, ...payload }),
                signal: request.signal,
            });
            if (response.status === 403) {
                const session = await fetch("/api/display/diagnostics", { cache: "no-store", signal: request.signal });
                if (session.ok) csrf = (await session.json()).csrf_token;
            }
            if (response.ok || [400, 413, 422].includes(response.status)) return 0;
            if (response.status === 429) return Math.max(5000, Number(response.headers.get("Retry-After")) * 1000 || 0);
        } catch {
            return 5000;
        } finally {
            window.clearTimeout(timeout);
        }
        return 5000;
    }

    function schedule(delay = 500) {
        if (sending || timer || (!queue.length && !dirty)) return;
        timer = window.setTimeout(async () => {
            timer = null;
            sending = true;
            const event = queue[0];
            const state = view;
            const retry = await send(event || { view: state });
            if (!retry) {
                if (event) {
                    queue = queue.filter(item => item.event_id !== event.event_id);
                    save();
                } else if (view === state) dirty = false;
            }
            sending = false;
            schedule(retry || 500);
        }, delay);
    }

    function failure(error, operation) {
        if (!eventCodes.has(error)) return;
        if (queue.length >= limit) {
            const minor = queue.findIndex(event => event.error === "update_failed");
            queue.splice(minor < 0 ? 0 : minor, 1);
        }
        const event = { view, error, event_id: createId(), time: new Date().toISOString().replace("Z", "+00:00") };
        if (operation) event.operation = operation;
        queue.push(event);
        save();
        schedule();
    }

    window.setInterval(() => {
        dirty = true;
        schedule();
    }, 30000);
    schedule();

    return {
        update(post, position, total, slide, slides) {
            const next = { screen, post, position, total };
            if (slide) Object.assign(next, { slide, slides });
            if (JSON.stringify(next) !== JSON.stringify(view)) {
                view = next;
                dirty = true;
                schedule();
            }
        },
        clear() {
            if (view) {
                view = null;
                dirty = true;
                schedule();
            }
        },
        failure,
        pollFailed() {
            failure("update_failed");
            failureCount += 1;
            if (failureCount >= 3 && !outage) {
                outage = createId();
                failure("connection_lost", outage);
            }
        },
        pollSucceeded() {
            failureCount = 0;
            if (outage) {
                const operation = outage;
                outage = null;
                failure("connection_restored", operation);
            }
        },
    };
}
