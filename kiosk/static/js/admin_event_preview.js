const adminPreviewForm = document.querySelector("[data-admin-preview-form]");
const adminPreviewModal = document.querySelector("[data-admin-preview-modal]");
const adminPreviewItems = document.querySelectorAll("[data-admin-preview]");
const adminPreviewField = document.querySelector("[data-event-preview-field='short_description']");
let previewStory;
let pendingAudioUrl;
let formPhotos = [];

function setAdminPreviewImage(media, url) {
    const placeholder = document.createElement("span");
    placeholder.className = "admin-event-preview__placeholder";
    placeholder.textContent = media.dataset.placeholder || media.dataset.imageArea;
    media.replaceChildren(placeholder);
    if (!url) return;
    const image = new Image();
    image.alt = "";
    image.onload = () => { placeholder.hidden = true; };
    image.onerror = () => { image.hidden = true; placeholder.hidden = false; };
    media.appendChild(image);
    image.src = url;
}

function previewPhoto(photo, tvMode) {
    return (tvMode ? photo.tvUrl : photo.kioskUrl) || photo.url;
}

function setAdminFormPreviewPhotos(photos) {
    formPhotos = photos;
    for (const item of adminPreviewItems) {
        const firstPhoto = photos[0];
        const url = firstPhoto && previewPhoto(firstPhoto, item.dataset.previewMode === "tv");
        item.dataset.previewImage = url || "";
        setAdminPreviewImage(item.querySelector("[data-admin-preview-media]"), url);
    }
}

function updateAdminFormPreviewText() {
    const text = adminPreviewField.value.trim() || adminPreviewForm.dataset.descriptionPlaceholder;
    for (const item of adminPreviewItems) {
        item.dataset.previewDescription = text;
        item.querySelector("[data-form-preview-description]").textContent = text;
    }
}

function closeAdminPreviewModal() {
    previewStory?.destroy();
    previewStory = null;
    if (pendingAudioUrl) {
        URL.revokeObjectURL(pendingAudioUrl);
        pendingAudioUrl = null;
    }
    adminPreviewModal.hidden = true;
}

function openAdminPreview(item) {
    const mode = item.dataset.previewMode;
    const card = adminPreviewModal.querySelector("[data-admin-preview-modal-card]");
    const media = adminPreviewModal.querySelector("[data-admin-preview-modal-image]");
    const tvMode = mode === "tv";
    const form = adminPreviewField?.form;
    const cover = item.dataset.previewImage;
    const additional = item.querySelector("template[data-preview-story]");
    let images = [cover, ...(additional ? Array.from(additional.content.children, (node) => node.dataset.url) : [])];
    let audio = item.dataset.previewAudio;
    if (form) {
        if (formPhotos.length) images = formPhotos.map((photo) => previewPhoto(photo, tvMode));
        if (form.elements.story_remove_audio?.checked) audio = "";
        const file = form.elements.story_audio.files[0];
        if (file) {
            pendingAudioUrl = URL.createObjectURL(file);
            audio = pendingAudioUrl;
        }
    }

    adminPreviewModal.querySelector("[data-admin-preview-modal-mode]").textContent = item.dataset.previewLabel;
    adminPreviewModal.querySelector("[data-admin-preview-modal-description]").textContent = item.dataset.previewDescription;
    card.classList.toggle("admin-event-preview-modal__card--tv", tvMode);
    card.classList.toggle("admin-event-preview-modal__card--kiosk", !tvMode);
    adminPreviewModal.hidden = false;
    if (cover && (images.length > 1 || audio)) {
        previewStory = mountStory(media, { images, audio }, media.dataset, { manual: !tvMode, onEnd: () => tvMode });
    } else {
        setAdminPreviewImage(media, cover);
    }
    adminPreviewModal.querySelector("[data-admin-preview-close]").focus();
}

for (const item of adminPreviewItems) {
    const button = item.querySelector("[data-admin-preview-open]");
    button.addEventListener("click", () => openAdminPreview(item));
}
if (adminPreviewField) {
    adminPreviewField.addEventListener("input", updateAdminFormPreviewText);
    const fallback = adminPreviewField.form.querySelector("[data-event-preview-field='image']");
    let fallbackUrl;
    fallback.addEventListener("change", () => {
        if (fallbackUrl) URL.revokeObjectURL(fallbackUrl);
        const file = fallback.files[0];
        fallbackUrl = file ? URL.createObjectURL(file) : "";
        setAdminFormPreviewPhotos(fallbackUrl ? [{ url: fallbackUrl }] : []);
    });
}
if (adminPreviewModal) {
    adminPreviewModal.querySelector("[data-admin-preview-close]").addEventListener("click", closeAdminPreviewModal);
    adminPreviewModal.addEventListener("click", (event) => {
        if (event.target === adminPreviewModal) closeAdminPreviewModal();
    });
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !adminPreviewModal.hidden) closeAdminPreviewModal();
    });
    window.addEventListener("pagehide", closeAdminPreviewModal);
}
