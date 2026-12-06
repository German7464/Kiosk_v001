const postPreview = document.querySelector("[data-admin-preview-modal]");
const postPreviewFrame = postPreview.querySelector("iframe");
const postPreviewStatus = postPreview.querySelector("[data-preview-status]");
let postPreviewUrl;

function selectPostPreview(screen) {
    const url = new URL(postPreviewUrl, location.href);
    url.pathname = url.pathname.replace(/\/(?:tv|kiosk)$/, "/" + screen);
    postPreview.dataset.screen = screen;
    postPreviewFrame.setAttribute("aria-busy", "true");
    postPreviewStatus.textContent = postPreviewStatus.dataset.loading;
    postPreviewFrame.src = url.href;
    for (const button of postPreview.querySelectorAll("[data-preview-screen]")) {
        button.setAttribute("aria-pressed", String(button.dataset.previewScreen === screen));
    }
}

function showPostPreview(url) {
    postPreviewUrl = url;
    if (!postPreview.open) postPreview.showModal();
    selectPostPreview("kiosk");
}

for (const button of postPreview.querySelectorAll("[data-preview-screen]")) {
    button.addEventListener("click", () => selectPostPreview(button.dataset.previewScreen));
}
postPreview.querySelector("[data-preview-expand]").addEventListener("click", async () => {
    try {
        if (document.fullscreenElement === postPreview) await document.exitFullscreen();
        else await postPreview.requestFullscreen();
    } catch {
        postPreview.classList.toggle("publication-preview-expanded");
    }
});
postPreview.querySelector("[data-preview-sound]").addEventListener("click", () => {
    postPreviewFrame.contentWindow?.dispatchEvent(new Event("kiosk-preview-sound"));
});
function finishPostPreview(message = "") {
    postPreviewFrame.removeAttribute("aria-busy");
    postPreviewStatus.textContent = message;
}

postPreviewFrame.addEventListener("load", () => {
    if (!postPreview.open || !postPreviewFrame.hasAttribute("src")) return;
    const document = postPreviewFrame.contentDocument;
    if (document?.URL === "about:blank") return;
    finishPostPreview(document ? "" : postPreviewStatus.dataset.failed);
});
postPreview.addEventListener("close", () => {
    if (postPreview.open) return;
    finishPostPreview();
    postPreviewFrame.removeAttribute("src");
    postPreview.classList.remove("publication-preview-expanded");
});
for (const button of document.querySelectorAll("[data-publication-preview]")) {
    button.addEventListener("click", () => showPostPreview(button.dataset.publicationPreview));
}
