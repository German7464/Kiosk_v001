{
    const dialog = document.querySelector("[data-display-dialog]");
    const form = dialog.querySelector("[data-display-logout]");
    const title = dialog.querySelector("h2");
    const error = form.querySelector("[data-display-error]");
    const status = form.querySelector("[data-display-status]");
    const buttons = form.querySelectorAll("button");
    let selected;
    let pending = false;
    const blocked = () => document.querySelector("main").inert;
    const go = destination => {
        dialog.close();
        location.assign(destination);
    };

    for (const link of document.querySelectorAll("[data-display-link]")) {
        const choose = event => {
            event.preventDefault();
            if (dialog.open || blocked()) return;
            selected = link;
            title.textContent = link.textContent.trim();
            form.elements.destination.value = link.pathname;
            error.hidden = true;
            dialog.showModal();
        };
        link.addEventListener("click", choose);
        link.addEventListener("auxclick", event => {
            if (event.button === 1) choose(event);
        });
    }

    dialog.querySelector("[data-display-cancel]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", event => {
        if (pending) event.preventDefault();
    });
    dialog.addEventListener("close", () => {
        if (!blocked() && !dialog.open) selected?.focus();
    });
    dialog.querySelector("[data-display-continue]").addEventListener("click", () => {
        if (!pending && dialog.open && !blocked()) go(selected.href);
    });
    form.addEventListener("submit", async event => {
        event.preventDefault();
        if (pending || !dialog.open || blocked()) return;
        const destination = selected.href;
        pending = true;
        error.hidden = true;
        status.textContent = dialog.dataset.waiting;
        status.hidden = false;
        for (const button of buttons) button.disabled = true;
        try {
            const response = await fetch(form.action, {
                method: "POST",
                headers: { Accept: "application/json" },
                body: new URLSearchParams(new FormData(form)),
                redirect: "error",
                signal: AbortSignal.timeout(8000),
            });
            const operation = response.headers.get("X-Kiosk-Update");
            if (response.status === 503 && operation && window.kioskMaintenance) {
                window.kioskMaintenance.begin(operation);
            } else if (response.status !== 204) {
                throw new Error();
            } else if (dialog.open && !blocked()) {
                go(destination);
            }
        } catch {
            error.textContent = dialog.dataset.error;
            error.hidden = false;
        } finally {
            pending = false;
            status.hidden = true;
            for (const button of buttons) button.disabled = false;
            if (dialog.open && !blocked()) form.querySelector('[type="submit"]').focus();
        }
    });
}
