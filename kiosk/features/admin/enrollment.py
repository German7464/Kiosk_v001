from flask import abort, flash, g, redirect, render_template, request, url_for

from kiosk.core.request_security import security_error
from kiosk.database import get_database
from kiosk.features.devices.pairing_qr import read
from kiosk.features.devices.registration import RegistrationError


def pairing_panel(check_owner):
    enrollment = request.environ.get("screen_axis.enrollment")
    if not enrollment or not g.get("management_binding"):
        abort(404)
    database = get_database()
    check_owner(database)
    binding = (*g.management_binding, g.admin_user["id"])
    if request.method != "POST":
        return render_template("admin_pairing.html")
    form = request.form
    try:
        if form.get("action") == "review":
            enrollment.reserve_review(request.remote_addr or "unknown", binding)
            qr = request.files.get("qr")
            review = enrollment.review(database, binding, form.get("code", "").strip(), read(qr.stream) if qr else None)
            return render_template("admin_pairing.html", review=review)
        if form.get("action") != "approve" or form.get("match") != "yes":
            abort(400)
        with database:
            database.execute("BEGIN IMMEDIATE")
            check_owner(database)
            device = enrollment.approve(database, binding, g.admin_user["id"], form.get("review"),
                                        name=form.get("name"), mode=form.get("mode"), language=form.get("language"),
                                        volume=form.get("volume", type=int))
        flash("pair.approved")
        return redirect(url_for("admin.screen_status", assign=device))
    except RegistrationError as error:
        if str(error) == "rate_limited":
            return security_error("security.too_many_attempts", 429, 300)
        message = {"invalid_qr": "pair.qr_error", "verification_mismatch": "pair.mismatch",
                   "invalid_code": "pair.code_error", "request_closed": "pair.closed"}.get(str(error), "screens.invalid")
        return render_template("admin_pairing.html", error=message), 400
