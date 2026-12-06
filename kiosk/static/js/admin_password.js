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

const passwordDisclosure = document.querySelector("[data-password-disclosure]");
if (passwordDisclosure) {
    const fields = passwordDisclosure.querySelector("fieldset");
    function syncPasswordDisclosure() {
        fields.disabled = !passwordDisclosure.open;
        if (fields.disabled) {
            for (const toggle of fields.querySelectorAll("[data-password-toggle]:checked")) {
                toggle.checked = false;
                toggle.dispatchEvent(new Event("change"));
            }
        }
    }
    passwordDisclosure.addEventListener("toggle", syncPasswordDisclosure);
    passwordDisclosure.closest("form").addEventListener("submit", syncPasswordDisclosure);
    window.addEventListener("pageshow", syncPasswordDisclosure);
}
