function setupLocalExit() {
    const localExit = document.querySelector("[data-local-exit]");
    if (localExit) {
        const error = document.querySelector("[data-local-exit-error]");
        localExit.addEventListener("click", async () => {
            localExit.disabled = true;
            error.hidden = true;
            try {
                const result = await fetch("/api/local-exit", {
                    method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
                    body: "{}", signal: AbortSignal.timeout(4000),
                });
                error.hidden = result.status === 202;
            } catch {
                error.hidden = false;
            } finally {
                window.setTimeout(() => { localExit.disabled = false; }, 3000);
            }
        });
    }
    return data => {
        if (localExit) localExit.hidden = data.local_exit !== true;
    };
}

function watchDisplay(settings, { apply, snapshot = false, initialVersion = null, onError = () => {}, onFailure = () => {},
    onSuccess = () => {}, pages = null, playback = null, onLocalCapabilities = null }) {
    if (!onLocalCapabilities && document.documentElement?.hasAttribute?.("data-portable-display")
            && settings.displayScreen === "kiosk" && document.querySelector) onLocalCapabilities = setupLocalExit();
    let localGeneration;
    let nativeReport = false;
    let sending = false;
    let lastReport = "";
    let sentAt = 0;
    let reportTimer;

    function awaitPresentation() {
        if (nativeReport) window.screenAxisDisplayReport = null;
        lastReport = "";
        window.clearTimeout(reportTimer);
        reportTimer = window.setTimeout(report, 500);
    }

    function report() {
        window.clearTimeout(reportTimer);
        if (!playback || !saved || !localGeneration || sending || stopped || document.hidden) return;
        const current = playback();
        if (!current || current.revision !== localRevision) return awaitPresentation();
        const generation = localGeneration;
        const pages = document.documentElement.dataset.webVersion;
        const body = JSON.stringify({ generation, revision: localRevision, pages, post: current.post });
        if (body === lastReport && Date.now() - sentAt < 15000) return;
        sending = true;
        window.requestAnimationFrame(() => window.requestAnimationFrame(async () => {
            try {
                if (stopped || document.hidden) return;
                const visible = playback();
                if (!visible || visible.revision !== current.revision || visible.post !== current.post
                        || visible.image !== current.image || current.revision !== localRevision
                        || generation !== localGeneration || pages !== document.documentElement.dataset.webVersion) {
                    return awaitPresentation();
                }
                if (nativeReport) {
                    window.screenAxisDisplayReport = body;
                    lastReport = body;
                    sentAt = Date.now();
                    return;
                }
                const result = await fetch("/api/local-applied", { method: "POST", cache: "no-store",
                    headers: { "Content-Type": "application/json" }, body, signal: AbortSignal.timeout(4000) });
                if (result.status === 410) disconnect();
                if (result.ok) {
                    lastReport = body;
                    sentAt = Date.now();
                }
            } catch {
                lastReport = "";
            } finally { sending = false; }
        }));
    }
    const interval = Number(settings.versionPollInterval);
    const maxDelay = Number(settings.updateDelayMax);
    let version = initialVersion;
    let localRevision;
    const saved = document.documentElement?.hasAttribute?.("data-portable-display");
    let changes;
    let timer;
    let running = false;
    let pending = false;
    let stopped = false;

    function disconnect() {
        if (stopped) return;
        stopped = true;
        if (nativeReport) window.screenAxisDisplayReport = null;
        changes?.close();
        window.clearTimeout(timer);
        window.clearTimeout(reportTimer);
        for (const media of document.querySelectorAll("audio, video")) media.pause();
        document.body.replaceChildren();
        window.location.replace("/disconnected");
    }

    function listen(data) {
        if (!saved || stopped || changes || !data.local_events || !window.EventSource) return;
        changes = new window.EventSource("/api/local-events");
        changes.addEventListener("revoked", disconnect);
        changes.addEventListener("changed", () => {
            if (stopped) return;
            if (running) {
                pending = true;
            } else {
                window.clearTimeout(timer);
                poll();
            }
        });
    }

    async function read(url) {
        const request = new AbortController();
        const timeout = window.setTimeout(() => request.abort(), 5000);
        try {
            const response = await fetch(url, { cache: "no-store", signal: request.signal });
            if (saved && response.status === 410) disconnect();
            if (!response.ok) {
                throw new Error("Display request failed");
            }
            const data = await response.json();
            if (!data || !Number.isSafeInteger(data.content_version) || data.content_version < 1) {
                throw new Error("Invalid display version");
            }
            if (stopped) throw new Error("Inactive display");
            if (saved) onLocalCapabilities?.(data);
            listen(data);
            return data;
        } finally {
            window.clearTimeout(timeout);
        }
    }

    async function poll() {
        if (stopped || running) return;
        running = true;
        pending = false;
        try {
            const next = version === null && snapshot ? null : await read("/api/version");
            const webChanged = next && pages?.changed(next);
            const unchanged = next && next.content_version === version && (!saved || localRevision === next.local_revision);
            if (unchanged && (next.local_events || nativeReport)) localGeneration = next.local_generation;
            if (unchanged && !webChanged) {
                onSuccess();
                return;
            }
            if (version !== null && !next?.local_events) {
                const delay = Math.floor(Math.random() * (maxDelay + 1));
                if (delay > 0) {
                    await new Promise(resolve => window.setTimeout(resolve, delay));
                }
            }
            if (stopped) return;
            if (webChanged) pages.prepare(next);
            if (unchanged) {
                onSuccess();
                return;
            }
            const screen = settings.displayScreen;
            const endpoint = saved ? "/api/saved-display" : "/api/display";
            const data = snapshot ? await read(screen ? endpoint + "?screen=" + screen : endpoint) : next;
            if (snapshot && (!Array.isArray(data.events) || !Array.isArray(data.tags))) {
                throw new Error("Invalid display snapshot");
            }
            if (data.content_version !== version || (saved && localRevision !== data.local_revision)) {
                if (data.appearance) applyAppearance(data.appearance);
                if (saved) portableSettings(data);
                await apply(data);
                version = data.content_version;
                localRevision = data.local_revision;
                nativeReport = data.local_report === true;
                if (data.local_events || nativeReport) localGeneration = data.local_generation;
            }
            if (!stopped) onSuccess();
        } catch (_error) {
            if (stopped) return;
            onFailure();
            if (version === null) {
                onError();
            }
        } finally {
            running = false;
            report();
            if (!stopped) timer = window.setTimeout(poll, pending ? 0 : interval);
        }
    }

    if (saved && playback) {
        document.addEventListener?.("visibilitychange", () => {
            if (document.hidden) {
                if (nativeReport) window.screenAxisDisplayReport = null;
                lastReport = "";
            } else if (!stopped) {
                report();
            }
        });
    }
    poll();
}
