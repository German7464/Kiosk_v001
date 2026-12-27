import hmac

from flask import g, session
from itsdangerous import BadSignature

from kiosk.core.credentials import session_credential_token
from kiosk.core.security import valid_session
from kiosk.database import get_database
from kiosk.device_transport.management_host import ManagementLogin
from kiosk.features.admin.routes import start_admin_session
from kiosk.features.devices.management import approved_management
from kiosk.features.devices.registration import OwnerSession, owner_record, require


def management_login(desktop, profile):
    device = profile["device_id"]
    if not desktop.login or desktop.login.device != device:
        desktop.login = ManagementLogin(device)
    return desktop.login


def sign_in(desktop, username, password):
    site = desktop.site
    with site.app.test_request_context("/admin"):
        database, _ = site.server._checked_database()
        with site.server.registration._owner(database, username, password):
            owner = owner_record(database)
        profile = site.local_manager().profile
        require(profile and approved_management(database, profile["device_id"]), "management_denied")
        login = management_login(desktop, profile)
        g.management_binding = [login.device, login.session]
        start_admin_session(owner)
        serializer = site.app.session_interface.get_signing_serializer(site.app)
        login.cookie = site.app.config["SESSION_COOKIE_NAME"] + "=" + serializer.dumps(dict(session))
        login.authenticated = True
        return OwnerSession(login.device, session["admin_session"])


def active_owner(desktop, *, touch=False):
    login = desktop.login
    if not desktop.site or not login or not login.cookie:
        return None
    app = desktop.site.app
    try:
        data = app.session_interface.get_signing_serializer(app).loads(login.cookie.partition("=")[2])
    except BadSignature:
        return None
    if data.get("management_binding") != [login.device, login.session]:
        return None
    with app.app_context():
        database = get_database()
        owner = owner_record(database)
        identifier = data.get("admin_session")
        if (owner and owner["id"] == data.get("admin_user_id") and approved_management(database, login.device)
                and hmac.compare_digest(session_credential_token(owner), data.get("credential_token", ""))
                and valid_session(database, identifier, owner["id"], touch=touch)):
            return dict(username=owner["username"], password=OwnerSession(login.device, identifier))
    return None
