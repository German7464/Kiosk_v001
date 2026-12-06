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

for (const disclosure of document.querySelectorAll("[data-account-action]")) {
    const form = disclosure.querySelector("form");
    const summary = disclosure.querySelector("summary");
    disclosure.addEventListener("toggle", () => {
        if (disclosure.open) return;
        form.reset();
        const username = form.querySelector("[data-current-username]");
        if (username) username.value = username.dataset.currentUsername;
        for (const toggle of form.querySelectorAll("[data-password-toggle]")) {
            toggle.dispatchEvent(new Event("change"));
        }
        for (const error of form.querySelectorAll(".form-error")) {
            error.remove();
        }
        for (const invalid of form.querySelectorAll("[aria-invalid]")) {
            invalid.removeAttribute("aria-invalid");
            invalid.removeAttribute("autofocus");
            const help = invalid.getAttribute("aria-describedby")?.split(" ").filter(id => document.getElementById(id));
            if (help?.length) invalid.setAttribute("aria-describedby", help.join(" "));
            else invalid.removeAttribute("aria-describedby");
        }
    });
    form.querySelector("[data-account-cancel]").addEventListener("click", () => {
        disclosure.open = false;
        summary.focus();
    });
}
