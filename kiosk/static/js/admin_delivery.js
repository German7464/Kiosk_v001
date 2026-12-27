(() => {
    const note = document.querySelector("[data-delivery-read]");
    if (!note) return;
    const count = document.querySelector("[data-delivery-count]");
    const { deliveryRead, version, progress, changed, signIn, offline } = note.dataset;
    const waiting = note.textContent;
    const selected = Number(note.dataset.selected);
    let applied = Number(note.dataset.applied);
    let delay = 4000;
    let timer, pending, ended = false;
    const started = Date.now();

    function describe(message) {
        if (note.textContent !== message) note.textContent = message;
        note.hidden = !message;
    }

    function outdated(message = changed) {
        ended = true;
        document.querySelector("[data-publication-status]").textContent = message;
        document.querySelector("[data-story-editor]").dispatchEvent(new Event("delivery-changed"));
    }

    function schedule(milliseconds) {
        clearTimeout(timer);
        if (!ended && !document.hidden && !pending) timer = setTimeout(refresh, milliseconds);
    }

    async function refresh() {
        if (ended || document.hidden || pending) return;
        const request = new AbortController();
        const cutoff = setTimeout(() => request.abort(), 9000);
        pending = request;
        try {
            const response = await fetch(deliveryRead, {
                cache: "no-store", mode: "same-origin", redirect: "error", signal: request.signal,
                headers: { Accept: "application/json" },
            });
            if (pending !== request) return;
            if ([401, 403].includes(response.status)) return outdated(signIn);
            if ([404, 409].includes(response.status)) return outdated();
            if (!response.ok) throw new Error();
            const next = await response.json();
            if (pending !== request) return;
            if (next.version !== Number(version) || next.selected !== selected ||
                !Number.isInteger(next.applied) || next.applied > selected || next.applied < applied) return outdated();
            if (next.applied !== applied) {
                applied = next.applied;
                count.textContent = progress.replace("{applied}", applied).replace("{selected}", selected);
            }
            ended = applied === selected;
            describe(!ended && Date.now() - started > 90000 ? waiting : "");
        } catch {
            if (pending === request) describe(offline);
        } finally {
            clearTimeout(cutoff);
            if (pending === request) {
                pending = null;
                delay = Math.min(delay + 2000, 30000);
                schedule(delay);
            }
        }
    }

    function pause() {
        clearTimeout(timer);
        pending?.abort();
        pending = null;
    }

    document.addEventListener("visibilitychange", () => document.hidden ? pause() : schedule(250));
    window.addEventListener("pagehide", pause);
    window.addEventListener("pageshow", event => { if (event.persisted) schedule(250); });
    schedule(delay);
})();
