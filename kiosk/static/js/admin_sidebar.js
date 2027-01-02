(() => {
    const menu = document.getElementById("workspace-menu");
    const toggle = menu.querySelector(".workspace-menu-toggle");
    const links = document.getElementById("workspace-links");
    const profile = links.querySelector("details");
    const compact = matchMedia("(max-width: 820px)");
    const key = "screenAxis.sidebar.collapsed";
    let collapsed = false;
    try {
        collapsed = localStorage.getItem(key) === "1";
    } catch {}

    function display(expanded) {
        if (!expanded) profile.open = false;
        links.hidden = !expanded;
        toggle.setAttribute("aria-expanded", String(expanded));
        toggle.title = expanded ? toggle.dataset.collapse : toggle.dataset.expand;
        toggle.setAttribute("aria-label", toggle.title);
    }

    function resetLayout() {
        display(!compact.matches && !collapsed);
    }

    function change(expanded) {
        display(expanded);
        if (!compact.matches) {
            collapsed = !expanded;
            try {
                localStorage.setItem(key, collapsed ? "1" : "0");
            } catch {}
        }
    }

    toggle.addEventListener("click", () => change(links.hidden));
    compact.addEventListener("change", resetLayout);
    menu.addEventListener("keydown", event => {
        if (event.key !== "Escape" || links.hidden) return;
        event.stopPropagation();
        if (profile.open) {
            profile.open = false;
            profile.querySelector("summary").focus();
        } else {
            change(false);
            toggle.focus();
        }
    });
    document.addEventListener("click", event => {
        if (!profile.contains(event.target)) profile.open = false;
        if (compact.matches && !menu.contains(event.target)) display(false);
    });
    resetLayout();
})();
