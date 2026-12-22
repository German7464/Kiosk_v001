const kioskHome = document.querySelector("[data-kiosk-home]");
const savedHome = document.documentElement?.hasAttribute?.("data-portable-display");
let homeRevision;
watchDisplay(kioskHome.dataset, {
    pages: typeof displayPages === "function" ? displayPages({ idle: () => !kioskHome.querySelector("dialog[open]") }) : null,
    initialVersion: savedHome ? null : Number(kioskHome.dataset.contentVersion),
    snapshot: Boolean(savedHome),
    playback: () => ({ revision: homeRevision, post: null }),
    apply(data) {
        homeRevision = data.local_revision;
        if (!savedHome) window.location.reload();
    },
});
