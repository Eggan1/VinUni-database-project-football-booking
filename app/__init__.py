"""Football Pitch Booking System: the Flask web site."""
import hmac
import secrets
from datetime import date, datetime, timedelta

from flask import Flask, abort, render_template, request, session, url_for

from scripts.common import load_env
from . import db


def create_app():
    app = Flask(__name__)
    env = load_env()
    if not env.get("FB_CUSTOMER_PASSWORD"):
        raise SystemExit("No .env file with database passwords was found."
                         " Run:  python scripts/setup_db.py")
    app.config.update(
        ENV_VALUES=env,
        SECRET_KEY=env["FLASK_SECRET_KEY"],
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )
    app.teardown_appcontext(db.close_db)

    # --- CSRF: every form carries a token that must match the session -------
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf") or ""
            # Compared as bytes: compare_digest() refuses non-ASCII text.
            if not sent or not hmac.compare_digest(sent.encode(), expected.encode()):
                abort(400, "The form has expired. Go back, reload the page and try again.")

    app.jinja_env.globals["csrf_token"] = csrf_token

    def url_with(**changes):
        """URL of the current page with some query values replaced (sorting, pages)."""
        args = request.args.to_dict()
        args.update(changes)
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    app.jinja_env.globals["url_with"] = url_with
    app.jinja_env.globals["today"] = date.today

    # --- formatting ------------------------------------------------------------
    @app.template_filter("money")
    def money(value):
        return "{:,.0f} ₫".format(value or 0)

    @app.template_filter("dt")
    def dt(value, fmt="%a %d %b %Y, %H:%M"):
        return value.strftime(fmt) if isinstance(value, (datetime, date)) else (value or "")

    @app.template_filter("hm")
    def hm(value):
        if isinstance(value, timedelta):           # MySQL TIME comes as timedelta
            minutes = int(value.total_seconds()) // 60
            return "%02d:%02d" % (minutes // 60, minutes % 60)
        return value.strftime("%H:%M") if value else ""

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def http_error(error):
        return render_template("error.html", code=error.code,
                               message=error.description), error.code

    from . import auth, booking, manage, reports
    for module in (auth, booking, manage, reports):
        app.register_blueprint(module.bp)
    return app
