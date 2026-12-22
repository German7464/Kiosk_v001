const kioskHome = document.querySelector("[data-kiosk-home]");
const savedHome = document.documentElement?.hasAttribute?.("data-portable-display");
const localExit = savedHome && kioskHome.querySelector("[data-local-exit]");
if (localExit) {
    const error = kioskHome.querySelector("[data-local-exit-error]");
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
let homeRevision;
watchDisplay(kioskHome.dataset, {
    pages: typeof displayPages === "function" ? displayPages({ idle: () => !kioskHome.querySelector("dialog[open]") }) : null,
    initialVersion: savedHome ? null : Number(kioskHome.dataset.contentVersion),
    snapshot: Boolean(savedHome),
    onLocalCapabilities(data) {
        if (localExit) localExit.hidden = data.local_exit !== true;
    },
    playback: () => ({ revision: homeRevision, post: null }),
    apply(data) {
        homeRevision = data.local_revision;
        if (!savedHome) window.location.reload();
    },
});
