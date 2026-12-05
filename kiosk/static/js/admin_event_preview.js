const postPreview = document.querySelector("[data-admin-preview-modal]");
const postPreviewFrame = postPreview.querySelector("iframe");
let postPreviewUrl;

function selectPostPreview(screen) {
    const url = new URL(postPreviewUrl, location.href);
    url.pathname = url.pathname.replace(/\/(?:tv|kiosk)$/, "/" + screen);
    postPreview.dataset.screen = screen;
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
postPreview.addEventListener("close", () => {
    postPreviewFrame.removeAttribute("src");
    postPreview.classList.remove("publication-preview-expanded");
});
for (const button of document.querySelectorAll("[data-publication-preview]")) {
    button.addEventListener("click", () => showPostPreview(button.dataset.publicationPreview));
}
