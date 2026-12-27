(() => {
    const dialog = document.querySelector("[data-remove-dialog]");
    const cancel = dialog.querySelector("[data-remove-cancel]");
    const remove = dialog.querySelector("[data-remove-confirm]");
    const blocked = () => document.querySelector("main").inert;
    let pending = false;

    cancel.addEventListener("click", () => dialog.close("cancel"));
    remove.addEventListener("click", event => {
        if (event.detail < 2 && !blocked()) dialog.close("remove");
    });
    function ask(button) {
        if (pending || blocked() || !button.isConnected) return Promise.resolve(false);
        dialog.querySelector("#remove-title").textContent = button.dataset.removeTitle;
        dialog.querySelector("#remove-message").textContent = button.dataset.removeMessage;
        dialog.querySelector("#remove-item").textContent = button.dataset.removeItem;
        dialog.returnValue = "cancel";
        dialog.showModal();
        pending = true;
        return new Promise(resolve => {
            dialog.addEventListener("close", () => {
                pending = false;
                const accepted = dialog.returnValue === "remove" && !blocked() && button.isConnected;
                if (!accepted) button.focus({ preventScroll: true });
                resolve(accepted);
            }, { once: true });
        });
    }

    const buttons = document.querySelectorAll("button[data-remove-title]");
    if (dialog.hasAttribute("data-practice-removal")) {
        window.confirmTrainingRemoval = ask;
    } else {
        for (const button of buttons) {
            button.addEventListener("click", async event => {
                if (event.detail > 1 || button.disabled || !await ask(button)) return;
                button.disabled = true;
                button.form.requestSubmit();
            });
        }
        window.addEventListener("pageshow", event => {
            if (event.persisted) for (const button of buttons) button.disabled = false;
        });
    }
    for (const button of buttons) button.disabled = false;
})();
