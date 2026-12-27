(() => {
    const panel = document.querySelector("[data-pairing]");
    const form = panel.querySelector("form");
    const submit = form.querySelector("button");
    const label = submit.textContent;
    window.addEventListener("submit", event => {
        if (event.defaultPrevented || event.target !== form) return;
        if (submit.disabled) {
            event.preventDefault();
            return;
        }
        submit.disabled = true;
        submit.textContent = panel.dataset.wait;
        form.setAttribute("aria-busy", "true");
    });
    window.addEventListener("pageshow", () => {
        submit.disabled = false;
        submit.textContent = label;
        form.removeAttribute("aria-busy");
    });
})();
