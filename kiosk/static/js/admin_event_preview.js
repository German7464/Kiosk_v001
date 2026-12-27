const postPreview = document.querySelector("[data-admin-preview-modal]");
const postPreviewFrame = postPreview.querySelector("iframe");
const postPreviewStatus = postPreview.querySelector("[data-preview-status]");
const postPreviewSound = postPreview.querySelector("[data-preview-sound]");
const postPreviewExpand = postPreview.querySelector("[data-preview-expand]");
let postPreviewUrl;

function selectPostPreview(screen) {
    const url = new URL(postPreviewUrl, location.href);
    url.pathname = url.pathname.replace(/\/(?:tv|kiosk)$/, "/" + screen);
    postPreview.dataset.screen = screen;
    postPreviewSound.hidden = true;
    postPreviewFrame.setAttribute("aria-busy", "true");
    postPreviewStatus.textContent = postPreviewStatus.dataset.loading;
    postPreviewFrame.src = url.href;
    for (const button of postPreview.querySelectorAll("[data-preview-screen]")) {
        button.setAttribute("aria-pressed", String(button.dataset.previewScreen === screen));
    }
}

function showPostPreview(url, mode) {
    postPreviewUrl = url;
    if (!postPreview.open) postPreview.showModal();
    selectPostPreview(mode === "tv" ? "tv" : "kiosk");
}

for (const button of postPreview.querySelectorAll("[data-preview-screen]")) {
    button.addEventListener("click", () => selectPostPreview(button.dataset.previewScreen));
}
function updatePreviewSize() {
    const expanded = document.fullscreenElement === postPreview || postPreview.classList.contains("publication-preview-expanded");
    postPreviewExpand.textContent = expanded ? postPreviewExpand.dataset.collapse : postPreviewExpand.dataset.expand;
}

document.addEventListener("fullscreenchange", updatePreviewSize);
postPreviewExpand.addEventListener("click", async () => {
    if (postPreviewExpand.disabled) return;
    postPreviewExpand.disabled = true;
    try {
        if (document.fullscreenElement === postPreview) await document.exitFullscreen();
        else if (postPreview.classList.contains("publication-preview-expanded")) postPreview.classList.remove("publication-preview-expanded");
        else await postPreview.requestFullscreen();
    } catch {
        if (postPreview.open && document.fullscreenElement !== postPreview) {
            postPreview.classList.toggle("publication-preview-expanded", true);
        }
    } finally {
        postPreviewExpand.disabled = false;
        updatePreviewSize();
    }
});
postPreviewSound.addEventListener("click", () => {
    const muted = postPreviewSound.dataset.state === "enabled";
    postPreviewFrame.contentWindow?.dispatchEvent(new CustomEvent("kiosk-preview-sound", { detail: { muted } }));
});
function finishPostPreview(message = "") {
    postPreviewFrame.removeAttribute("aria-busy");
    postPreviewStatus.textContent = message;
}

postPreviewFrame.addEventListener("load", () => {
    if (!postPreview.open || !postPreviewFrame.hasAttribute("src")) return;
    const page = postPreviewFrame.contentDocument;
    if (page?.URL === "about:blank") return;
    try {
        const snapshot = page.querySelector("[data-preview-snapshot]").dataset.previewSnapshot;
        const [post] = JSON.parse(snapshot).events;
        postPreviewSound.hidden = !post.story_audio;
        finishPostPreview();
        if (post.story_audio) {
            const updateSound = () => {
                if (!postPreview.open || page !== postPreviewFrame.contentDocument || postPreviewSound.hidden) return;
                const state = page.documentElement.dataset.previewSound || "muted";
                const labels = postPreviewSound.dataset;
                labels.state = state;
                postPreviewSound.disabled = state === "failed";
                postPreviewSound.textContent = state === "failed" ? labels.failed : state === "enabled" ? labels.mute : labels.enable;
                postPreviewStatus.textContent = state === "blocked" ? labels.failed : "";
            };
            page.addEventListener("kiosk-preview-audio", updateSound);
            updateSound();
        }
    } catch {
        postPreviewSound.hidden = true;
        finishPostPreview(postPreviewStatus.dataset.failed);
    }
});
postPreview.addEventListener("close", () => {
    if (postPreview.open) return;
    finishPostPreview();
    postPreviewFrame.removeAttribute("src");
    postPreview.classList.remove("publication-preview-expanded");
    updatePreviewSize();
});
for (const button of document.querySelectorAll("[data-publication-preview]")) {
    button.addEventListener("click", () => showPostPreview(button.dataset.publicationPreview, button.dataset.previewMode));
}
