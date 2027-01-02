{
    const editor = document.querySelector("[data-appearance-editor]");
    const find = name => editor.querySelector("[data-appearance-" + name + "]");
    const config = JSON.parse(find("config").textContent);
    const classic = config.themes[0].palette;
    const labels = Object.fromEntries([...editor.querySelectorAll("[data-appearance-label]")]
        .map(node => [node.dataset.appearanceLabel, node.textContent]));
    const form = find("form");
    const picker = find("select");
    const frame = find("preview");
    const viewport = find("viewport");
    const previewNotice = find("preview-notice");
    const fieldset = find("fields");
    const fields = Object.keys(classic);
    const colors = fields.filter(key => form.elements[key].type === "color");
    let active = config.active;
    let themes = config.themes;
    let selected;
    let copySource;
    let busy = false;

    function title(theme) {
        return theme.builtin ? labels[theme.id] : theme.name;
    }

    function palette() {
        return Object.fromEntries(fields.map(key => [key, form.elements[key].value]));
    }

    function equivalent(first, second) {
        return fields.every(key => first[key] === second[key]);
    }

    function appearance(values) {
        const [red, green, blue] = values.panel.slice(1).match(/../g).map(hex => parseInt(hex, 16) / 255)
            .map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4);
        return {
            palette: values,
            standard_decor: config.decoration.every(key => values[key] === classic[key]),
            dark: .2126 * red + .7152 * green + .0722 * blue < .179,
        };
    }

    function dirty() {
        return !selected || (!selected.builtin && (form.elements.name.value.trim() !== selected.name
            || !equivalent(palette(), selected.palette)));
    }

    function notice(message = "", error = false) {
        const status = find("status");
        status.textContent = message;
        status.classList.toggle("form-error", error);
    }

    function preview() {
        const document = frame.contentDocument;
        if (document?.URL !== frame.src) return;
        const values = palette();
        applyAppearance(appearance(values), document.documentElement);
        const workspace = document.querySelector("[data-theme-edits]");
        if (workspace) {
            const defaults = themes.find(theme => theme.id === "screen_axis").palette;
            workspace.dataset.themeEdits = fields.filter(key => values[key] !== defaults[key]).join(" ");
        }
    }

    function sync() {
        const changed = dirty();
        const builtin = Boolean(selected?.builtin);
        const applied = selected?.id === active.id && equivalent(selected.palette, active.palette);
        for (const key of colors) {
            const input = form.elements[key];
            input.nextElementSibling.textContent = input.value.toUpperCase();
        }
        form.elements.background_end.disabled = form.elements.background_mode.value === "solid";
        const activeTheme = themes.find(theme => theme.id === active.id);
        find("active").textContent = title(activeTheme || themes[0]);
        find("pending").hidden = selected?.id !== active.id || (applied && !changed);
        find("builtin").hidden = !builtin;
        fieldset.disabled = builtin || busy;
        picker.disabled = busy;
        find("copy").disabled = busy || !selected;
        find("copy").textContent = builtin ? labels.copy : labels.duplicate;
        find("reset").disabled = busy || active.id === "classic";
        find("cancel").disabled = busy || !changed;
        find("delete").disabled = busy || builtin || !selected;
        find("delete").hidden = builtin || !selected;
        find("save").disabled = busy || builtin || !changed;
        find("apply").disabled = busy || changed || applied;
        form.setAttribute("aria-busy", String(busy));
        preview();
    }

    function select(id, copy = null) {
        selected = themes.find(theme => theme.id === id);
        copySource = copy;
        const source = selected || copy;
        const builtins = document.createElement("optgroup");
        const custom = document.createElement("optgroup");
        builtins.label = labels.builtin_themes;
        custom.label = labels.custom_themes;
        for (const theme of themes) {
            const name = title(theme) + (theme.id === active.id ? " · " + labels.active_option : "");
            (theme.builtin ? builtins : custom).append(new Option(name, theme.id));
        }
        if (copy) custom.append(new Option(labels.draft, ""));
        picker.replaceChildren(builtins);
        if (custom.childElementCount) picker.append(custom);
        picker.value = selected?.id || "";
        for (const key of fields) form.elements[key].value = source.palette[key];
        form.elements.name.value = copy
            ? [...title(copy)].slice(0, 48 - labels.copy_suffix.length).join("") + labels.copy_suffix
            : title(selected);
        sync();
    }

    function discardAllowed() {
        return !dirty() || window.confirm(labels.discard_question);
    }

    async function change(action, id, updates = {}) {
        if (busy) return;
        busy = true;
        notice(labels.working);
        sync();
        try {
            const token = document.querySelector('meta[name="csrf-token"]');
            const submit = () => fetch(editor.dataset.appearanceEndpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": token.content },
                body: JSON.stringify({ action, id, ...updates }),
            });
            let response = await submit();
            if (response.status === 403) {
                const settings = await fetch(window.location.href, { cache: "no-store" });
                if (settings.ok && !settings.redirected) {
                    const html = new DOMParser().parseFromString(await settings.text(), "text/html");
                    const fresh = html.querySelector('meta[name="csrf-token"]');
                    if (fresh && fresh.content !== token.content) {
                        token.content = fresh.content;
                        response = await submit();
                    }
                }
            }
            if (response.redirected || response.status === 403) {
                notice(labels.sign_in, true);
                return;
            }
            const result = await response.json();
            if (!response.ok) {
                const errorKey = result.error?.replace(/^appearance\./, "");
                notice(labels[errorKey] || labels.network_error, true);
                return;
            }
            active = result.active;
            themes = result.themes;
            select(result.selected);
            if (action !== "save") applyAppearance(appearance(active.palette));
            const messages = { save: labels.saved, apply: labels.applied, delete: labels.deleted };
            const contrast = result.contrast_fields?.map(key => labels[key]).join(", ");
            notice(messages[action] + (contrast ? " " + labels.contrast_warning + " " + contrast : ""));
        } catch {
            notice(labels.network_error, true);
        } finally {
            busy = false;
            sync();
        }
    }

    form.addEventListener("input", () => sync());
    form.addEventListener("submit", event => {
        event.preventDefault();
        if (find("save").disabled) return;
        change("save", selected?.id || "", { name: form.elements.name.value, palette: palette() });
    });
    picker.addEventListener("change", () => {
        if (!discardAllowed()) {
            picker.value = selected?.id || "";
            return;
        }
        notice();
        select(picker.value);
    });
    find("copy").addEventListener("click", () => {
        if (!discardAllowed()) return;
        notice();
        select("", selected);
        form.elements.name.focus();
        form.elements.name.select();
    });
    find("cancel").addEventListener("click", () => {
        notice();
        select(selected?.id || copySource.id);
        picker.focus();
    });
    find("apply").addEventListener("click", () => change("apply", selected.id));
    find("reset").addEventListener("click", () => {
        if (discardAllowed()) change("apply", "classic");
    });
    find("delete").addEventListener("click", () => {
        if (window.confirm(labels.delete_question)) change("delete", selected.id);
    });
    function sizePagePreview() {
        if (!["home", "admin", "panel"].includes(viewport.dataset.screen)) return;
        const width = viewport.dataset.screen === "admin" ? Math.min(window.innerWidth, 960) : window.innerWidth;
        const height = Math.round(window.innerHeight * width / window.innerWidth);
        const scale = viewport.clientWidth / width;
        viewport.style.setProperty("--preview-width", width + "px");
        viewport.style.setProperty("--preview-page-height", height + "px");
        viewport.style.setProperty("--preview-scale", scale);
        viewport.style.setProperty("--preview-height", height * scale + "px");
    }

    function openPreview() {
        const screen = form.querySelector('input[name="screen"]:checked');
        viewport.dataset.screen = screen.value;
        sizePagePreview();
        frame.dataset.loading = "";
        previewNotice.hidden = true;
        if (["admin", "panel"].includes(screen.value)) frame.setAttribute("sandbox", "allow-same-origin");
        else frame.removeAttribute("sandbox");
        frame.src = screen.dataset.src;
    }
    for (const screen of form.elements.screen) screen.addEventListener("change", openPreview);
    new ResizeObserver(sizePagePreview).observe(viewport);
    window.addEventListener("resize", sizePagePreview);
    frame.addEventListener("load", () => {
        const document = frame.contentDocument;
        if (document?.URL === "about:blank") return;
        if (document?.URL !== frame.src) {
            previewNotice.textContent = document?.location.pathname === "/admin/login" ? labels.sign_in : labels.network_error;
            previewNotice.hidden = false;
            return;
        }
        preview();
        delete frame.dataset.loading;
    });
    select(themes.some(theme => theme.id === active.id) ? active.id : "classic");
    form.hidden = false;
    openPreview();
    window.addEventListener("beforeunload", event => {
        if (dirty()) event.preventDefault();
    });
}
