from kiosk.updates.storage import require

from .rollout_panel import details


def describe(window, review):
    devices = {item["id"]: item["name"] + " · " + item["id"][:8] for item in review["devices"]}
    for post in review["posts"]:
        access = ", ".join(window.t(key) for key in post["public_screens"]) or window.t("access_private")
        if post["review"]:
            access += " · " + window.t("access_review")
        if post["mapped"]:
            access += " · " + window.t("access_preserved")
        names = [devices[key] for key in post["recipients"]]
        title = " ".join((post["title"] or "").split())
        yield f'#{post["id"]}  {title}\n' + " · ".join([access, *names])


def review_browser_access(window):
    desktop = window.desktop
    credentials = window.get_credentials()

    def finish(_):
        window.dashboard()
        window.message.set(window.t("access_restricted"))

    def review(result):
        if result["mode"] == "restricted":
            finish(None)
            return
        window.reset()
        window.text(window.t("browser_access"), "Title.TLabel")
        window.text(window.t("access_check"))
        details(window, describe(window, result), 6)
        window.credentials(credentials["username"])

        def submit():
            owner = window.get_credentials()

            def apply():
                require(not desktop.window("editor"), "close_editor")
                desktop.site.browser_access(**owner, expected=result)

            window.task(apply, finish)

        window.actions(("back", window.requests), ("access_apply", submit))
        window.password.focus_set()

    def inspect():
        try:
            return desktop.site.browser_access(**credentials)
        finally:
            credentials.pop("password", None)

    window.task(inspect, review)

def recover_management(window):
    from .relocation import disconnect_editor

    desktop = window.desktop
    window.reset()
    window.text(window.t("restore_management"), "Title.TLabel")
    window.text(window.t("restore_management_warning"))
    window.credentials(fresh=True)

    def submit():
        owner = window.get_credentials()
        language = window.language

        def apply():
            require(not desktop.window("editor"), "close_editor")
            desktop.site.recover_manager(language=language, **owner)
            disconnect_editor(desktop)

        def finish(_):
            window.dashboard()
            window.message.set(window.t("management_restored"))

        window.task(apply, finish)

    window.actions(("back", window.requests), ("restore_management", submit))
    window.password.focus_set()
