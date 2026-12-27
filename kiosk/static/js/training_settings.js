(() => {
    const data = JSON.parse(document.getElementById("training-data").textContent);
    const labels = data.appearanceLabels;
    const presets = data.appearancePresets;
    const dialog = document.querySelector("dialog.training-settings");
    const preview = dialog.querySelector(".training-sample");
    const fields = [...dialog.querySelectorAll("[name]")];
    const swatches = [...dialog.querySelectorAll("[data-ink]")];
    const failure = dialog.querySelector("[data-settings-message=failure]");
    const action = name => dialog.querySelector('[data-settings-action="' + name + '"]');
    let value = data.appearance;
    let draft;
    let changed;
    let done;
    let previous;
    let writing = false;
    let closed = Promise.resolve();

    for (const node of dialog.querySelectorAll("[data-label]")) node.textContent = labels[node.dataset.label];
    for (const node of dialog.querySelectorAll("[data-name]")) {
        node.setAttribute("aria-label", labels[node.dataset.name]);
        node.title = labels[node.dataset.name];
    }

    function render(node, prefs) {
        const opacity = prefs.dim ? prefs.opacity : 0;
        const variables = {
            opacity: opacity / 100, color: prefs.color, gap: prefs.padding + "px",
            width: prefs.width + "px", scale: { normal: 1, larger: 1.15, large: 1.32 }[prefs.text],
        };
        for (const [key, val] of Object.entries(variables)) node.style.setProperty("--training-" + key, val);
        node.toggleAttribute("data-no-ring", !prefs.outline);
        node.toggleAttribute("data-target-marker", !prefs.outline && !opacity);
        node.toggleAttribute("data-pulse", prefs.pulse && prefs.outline);
        node.toggleAttribute("data-arrow", prefs.arrow);
        node.toggleAttribute("data-motion", prefs.motion);
    }

    function paint() {
        for (const node of fields) {
            const name = node.name;
            if (node.type === "checkbox") node.checked = draft[name];
            else node.value = draft[name];
            if (node.type === "range") {
                const unit = name === "opacity" ? "%" : " " + labels[name === "delay" ? "sec" : "px"];
                node.nextElementSibling.textContent = node.value + unit;
                node.setAttribute("aria-valuetext", node.value + unit);
            }
            node.disabled = name === "opacity" && !draft.dim ||
                ["color", "width", "padding", "pulse"].includes(name) && !draft.outline;
        }
        for (const button of swatches) {
            button.style.setProperty("--swatch", button.dataset.ink);
            button.setAttribute("aria-pressed", String(button.dataset.ink === draft.color));
            button.disabled = !draft.outline;
        }
        const marker = !draft.outline && (!draft.dim || !draft.opacity);
        dialog.querySelector("[data-settings-message=marker]").hidden = !marker;
        render(preview, draft);
        window.TrainingSpotlight?.preview(draft);
    }

    function update(settings) {
        if (writing || !done) return;
        changed ||= Object.keys(draft).some(name => name !== "preset" && draft[name] !== settings[name]);
        draft = settings;
        paint();
    }

    function dock() {
        dialog.removeAttribute("data-dock");
        const card = document.querySelector(".training-spotlight");
        const target = document.querySelector(".driver-active-element");
        if (!card || !target || innerWidth < 1040 || innerHeight < 610) return;
        const edges = [card, target].map(node => node.getBoundingClientRect());
        const space = 32 * parseFloat(getComputedStyle(document.documentElement).fontSize);
        if (edges.every(edge => edge.left > space)) dialog.dataset.dock = "left";
        else if (edges.every(edge => edge.right < innerWidth - space)) dialog.dataset.dock = "right";
    }

    function open() {
        if (done) return closed;
        previous = document.activeElement;
        changed = false;
        draft = { ...value };
        failure.hidden = true;
        closed = new Promise(resolve => { done = resolve; });
        try {
            paint();
            dialog.querySelector("details").open = false;
            dialog.showModal();
            dock();
            dialog.querySelector(".training-preferences").scrollTop = 0;
            window.addEventListener("resize", dock);
        } catch (error) {
            finish(false);
            throw error;
        }
        return closed;
    }

    function finish(saved) {
        if (!done) return;
        const resolve = done;
        done = null;
        if (saved) value = draft;
        window.removeEventListener("resize", dock);
        dialog.close();
        window.TrainingSpotlight?.preview(value);
        if (previous?.isConnected) previous.focus({ preventScroll: true });
        previous = null;
        resolve({ saved, changed });
        window.dispatchEvent(new Event("training-settings-closed"));
    }

    function cancel() {
        if (!done) return false;
        if (!writing) finish(false);
        return true;
    }

    async function save() {
        if (writing || !done) return;
        writing = true;
        dialog.setAttribute("aria-busy", "true");
        dialog.querySelector(".training-preferences").inert = true;
        failure.hidden = true;
        try {
            const body = new URLSearchParams({ appearance: JSON.stringify(draft) });
            if (!data.prefix && data.resume) body.set("run", data.resume);
            const response = await fetch((data.prefix || data.contents) + "/appearance", {
                method: "POST",
                headers: { "X-CSRF-Token": document.querySelector('meta[name=csrf-token]').content },
                body,
                signal: AbortSignal.timeout(10000),
            });
            if (!response.ok || !(await response.json()).ok) throw new Error();
            finish(true);
        } catch {
            failure.hidden = false;
        } finally {
            writing = false;
            dialog.removeAttribute("aria-busy");
            dialog.querySelector(".training-preferences").inert = false;
        }
    }

    dialog.addEventListener("input", event => {
        const field = event.target;
        if (!fields.includes(field)) return;
        if (field.name === "preset") return update({ ...presets[field.value] });
        const val = field.type === "checkbox" ? field.checked : field.type === "range" ? field.valueAsNumber : field.value;
        update({ ...draft, [field.name]: val, preset: "custom" });
    });
    for (const swatch of swatches) swatch.addEventListener("click", () => {
        update({ ...draft, color: swatch.dataset.ink, preset: "custom" });
    });
    for (const button of dialog.querySelectorAll("[data-settings-action=cancel]")) button.addEventListener("click", cancel);
    action("defaults").addEventListener("click", () => update({ ...presets.standard }));
    action("save").addEventListener("click", save);
    dialog.addEventListener("cancel", event => {
        event.preventDefault();
        cancel();
    });
    dialog.addEventListener("keydown", event => event.stopPropagation());
    window.addEventListener("popstate", event => {
        if (cancel()) {
            event.stopImmediatePropagation();
            history.pushState({ training: true }, "", location.href);
        }
    }, true);
    if (!data.prefix) document.querySelector("[data-training-settings]")?.addEventListener("click", open);
    window.TrainingSettings = {
        open, cancel, render, labels, whenClosed: () => closed,
        get isOpen() { return Boolean(done); },
        get value() { return value; },
    };
})();
