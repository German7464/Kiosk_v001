from tkinter import ttk

from kiosk.core.appearance import FONTS, blend, contrast


def configure_style(root, palette):
    family = FONTS[palette["font"]]
    root.option_add("*Font", (family, 10))
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    panel, text, muted, line, focus = (palette[key] for key in ("panel", "text", "muted", "border", "focus"))
    page = palette["background"]
    primary, primary_end, on_primary = (palette[key] for key in ("button", "button_end", "on_button"))
    soft = blend(panel, text, 0.06)
    selected = blend(panel, text, 0.12)
    root.configure(background=page)
    style.configure(".", font=(family, 10), background=panel, foreground=text, bordercolor=line,
                    focuscolor=focus, troughcolor=soft, selectbackground=primary, selectforeground=on_primary,
                    lightcolor=panel, darkcolor=line, fieldbackground=panel, insertcolor=text, arrowcolor=text)
    style.configure("Header.TFrame", background=primary_end)
    style.configure("Header.TLabel", background=primary_end, foreground=on_primary, font=(family, 22, "bold"))
    style.configure("HeaderCaption.TLabel", background=primary_end, foreground=on_primary)
    style.configure("Heading.TLabel", font=(family, 15, "bold"))
    style.configure("Muted.TLabel", foreground=muted)
    error = "#991b1b" if contrast("#991b1b", panel) >= 4.5 else "#ffb4b1"
    style.configure("Error.TLabel", foreground=error)
    style.configure("TNotebook", background=page, borderwidth=0)
    style.configure("TNotebook.Tab", padding=(17, 8), background=soft)
    style.map("TNotebook.Tab", background=[("selected", panel), ("active", selected)])
    style.configure("TButton", padding=(12, 6), bordercolor=line, background=soft)
    style.map("TButton", background=[("pressed", selected), ("active", panel)],
              bordercolor=[("focus", focus)], foreground=[("disabled", muted)])
    style.configure("Primary.TButton", background=primary, foreground=on_primary)
    style.map("Primary.TButton", background=[("disabled", soft), ("pressed", primary_end), ("active", primary_end)],
              foreground=[("disabled", muted), ("!disabled", on_primary)], bordercolor=[("focus", focus)])
    for field in ("TEntry", "TSpinbox"):
        style.configure(field, padding=4)
        style.map(field, bordercolor=[("focus", focus)])
    style.map("TCombobox", fieldbackground=[("readonly", panel)], foreground=[("readonly", text)],
              selectbackground=[("readonly", primary)], selectforeground=[("readonly", on_primary)],
              bordercolor=[("focus", focus)])
    root.option_add("*TCombobox*Listbox.background", panel)
    root.option_add("*TCombobox*Listbox.foreground", text)
    root.option_add("*TCombobox*Listbox.selectBackground", primary)
    root.option_add("*TCombobox*Listbox.selectForeground", on_primary)
    style.configure("Treeview", rowheight=max(23, int(root.winfo_fpixels("0.27i"))), fieldbackground=panel, background=panel)
    style.configure("Treeview.Heading", padding=(6, 4), background=soft)
    style.map("Treeview.Heading", background=[("active", selected)])
    style.map("Treeview", background=[("selected", primary)], foreground=[("selected", on_primary)])
