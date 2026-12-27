(() => {
    const selector = "input[type=checkbox][data-password-toggle]";

    function sync(toggle, clear = false) {
        const field = document.getElementById(toggle.dataset.passwordToggle);
        if (!field || field.form !== toggle.form || !["password", "text"].includes(field.type)) return;
        if (toggle.checked && toggle.form?.getAttribute("aria-busy") === "true") toggle.checked = false;
        const type = toggle.checked ? "text" : "password";
        if (field.type !== type) {
            const { selectionStart, selectionEnd, selectionDirection } = field;
            field.type = type;
            if (!clear) field.setSelectionRange(selectionStart, selectionEnd, selectionDirection);
        }
        if (clear) field.value = "";
    }

    function reset(container, clear = false) {
        for (const toggle of container.querySelectorAll(selector)) {
            toggle.checked = false;
            sync(toggle, clear);
        }
    }

    function control(field, caption, label) {
        const row = document.createElement("label");
        row.className = "toggle";
        const toggle = document.createElement("input");
        toggle.type = "checkbox";
        toggle.autocomplete = "off";
        toggle.dataset.passwordToggle = field.id;
        toggle.setAttribute("aria-controls", field.id);
        toggle.setAttribute("aria-label", caption + " · " + label);
        row.append(toggle, caption);
        return row;
    }

    window.AxisPassword = { control, reset };
    reset(document);
    document.addEventListener("change", event => {
        if (event.target.matches?.(selector)) sync(event.target);
    }, true);
    document.addEventListener("reset", event => reset(event.target), true);
    document.addEventListener("submit", event => reset(event.target), true);
    document.addEventListener("toggle", event => {
        if (event.target.matches?.("details:not([open])")) reset(event.target, true);
    }, true);
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) reset(document);
    });
    window.addEventListener("pagehide", () => reset(document, true));
    window.addEventListener("pageshow", () => reset(document));
})();

for (const disclosure of document.querySelectorAll("[data-account-action]")) {
    const form = disclosure.querySelector("form");
    const summary = disclosure.querySelector("summary");
    disclosure.addEventListener("toggle", () => {
        if (disclosure.open) return;
        form.reset();
        const username = form.querySelector("[data-current-username]");
        if (username) username.value = username.dataset.currentUsername;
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
