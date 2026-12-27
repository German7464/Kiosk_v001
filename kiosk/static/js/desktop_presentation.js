(() => {
    const root = document.documentElement;
    const orders = {
        quick: ["manage", "open", "pending", "register"],
        tabs: ["settings", "diagnostics", "service"],
        support: ["status", "outage", "repair", "publish"],
    };
    const colors = ["button", "button-end", "on-button", "accent", "link", "focus", "background", "background-end"];
    const originalStyles = new Map();
    const originalLabels = new WeakMap();
    const repeats = new WeakMap();
    let active = {};
    let sequence;
    let previous;

    function order(name, selection) {
        const keys = orders[name];
        return Array.isArray(selection) && selection.length === keys.length && keys.every(key => selection.includes(key))
            ? selection : keys;
    }

    function arrange(group, key, selection) {
        if (!group) return;
        const buttons = [...group.children].filter(button => selection.includes(button.dataset[key]));
        const sorted = [...buttons].sort((a, b) => selection.indexOf(a.dataset[key]) - selection.indexOf(b.dataset[key]));
        for (const [index, button] of sorted.entries()) {
            if (buttons[index] === button) continue;
            group.insertBefore(button, buttons[index]);
            buttons.splice(buttons.indexOf(button), 1);
            buttons.splice(index, 0, button);
        }
    }

    function property(key, value, pattern) {
        const name = "--" + key;
        if (!originalStyles.has(name)) originalStyles.set(name, root.style.getPropertyValue(name));
        const next = typeof value === "string" && pattern.test(value) ? value : originalStyles.get(name);
        if (next) root.style.setProperty(name, next);
        else root.style.removeProperty(name);
    }

    function label(name, value) {
        const button = document.getElementById(name);
        if (!button) return;
        const node = button.querySelector("[data-presentation-label]") ||
            [...button.childNodes].find(item => item.nodeType === Node.TEXT_NODE && item.textContent.trim());
        if (!node) return;
        if (!originalLabels.has(node)) originalLabels.set(node, node.textContent);
        node.textContent = typeof value === "string" && value.trim() ? value : originalLabels.get(node);
    }

    function apply(model) {
        const next = model || {};
        const signature = JSON.stringify(next);
        if (signature === previous) return;
        const focused = document.activeElement;
        for (const key of colors) property("theme-" + key, next.style?.["theme-" + key], /^#[a-fA-F0-9]{6}$/);
        property("axis-desktop-width", next.style?.["axis-desktop-width"], /^(?:4[89]|[5-7][0-9]|80)rem$/);
        property("axis-desktop-radius", next.style?.["axis-desktop-radius"], /^(?:0?[2-9]|1[0-9]|2[0-4])px$/);
        document.querySelector('link[href^="/presentation.css"]')?.remove();
        arrange(document.getElementById("quick"), "action", order("quick", next.quick));
        arrange(document.querySelector('[data-tab="settings"]')?.parentElement, "tab", order("tabs", next.tabs));
        for (const key of ["guide", "discover"]) label(key, next.labels?.[key]);
        if (focused && document.activeElement !== focused && focused.isConnected) focused.focus({ preventScroll: true });
        active = next;
        previous = signature;
    }

    function lessonOrder(items, current) {
        if (!current || !sequence) sequence = active;
        const supported = items.filter(item => item.chapter === "support");
        if (!supported.length || !sequence.support && !sequence.repeat) return items;
        const steps = order("support", sequence.support);
        supported.sort((a, b) => steps.indexOf(a.step) - steps.indexOf(b.step));
        const extra = supported.find(item => item.step === sequence.repeat);
        if (extra) {
            if (!repeats.has(extra)) repeats.set(extra, { ...extra, repeat: true });
            supported.push(repeats.get(extra));
        }
        return [...items.filter(item => item.chapter !== "support"), ...supported];
    }

    window.DesktopPresentation = {
        apply, lessonOrder,
        hint(step) { return active.hints?.[step]; },
        get resumeGuide() { return active.guide === "resume"; },
    };
})();
