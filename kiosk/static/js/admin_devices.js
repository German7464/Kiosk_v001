for (const timestamp of document.querySelectorAll("time[data-epoch]")) {
    const date = new Date(Number(timestamp.dataset.epoch) * 1000);
    timestamp.dateTime = date.toISOString();
    timestamp.textContent = date.toLocaleString(document.documentElement.lang);
}
for (const form of document.querySelectorAll(".screen-directory form")) {
    form.addEventListener("submit", () => {
        form.setAttribute("aria-busy", "true");
        form.querySelector("button").disabled = true;
    });
}
window.addEventListener("pageshow", () => {
    for (const form of document.querySelectorAll(".screen-directory form[aria-busy]")) {
        form.removeAttribute("aria-busy");
        form.querySelector("button").disabled = false;
    }
});
