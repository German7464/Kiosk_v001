function applyAppearance(appearance, root = document.documentElement) {
    if (!appearance || !root) return;
    const palette = appearance.palette;
    const colors = ["background", "background_end", "accent", "button", "button_end", "on_button",
        "text", "muted", "panel", "border", "link", "focus"];
    if (!palette || colors.some(key => typeof palette[key] !== "string" || !/^#[0-9a-f]{6}$/i.test(palette[key]))
        || !["decorative", "gradient", "solid"].includes(palette.background_mode)
        || !["arial", "system", "verdana", "georgia"].includes(palette.font)) return;
    for (const key of colors) root.style.setProperty("--theme-" + key.replace(/_/g, "-"), palette[key]);
    root.dataset.themeFont = palette.font;
    root.dataset.themeBackground = palette.background_mode;
    root.dataset.themeTone = appearance.dark ? "dark" : "light";
    root.toggleAttribute("data-theme-standard-decor", Boolean(appearance.standard_decor));
}
