def rotate_key(window):
    server = window.desktop.site.server
    window.reset()
    window.text(window.t("tls_key"), "Title.TLabel")
    expiry = server.certificate_expiry.astimezone().strftime("%Y-%m-%d %H:%M %Z")
    window.text(window.t("certificate_expiry").format(expiry=expiry))
    window.text(window.t("tls_details"))
    window.credentials()

    def success(_expires):
        window.dashboard()
        window.message.set(window.t("tls_ready"))

    def submit():
        credentials = window.get_credentials()
        window.task(lambda: server.rotate_tls(**credentials), success)

    window.actions(("rotate_tls", submit), ("cancel", window.dashboard))
    if server.renewal_error:
        window.message.set(window.t(server.renewal_error))
    window.password.focus_set()
