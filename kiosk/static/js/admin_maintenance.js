function adminWorkId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), (value) => value.toString(16).padStart(2, "0")).join("");
}

function setupAdminMaintenance(dialog) {
    const labels = JSON.parse(document.getElementById("admin-maintenance-labels").textContent);
    const title = dialog.querySelector("[data-update-title]");
    const detail = dialog.querySelector("[data-update-detail]");
    const progress = dialog.querySelector("[data-update-progress]");
    const continueButton = dialog.querySelector("[data-update-continue]");
    const exportButton = dialog.querySelector("[data-update-export]");
    const page = document.querySelector("main");
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const tab = adminWorkId();
    let editor;
    let operation;
    let build;
    let recovery;
    let localSaved = true;
    let completed = null;
    let action;
    let previousFocus;
    let waitingForConnection = false;
    let reloadRequired = false;
    let consecutiveFailures = 0;
    let interaction = false;
    for (const name of ["pointerdown", "keydown", "input", "wheel"]) {
        document.addEventListener(name, event => {
            if (event.isTrusted && !dialog.open && !document.hidden) interaction = true;
        }, { passive: true, capture: true });
    }
    const observedKey = "kiosk-update-observed";
    let seenOperation;
    try { seenOperation = sessionStorage.getItem(observedKey); } catch {}

    function show(message, explanation, waiting, done = null, disconnected = false) {
        waitingForConnection = disconnected;
        title.textContent = message;
        detail.textContent = explanation;
        progress.hidden = !waiting;
        continueButton.hidden = !done;
        exportButton.hidden = !editor?.hasWork();
        action = done;
        if (dialog.open) return;
        previousFocus = document.activeElement;
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        if (!disconnected) {
            for (const other of document.querySelectorAll("dialog[open]")) other.close();
        }
        page.inert = true;
        dialog.showModal();
        title.focus();
    }

    function unlock() {
        waitingForConnection = false;
        if (operation) {
            try { localStorage.setItem("kiosk-update-reviewed", operation); } catch {}
            try { sessionStorage.removeItem(observedKey); } catch {}
        }
        operation = null;
        seenOperation = null;
        page.inert = false;
        dialog.close();
        editor?.resume();
        if (previousFocus?.isConnected) previousFocus.focus();
    }

    function requestReload(message, reviewed = null) {
        if (reloadRequired) return;
        reloadRequired = true;
        show(message, localSaved ? "" : labels.retentionError, false, async () => {
            continueButton.disabled = true;
            try {
                if ((await editor?.freeze()) === false) return show(message, labels.retentionError, false);
                if (reviewed) {
                    try { localStorage.setItem("kiosk-update-reviewed", reviewed); } catch {}
                }
                location.reload();
            } catch {
                show(message, labels.retentionError, false);
            } finally {
                continueButton.disabled = false;
            }
        });
    }

    function begin(id) {
        if (operation === id) return;
        operation = id;
        try { sessionStorage.setItem(observedKey, id); } catch {}
        localSaved = true;
        const recover = editor?.freeze() ?? Promise.resolve(true);
        recovery = Promise.resolve(recover).catch(() => false).then((saved) => {
            if (operation === id) localSaved = saved;
            return saved;
        });
        show(labels.preparing, labels.draining, true);
    }

    async function acknowledge(id, saved) {
        return fetch(dialog.dataset.ack, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
            body: JSON.stringify({ id, editor: tab, saved }),
            signal: AbortSignal.timeout(1800),
        });
    }

    async function observe(result) {
        const identity = result.version + ":" + result.build;
        if (!result.ready) {
            build ??= identity;
            begin(result.id);
            if (editor && result.state === "preparing") {
                const saved = await recovery;
                if (operation === result.id) await acknowledge(result.id, saved);
            }
            show(labels.preparing, localSaved ? labels.draining : labels.retentionError, true);
            return;
        }
        const changed = Boolean((build && identity !== build) || result.protocol !== 1);
        if (!operation && dialog.open && !waitingForConnection) return;
        if (!operation && changed && (build || waitingForConnection)) {
            requestReload(labels.reload, result.id);
            return;
        }
        if (operation && result.id === operation) {
            if (completed === operation) return;
            await recovery;
            localSaved = (await editor?.reconcile()) !== false && localSaved;
            completed = operation;
            const message = result.state === "installed" ? labels.done
                : result.state === "cancelled" ? labels.cancelled : labels.rolledBack;
            show(message, !localSaved ? labels.retentionError : changed ? labels.reload : "", false,
                changed ? (localSaved ? () => {
                    try { localStorage.setItem("kiosk-update-reviewed", operation); } catch {}
                    location.reload();
                } : null) : unlock);
        } else if (!operation && result.id) {
            let reviewed;
            try { reviewed = localStorage.getItem("kiosk-update-reviewed"); } catch {}
            if (result.id !== reviewed && (seenOperation === result.id || result.state === "installed" || result.state === "restored")) {
                operation = completed = result.id;
                show(result.state === "installed" ? labels.done : result.state === "cancelled" ? labels.cancelled
                    : labels.rolledBack, "", false, unlock);
            }
        }
        if (waitingForConnection && !operation && result.ready === true) unlock();
        build = identity;
    }

    async function poll() {
        try {
            if (reloadRequired) return;
            const url = new URL(dialog.dataset.status, location.href);
            if (editor) url.searchParams.set("editor", tab);
            if (operation || seenOperation) url.searchParams.set("operation", operation || seenOperation);
            const headers = { Accept: "application/json" };
            if (interaction) headers["X-CSRF-Token"] = csrf;
            interaction = false;
            const response = await fetch(url, {
                cache: "no-store", headers, signal: AbortSignal.timeout(1800),
            });
            if (response.status === 401 || response.status === 403 || response.redirected) {
                requestReload(labels.signIn);
            } else {
                if (!response.ok) throw new Error();
                const result = await response.json();
                consecutiveFailures = 0;
                await observe(result);
            }
        } catch {
            if (++consecutiveFailures > 1 && completed !== operation) {
                if (operation) show(labels.preparing, localSaved ? labels.waiting : labels.retentionError, true);
            }
            if (!operation && consecutiveFailures > 1 && !dialog.open) show(labels.offline, labels.check, true, null, true);
        } finally {
            setTimeout(poll, 800);
        }
    }

    dialog.addEventListener("cancel", (event) => event.preventDefault());
    dialog.addEventListener("close", () => {
        if (page.inert && !dialog.open) {
            dialog.showModal();
            title.focus();
        }
    });
    dialog.addEventListener("keydown", (event) => {
        if (event.key === "Escape") event.preventDefault();
    }, true);
    document.addEventListener("submit", (event) => {
        if (dialog.open) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }, true);
    exportButton.addEventListener("click", () => editor?.exportWork());
    continueButton.addEventListener("click", () => action?.());
    setTimeout(poll, 0);
    return { attach(value) { editor = value; }, begin };
}

const maintenanceDialog = document.querySelector("[data-admin-maintenance]");
window.kioskMaintenance = maintenanceDialog ? setupAdminMaintenance(maintenanceDialog) : null;
