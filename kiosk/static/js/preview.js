const previewScreen = document.querySelector("[data-preview-screen]");
const previewVersion = document.querySelector("[data-preview-version]");
const previewLabels = previewScreen.dataset;

watchDisplay(previewLabels, {
    apply(data) {
        previewVersion.textContent = `${previewLabels.versionLabel} ${data.content_version}`;
    },
    onError() {
        previewVersion.textContent = previewLabels.versionUnavailable;
    },
});
