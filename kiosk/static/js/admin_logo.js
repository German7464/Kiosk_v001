const logoSettings = document.querySelector("[data-logo-settings]");
const logoDialog = document.querySelector("[data-logo-dialog]");
const logoInput = logoSettings.querySelector('input[type="file"]');
const logoCrop = logoSettings.querySelector('[name="site_icon_crop"]');
const logoPreview = logoSettings.querySelector("[data-logo-preview]");
const logoEdit = logoSettings.querySelector("[data-logo-edit]");
const logoError = logoSettings.querySelector("[data-logo-error]");
const saveSettings = document.querySelector("[data-logo-form] button[type=submit]");
const settingsResult = document.querySelector("[data-settings-result]");
if (settingsResult) {
    settingsResult.focus({ preventScroll: true });
    settingsResult.scrollIntoView({ block: "center" });
}
const fullLogo = [0, 0, 1000, 1000];
const savedSelection = JSON.parse(logoSettings.dataset.selection || "null");
let selected = {
    file: null, url: logoSettings.dataset.source,
    crop: savedSelection ? savedSelection.map(part => Math.round(part * 1000)) : fullLogo,
};
let tentativeUrl;
let loadSequence = 0;

const openLogoCrop = setupFrameCrop(logoDialog, {
    loading: logoDialog.dataset.loading, missing_media: logoDialog.dataset.error,
}, (candidate, transform, preview) => {
    if (selected.file && selected.url !== candidate.url) URL.revokeObjectURL(selected.url);
    selected = { ...candidate, crop: transform.crop };
    tentativeUrl = null;
    logoCrop.value = JSON.stringify(transform.crop);
    logoPreview.src = preview;
    logoEdit.hidden = false;
}, { transparent: true });

function restoreFile() {
    const transfer = new DataTransfer();
    if (selected.file) transfer.items.add(selected.file);
    logoInput.files = transfer.files;
}

async function orientedLogo(file) {
    if (file.size > Number(logoSettings.dataset.maxBytes)) throw new Error("Image exceeds the upload limit");
    const image = await createImageBitmap(file);
    try {
        if (image.width * image.height > Number(logoSettings.dataset.maxPixels)) throw new Error("Image exceeds the pixel limit");
        const canvas = document.createElement("canvas");
        const scale = Math.min(1, 1800 / Math.max(image.width, image.height));
        canvas.width = Math.max(1, Math.round(image.width * scale));
        canvas.height = Math.max(1, Math.round(image.height * scale));
        canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
        return new Promise((resolve, reject) => canvas.toBlob(blob => {
            if (blob) resolve(URL.createObjectURL(blob));
            else reject(new Error("Cannot prepare the logo preview"));
        }));
    } finally {
        image.close();
    }
}

function showCrop(candidate) {
    logoError.hidden = true;
    logoInput.removeAttribute("aria-invalid");
    logoDialog.returnValue = "";
    openLogoCrop({ source: candidate, url: candidate.url, crop: candidate.crop, rotation: 0 });
}

logoEdit.hidden = !selected.url;
logoEdit.addEventListener("click", () => showCrop(selected));
logoDialog.querySelector("[data-crop-cancel]").addEventListener("click", () => logoDialog.close());
logoDialog.addEventListener("close", () => {
    if (tentativeUrl) {
        URL.revokeObjectURL(tentativeUrl);
        tentativeUrl = null;
        restoreFile();
    }
});

logoInput.addEventListener("change", async () => {
    const sequence = ++loadSequence;
    const file = logoInput.files[0];
    restoreFile();
    if (!file) return;
    logoError.hidden = true;
    logoInput.removeAttribute("aria-invalid");
    logoEdit.disabled = saveSettings.disabled = true;
    try {
        const url = await orientedLogo(file);
        if (sequence !== loadSequence) {
            URL.revokeObjectURL(url);
            return;
        }
        tentativeUrl = url;
        const transfer = new DataTransfer();
        transfer.items.add(file);
        logoInput.files = transfer.files;
        showCrop({ file, url, crop: fullLogo });
    } catch {
        if (sequence !== loadSequence) return;
        restoreFile();
        logoError.textContent = logoSettings.dataset.invalid;
        logoError.hidden = false;
        logoInput.setAttribute("aria-invalid", "true");
    } finally {
        if (sequence === loadSequence) logoEdit.disabled = saveSettings.disabled = false;
    }
});
