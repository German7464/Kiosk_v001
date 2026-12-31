for (const timestamp of document.querySelectorAll("time[data-epoch]")) {
    const date = new Date(Number(timestamp.dataset.epoch) * 1000);
    timestamp.dateTime = date.toISOString();
    timestamp.textContent = date.toLocaleString(document.documentElement.lang);
}
for (const section of document.querySelectorAll("[data-exit-issue]")) {
    const form = section.querySelector("form");
    const error = form.querySelector("[role=alert]");
    const status = section.querySelector("section");
    const output = status.querySelector("output");
    const button = form.querySelector("button");
    button.disabled = false;
    const clear = () => {
        form.reset();
        output.textContent = "";
    };
    window.addEventListener("pagehide", clear);
    section.addEventListener("toggle", () => { if (!section.open) clear(); });
    form.addEventListener("submit", async event => {
        event.preventDefault();
        if (button.disabled) return;
        const fields = new FormData(form);
        form.reset();
        form.setAttribute("aria-busy", "true");
        button.disabled = true;
        error.hidden = true;
        try {
            const response = await fetch(location.pathname, {
                method: "POST", cache: "no-store", body: fields, signal: AbortSignal.timeout(10000),
            });
            if (!response.ok) {
                error.textContent = response.status === 401 ? form.dataset.passwordError :
                    response.status === 429 ? form.dataset.throttle : form.dataset.failure;
                error.hidden = false;
                return;
            }
            const data = await response.json();
            if (!/^[0-9]{16}$/.test(data.code)) throw new Error();
            form.hidden = true;
            status.hidden = false;
            output.textContent = data.code.match(/.{4}/g).join(" ");
            section.open = true;
            window.setTimeout(clear, 60000);
        } catch {
            error.textContent = form.dataset.failure;
            error.hidden = false;
        } finally {
            fields.delete("password");
            form.removeAttribute("aria-busy");
            button.disabled = false;
        }
    });
}
window.addEventListener("submit", event => {
    const form = event.target;
    if (event.defaultPrevented || !form.matches(".screen-directory form:not([data-failure])")) return;
    if (form.getAttribute("aria-busy") === "true") {
        event.preventDefault();
        return;
    }
    form.setAttribute("aria-busy", "true");
    if (!event.submitter?.name) form.querySelector("button").disabled = true;
});
window.addEventListener("pageshow", () => {
    for (const form of document.querySelectorAll(".screen-directory form[aria-busy]")) {
        form.removeAttribute("aria-busy");
        form.querySelector("button").disabled = false;
    }
});
