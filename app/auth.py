"""Login, logout, registration and the role check used by every page."""
from functools import wraps

from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   session, url_for)

from . import db

bp = Blueprint("auth", __name__)


def is_local_path(target):
    """True for a path on this site. Browsers read "//host" and "/\\host" as
    another site and drop tabs and line breaks, so all of those are refused."""
    return (target.startswith("/") and not target.startswith("//")
            and "\\" not in target and target.isprintable())


def roles_required(*roles):
    """Allow the page only for the given roles; others go to the login page."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("auth.login", next=request.path))
            if session.get("role") not in roles:
                abort(403, "Your role cannot open this page.")
            return view(*args, **kwargs)
        return wrapped
    return decorator


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        # Always checked with the lowest-privilege account.
        csrf = session.get("csrf")
        session.clear()
        session["csrf"] = csrf
        rows = db.call("sp_login", request.form.get("username", "").strip(),
                       request.form.get("password", ""))
        if rows:
            user = rows[0]
            session.permanent = True
            session.update(user_id=user["user_id"], username=user["username"],
                           role=user["role"], full_name=user["full_name"],
                           customer_id=user["customer_id"])
            target = request.args.get("next", "")
            if not is_local_path(target):
                target = url_for("booking.home")
            return redirect(target)
        flash("Wrong user name or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/register", methods=["GET", "POST"])
def register():
    form = request.form
    if request.method == "POST":
        if form.get("password") != form.get("password2"):
            flash("The two passwords are not the same.", "error")
        else:
            try:
                db.call("sp_register_customer", form.get("username", ""),
                        form.get("password", ""), form.get("full_name", ""),
                        form.get("phone", ""), form.get("email", ""))
                flash("Your account is ready. Please log in.", "ok")
                return redirect(url_for("auth.login"))
            except db.MySQLError as error:
                message = db.friendly(error)
                if error.args and error.args[0] == 1062:
                    message = "That user name or email is already registered."
                flash(message, "error")
    return render_template("register.html", form=form)
