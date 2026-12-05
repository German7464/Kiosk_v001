function watchDisplay(settings, { apply, snapshot = false, initialVersion = null, onError = () => {}, onFailure = () => {},
    onSuccess = () => {} }) {
    const interval = Number(settings.versionPollInterval);
    const maxDelay = Number(settings.updateDelayMax);
    let version = initialVersion;

    async function read(url) {
        const request = new AbortController();
        const timeout = window.setTimeout(() => request.abort(), 5000);
        try {
            const response = await fetch(url, { cache: "no-store", signal: request.signal });
            if (!response.ok) {
                throw new Error("Display request failed");
            }
            const data = await response.json();
            if (!data || !Number.isSafeInteger(data.content_version) || data.content_version < 1) {
                throw new Error("Invalid display version");
            }
            return data;
        } finally {
            window.clearTimeout(timeout);
        }
    }

    async function poll() {
        try {
            const next = version === null && snapshot ? null : await read("/api/version");
            if (next && next.content_version === version) {
                onSuccess();
                return;
            }
            if (version !== null) {
                const delay = Math.floor(Math.random() * (maxDelay + 1));
                if (delay > 0) {
                    await new Promise(resolve => window.setTimeout(resolve, delay));
                }
            }
            const screen = settings.displayScreen;
            const data = snapshot ? await read(screen ? `/api/display?screen=${screen}` : "/api/display") : next;
            if (snapshot && (!Array.isArray(data.events) || !Array.isArray(data.tags))) {
                throw new Error("Invalid display snapshot");
            }
            if (data.content_version !== version) {
                if (data.appearance) applyAppearance(data.appearance);
                await apply(data);
                version = data.content_version;
            }
            onSuccess();
        } catch (_error) {
            onFailure();
            if (version === null) {
                onError();
            }
        } finally {
            window.setTimeout(poll, interval);
        }
    }

    poll();
}
