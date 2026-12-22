const kioskHome = document.querySelector("[data-kiosk-home]");
const savedHome = document.documentElement?.hasAttribute?.("data-portable-display");
watchDisplay(kioskHome.dataset, {
    pages: typeof displayPages === "function" ? displayPages({ idle: () => !kioskHome.querySelector("dialog[open]") }) : null,
    initialVersion: savedHome ? null : Number(kioskHome.dataset.contentVersion),
    snapshot: Boolean(savedHome),
    apply() {
        if (!savedHome) window.location.reload();
    },
});
