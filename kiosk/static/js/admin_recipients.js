function setupRecipients(root, readState, onChange) {
    if (root.hasAttribute("data-placement")) {
        const group = root.querySelector("[data-group]");
        const shared = root.querySelector("[data-shared]");
        const notice = root.querySelector("[data-feed-name]");
        const initial = structuredClone(readState().recipients);
        function render() {
            const state = readState();
            state.screens = "both";
            if (!state.recipients || "devices" in state.recipients) state.recipients = structuredClone(initial);
            group.value = String(state.recipients.group);
            const selected = group.selectedOptions[0];
            notice.textContent = selected ? selected.textContent + " · " + selected.dataset.feed : "";
            if (shared) {
                shared.disabled = !selected || selected.dataset.private === "1";
                shared.checked = !shared.disabled && state.recipients.shared;
            }
        }
        root.addEventListener("change", () => {
            const target = readState().recipients;
            target.group = Number(group.value);
            target.shared = Boolean(shared?.checked && group.selectedOptions[0]?.dataset.private === "0");
            render();
            onChange();
        });
        return {render, filter:render, previewMode:() => "kiosk",
            valid:() => group.selectedIndex >= 0 && readState().recipients?.policy === initial.policy};
    }
    const screens = Array.from(root.querySelectorAll("[data-screen-mode]"));
    const shared = root.querySelector("[data-shared]");
    const preset = root.querySelector("[data-screen-preset]");
    const notice = root.querySelector("[data-screen-notice]");
    const removed = root.querySelector("[data-screen-removed]");
    const count = root.querySelector("[data-screen-count]");
    const initial = structuredClone(readState().recipients);

    function selected() {
        return screens.filter(input => !input.disabled && input.checked).map(input => input.value);
    }

    function valid() {
        const recipients = readState().recipients;
        const ids = selected();
        return Boolean(recipients && (ids.length || recipients.shared) && recipients.devices.length === ids.length
            && recipients.shared === Boolean(shared?.checked) && ids.every(id => recipients.devices.includes(id)));
    }

    function render() {
        const state = readState();
        state.recipients ??= { version: initial.version, shared: false, devices: [] };
        for (const input of screens) {
            input.disabled = state.screens !== "both" && state.screens !== input.dataset.screenMode;
            input.closest("label").hidden = input.disabled;
            input.checked = state.recipients.devices.includes(input.value);
        }
        if (shared) shared.checked = state.recipients.shared;
        count.textContent = String(selected().length);
        const available = screens.filter(input => !input.disabled).length;
        const hasSelection = Boolean(state.recipients.devices.length || state.recipients.shared);
        notice.hidden = valid();
        preset.hidden = available < 2 && (!hasSelection || notice.hidden);
        notice.classList.toggle("form-error", !notice.hidden && hasSelection);
        const hint = available ? "choose" : screens.length ? "filtered" : "empty";
        notice.textContent = notice.hidden ? "" : notice.dataset[hasSelection ? "check" : hint];
    }

    function update() {
        if (removed) removed.hidden = true;
        const recipients = readState().recipients;
        recipients.devices = selected();
        recipients.shared = Boolean(shared?.checked);
        render();
        onChange();
    }

    root.addEventListener("change", event => {
        if (event.target === preset) {
            if (!preset.value) return;
            const group = JSON.parse(preset.selectedOptions[0].dataset.group || "[]");
            for (const input of screens) {
                input.checked = !input.disabled && (preset.value === "all" || preset.value === input.dataset.platform
                    || group.includes(input.value));
            }
            preset.value = "";
        }
        update();
    });

    return {
        render, valid,
        previewMode() {
            const current = screens.filter(input => !input.disabled && input.checked);
            return current.length && current.every(input => input.dataset.screenMode === "tv") ? "tv" : "kiosk";
        },
        filter() {
            render();
            const devices = selected();
            const recipients = readState().recipients;
            if (removed && recipients.devices.length > devices.length) removed.hidden = false;
            recipients.devices = devices;
            render();
        },
    };
}
