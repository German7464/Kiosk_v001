for (const toggle of document.querySelectorAll("[data-password-toggle]")) {
    const field = document.getElementById(toggle.dataset.passwordToggle);
    function syncVisibility() {
        field.type = toggle.checked ? "text" : "password";
    }
    toggle.checked = false;
    syncVisibility();
    toggle.addEventListener("change", syncVisibility);
    window.addEventListener("pageshow", () => {
        toggle.checked = false;
        syncVisibility();
    });
}
