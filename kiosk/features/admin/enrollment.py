from flask import abort, flash, g, redirect, render_template, request, url_for

from kiosk.core.request_security import security_error
from kiosk.database import get_database
from kiosk.features.devices.pairing_qr import read
from kiosk.features.devices.registration import RegistrationError


def pairing_panel(check_owner, managed_actor, workstation=False):
    from kiosk.features.devices import feeds
    from kiosk.features.admin.personal import current

    def check(db):
        if not g.get("group_feeds"):
            check_owner(db)
        elif current(db) != "active":
            abort(403)

    def destination():
        if workstation or not g.get("content_panel"):
            return 0
        if g.staff:
            return feeds.work(database, g.admin_user["id"])
        return feeds.check_group(database, request.values.get("group", type=int, default=0))

    def page(**context):
        from kiosk.features.devices.preferences import defaults

        requests = enrollment.pending_screens(database) if can_invite else []
        return render_template("admin_pairing.html", selected_group=destination(),
                               targets=feeds.groups(database) if g.get("content_panel") and not workstation else [], workstation=workstation, pending=requests,
                               defaults=defaults(database, destination()) if g.get("group_feeds") else None,
                               private=g.get("group_feeds") and feeds.closed(database, 0), **context)

    enrollment = request.environ.get("screen_axis.enrollment")
    if not enrollment or not g.get("management_binding"):
        abort(404)
    database = get_database()
    check(database)
    can_invite = g.get("group_feeds") and not workstation and not g.staff
    binding = (*g.management_binding, g.admin_user["id"], workstation)
    if request.method != "POST":
        return page()
    form = request.form
    try:
        if can_invite and form.get("action") in ("invite", "cancel_invitation"):
            from kiosk.device_transport.enrollment import Invitation

            with database:
                database.execute("BEGIN IMMEDIATE")
                actor = managed_actor()
                actor.check(database, admin=True)
                if form["action"] == "cancel_invitation":
                    enrollment.cancel(Invitation(form["ticket"], 0, "", form["invitation_token"]))
                    return redirect(url_for("admin.pair_screen"))
                if form.get("match") != "yes":
                    abort(400)
                issued = enrollment.issue_for_screen(database, actor, form["ticket"], form["proof"],
                                                     group=destination(), name=form.get("name"), mode=form.get("mode"),
                                                     language=form.get("language"), volume=form.get("volume", type=int))
                return page(issued=issued), 200, {"Cache-Control": "no-store"}
        if form.get("action") == "review":
            enrollment.reserve_review(request.remote_addr or "unknown", binding)
            qr = request.files.get("qr") or request.files.get("gallery")
            review = enrollment.review(database, binding, form.get("code", "").strip(), read(qr.stream) if qr else None)
            return page(review=review)
        if form.get("action") != "approve" or form.get("match") != "yes":
            abort(400)
        with database:
            database.execute("BEGIN IMMEDIATE")
            check(database)
            target = destination()
            device = enrollment.approve(database, binding, g.admin_user["id"], form.get("review"),
                                        name=form.get("name"), mode="management" if workstation else form.get("mode"), language=form.get("language"),
                                        volume=form.get("volume", type=int))
            if target:
                feeds.move_screen(database, device, target)
        if g.get("group_feeds"):
            flash("group.bound" if workstation else "group.connected")
            return redirect(url_for("admin.sessions" if workstation else "admin.admin_events"))
        flash("pair.approved")
        return redirect(url_for("admin.screen_status", assign=device))
    except RegistrationError as error:
        if str(error) == "rate_limited":
            return security_error("security.too_many_attempts", 429, 300)
        message = {"invalid_qr": "pair.qr_error", "verification_mismatch": "pair.mismatch",
                   "invalid_code": "pair.code_error", "request_closed": "pair.closed"}.get(str(error), "screens.invalid")
        return page(error=message), 400
