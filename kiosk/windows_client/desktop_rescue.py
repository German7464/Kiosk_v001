def recover(arguments):
    import tkinter as tk
    from tkinter import messagebox, ttk

    language, role, access, *missing = arguments
    index = {"ru": 0, "en": 1, "de": 2}.get(language, 1)
    root = tk.Tk()
    root.title("SCREEN AXIS")
    result = 0

    def finish(code):
        nonlocal result
        if code == 14 and role == "server" and not messagebox.askyesno("SCREEN AXIS", (
                "Остановить сервер? Экраны перестанут получать новые материалы.",
                "Stop the server? Displays will not receive new content.",
                "Server stoppen? Die Bildschirme erhalten keine neuen Inhalte.")[index]):
            return
        result = code
        root.destroy()

    panel = ttk.Frame(root, padding=22)
    panel.pack(fill="both", expand=True)
    text = ("Восстановление интерфейса", "Interface recovery", "Oberfläche wiederherstellen")[index]
    ttk.Label(panel, text=text, font=("Segoe UI", 15)).pack(anchor="w")
    status = ("Основная программа работает. Окно недоступно.", "Core running. Window unavailable.",
              "Programm läuft. Fenster nicht verfügbar.")[index]
    ttk.Label(panel, text=status, wraplength=420).pack(anchor="w", pady=10)
    if missing:
        ttk.Label(panel, text="\n".join(missing), wraplength=420).pack(anchor="w")
    for code, labels in enumerate([
        ("Повторить запуск окна", "Retry window", "Fenster neu starten"),
        ("Программная графика", "Use software rendering", "Softwaregrafik"),
        ("Проверить и исправить", "Check and repair", "Prüfen und reparieren"),
        ("Завершить работу", "Quit", "Beenden"),
    ], 11):
        if code != 14 or access == "free":
            ttk.Button(panel, text=labels[index], command=lambda n=code: finish(n)).pack(fill="x", pady=4)
    root.mainloop()
    return result
