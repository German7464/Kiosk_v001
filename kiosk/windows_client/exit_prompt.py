from .labels import LANGUAGES


COPY = {
    "title": ("Выход из киоска", "Kiosk exit", "Kiosk verlassen"),
    "prompt": ("Введите 16 цифр одноразового кода администратора. Пароль здесь не нужен.",
               "Enter the 16-digit code issued by the administrator. No password is needed here.",
               "Geben Sie den 16-stelligen Einmalcode des Administrators ein. Kein Passwort erforderlich."),
    "wrong": ("Код не подошёл. Проверьте цифры и повторите.", "Check the digits and try again.",
              "Ziffern prüfen und erneut versuchen."),
    "wait": ("Слишком много попыток. Повторите позже.", "Too many attempts. Try again later.",
             "Zu viele Versuche. Versuchen Sie es später erneut."),
    "renew": ("Нужен новый код. Попросите администратора выдать его и подключите киоск к серверу.",
              "Ask the administrator for a new code and reconnect the kiosk to the server.",
              "Neuen Code beim Administrator anfordern und Kiosk wieder verbinden."),
    "unavailable": ("Выход не подтверждён. Проверьте место на диске и доступ к профилю.",
                    "Exit not confirmed. Check disk space and profile access.",
                    "Ausstieg nicht bestätigt. Speicherplatz und Profilzugriff prüfen."),
}


def exit_prompt(window, *, shutdown=False):
    desktop = window.desktop
    if window.working or not desktop.exit_locked():
        return

    def text(key):
        return COPY[key][list(LANGUAGES).index(window.language)]

    window.show()
    window.reset()
    window.text(text("title"), "Title.TLabel")
    window.text(text("prompt"))
    if desktop.client and not desktop.client.exit_access.active:
        window.text(text("renew"))
        if desktop.display:
            desktop.display.wake.set()
    code = window.field("code")
    code.configure(show="•")
    feedback = window.text("")

    def cancel():
        if not window.working:
            window.dashboard()
            if desktop.activate("playback") and hasattr(window, "hide_launcher"):
                if not desktop.window("editor"):
                    desktop.close_management()
                window.hide_launcher()

    def result(outcome):
        if outcome != "accepted":
            window.message.set("")
            feedback.configure(text=text(outcome))
            code.focus_set()
            return
        window.dashboard()
        if shutdown:
            window.exit()

    def submit():
        if window.working:
            return
        supplied = code.get()
        code.delete(0, "end")
        window.task(lambda: desktop.leave_kiosk(supplied), result)

    window.actions(("check_exit_code", submit), ("cancel", cancel))
    if desktop.site and hasattr(window, "control"):
        def screens():
            window.dashboard()
            window.control({"action": "screens"})

        window.actions(("exit_codes", screens))
    code.bind("<Return>", lambda _event: submit())
    code.bind("<Escape>", lambda _event: cancel())
    code.focus_set()


def manage(window, action):
    desktop = window.desktop
    if not desktop.exit_locked():
        action()
        return
    if not desktop.site:
        exit_prompt(window)
        return
    from .desktop_login import active_owner

    owner = active_owner(desktop, touch=True)
    if owner:
        window.task(lambda: desktop.open(manager=True, credentials=owner))
        return
    window.reset()
    window.text(window.t("manage"), "Title.TLabel")
    window.credentials()

    def confirm():
        credentials = window.get_credentials()
        window.task(lambda: desktop.open(manager=True, credentials=credentials), window.dashboard)

    window.actions(("confirm", confirm), ("cancel", window.dashboard))
    window.password.focus_set()
