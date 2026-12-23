function displayPages({ idle, boundary } = {}) {
    const root = document.documentElement;
    let active = document.querySelector("link[data-display-controls]");
    let candidate;
    let timer;
    let retryAfter = 0;
    let failedVersion;
    let lastInput = Date.now();

    function discard() {
        clearTimeout(timer);
        if (!candidate) return;
        candidate.link.remove();
        candidate = null;
    }

    function fail() {
        failedVersion = candidate.version;
        retryAfter = Date.now() + 60000;
        discard();
        window.dispatchEvent(new CustomEvent("display-pages-failed", { detail: { version: failedVersion } }));
    }

    function commit(atBoundary = false) {
        if (!candidate?.loaded || document.hidden) return;
        clearTimeout(timer);
        if (idle && (!idle() || Date.now() - lastInput < 4500)) {
            timer = setTimeout(() => commit(), 500);
            return;
        }
        if (!atBoundary && boundary && !boundary()) return;
        const { link, version } = candidate;
        const previous = active.sheet;
        const wasDisabled = previous?.disabled;
        try {
            link.sheet.media.mediaText = "all";
            if (previous) previous.disabled = true;
            if (getComputedStyle(root).getPropertyValue("--display-controls-ready").trim() !== "1" ||
                !document.querySelector(".tv-screen, [data-post-feed], [data-kiosk-home]")?.getClientRects().length) {
                throw new Error("Missing display");
            }
        } catch {
            if (previous) previous.disabled = wasDisabled;
            fail();
            return;
        }
        active.remove();
        active = link;
        root.dataset.webVersion = version;
        candidate = null;
        failedVersion = null;
    }

    if (idle) {
        for (const name of ["pointerdown", "pointermove", "pointerup", "keydown", "wheel", "input", "click"]) {
            window.addEventListener(name, () => { lastInput = Date.now(); }, { passive: true, capture: true });
        }
    }
    document.addEventListener("visibilitychange", () => commit());
    window.addEventListener("pageshow", () => commit());
    return {
        boundary: () => commit(true),
        changed(data) {
            const version = data.web_version;
            if (candidate && candidate.version !== version) discard();
            if (!active || typeof version !== "string" || !/^\d{1,6}\.\d{1,6}\.\d{1,6}-light\.\d{1,6}$/.test(version)
                || version === root.dataset.webVersion || version === candidate?.version
                || (version === failedVersion && Date.now() < retryAfter)) return false;
            return /^sha256-[A-Za-z0-9+/]{43}=$/.test(data.web_integrity);
        },
        prepare(data) {
            const version = data.web_version;
            const link = document.createElement("link");
            link.rel = "stylesheet";
            link.dataset.displayControls = "";
            link.media = "not all";
            link.integrity = data.web_integrity;
            link.href = "/web/" + version + "/static/css/display_controls.css";
            candidate = { link, version };
            link.onload = () => {
                if (candidate?.link !== link) return;
                clearTimeout(timer);
                candidate.loaded = true;
                commit();
            };
            link.onerror = () => { if (candidate?.link === link) fail(); };
            timer = setTimeout(fail, 10000);
            document.head.append(link);
        },
    };
}

function portableSettings(data) {
    const settings = data.settings;
    if (!settings) return;
    const screen = document.querySelector("[data-display-screen]");
    if (screen) screen.dataset.slideDuration = Number(settings.tv_slide_duration) * 1000;
    const title = document.querySelector(".tv-system-name, .kiosk-home .system-name");
    if (title) title.textContent = settings.site_title;
    const home = document.querySelector("[data-kiosk-home]");
    if (!home) return;
    const icon = home.querySelector(".system-icon-image");
    icon.alt = settings.site_title;
    if (settings.site_icon) icon.src = settings.site_icon;
    for (const [selector, key] of [[".label", "kiosk_label"], ["h1", "kiosk_heading"], [".kiosk-description", "kiosk_description"]]) {
        const node = home.querySelector(selector);
        node.dataset.fallback ??= node.textContent;
        node.textContent = settings[key] || node.dataset.fallback;
    }
}
