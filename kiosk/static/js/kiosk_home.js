const kioskHome = document.querySelector("[data-kiosk-home]");
watchDisplay(kioskHome.dataset, {
    initialVersion: Number(kioskHome.dataset.contentVersion),
    apply() {
        window.location.reload();
    },
});
