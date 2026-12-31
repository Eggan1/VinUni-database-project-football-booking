"""Entities management: customers (staff and admin); pitches, price rules,
user accounts and the audit log (admin only)."""
from datetime import date, timedelta
from urllib.parse import urlsplit

from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   session, url_for)

from . import db
from .auth import roles_required
from .booking import page_number, parse_date

bp = Blueprint("manage", __name__)
PAGE_SIZE = 50


def sort_of(allowed, default):
    """Read ?sort= and ?dir= and return (key, column, direction). Only column
    names from the fixed list `allowed` can reach the ORDER BY clause."""
    key = request.args.get("sort")
    if key not in allowed:
        key = default
    direction = "DESC" if request.args.get("dir") == "desc" else "ASC"
    return key, allowed[key], direction


def field(name, label, kind="text", value="", options=None, required=True, help=""):
    return {"name": name, "label": label, "kind": kind, "value": value,
            "options": options or [], "required": required, "help": help}


def show_form(title, fields, back):
    """Fill the fields with what the user just typed (after an error) and show them."""
    if request.method == "POST":
        for f in fields:
            if f["kind"] != "password":
                f["value"] = request.form.get(f["name"], "")
    return render_template("form.html", title=title, fields=fields, back=back)


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------
CUSTOMER_SORTS = {"name": "full_name", "email": "email", "since": "created_at",
                  "id": "customer_id"}


@bp.route("/customers")
@roles_required("admin", "staff")
def customers():
    q = request.args.get("q", "").strip()
    account = request.args.get("account", "")
    where, params = [], []
    if q:
        where.append("(full_name LIKE %s OR email LIKE %s OR phone LIKE %s)")
        params += ["%" + q + "%"] * 3
    if account == "yes":
        where.append("user_id IS NOT NULL")
    elif account == "no":
        where.append("user_id IS NULL")
    condition = " WHERE " + " AND ".join(where) if where else ""
    key, column, direction = sort_of(CUSTOMER_SORTS, "name")
    page = page_number()
    total = db.query_one("SELECT COUNT(*) AS n FROM v_customers" + condition, params)["n"]
    rows = db.query(
        "SELECT customer_id, full_name, phone, email, username, created_at"
        " FROM v_customers" + condition
        + " ORDER BY %s %s, customer_id LIMIT %%s OFFSET %%s" % (column, direction),
        params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    return render_template("customers.html", rows=rows, total=total, page=page,
                           pages=max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1),
                           sort=key, direction=direction.lower())


def customer_fields(row=None):
    row = row or {}
    return [field("full_name", "Full name", value=row.get("full_name", "")),
            field("phone", "Phone", value=row.get("phone") or "", required=False,
                  help="8 to 15 digits. Stored encrypted."),
            field("email", "Email", "email", row.get("email") or "", required=False)]


@bp.route("/customers/new", methods=["GET", "POST"])
@roles_required("admin", "staff")
def customer_new():
    if request.method == "POST":
        try:
            db.call("sp_save_customer", None, request.form.get("full_name", ""),
                    request.form.get("phone", ""), request.form.get("email", ""))
            flash("Customer added.", "ok")
            return redirect(url_for("manage.customers"))
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    return show_form("New customer", customer_fields(), url_for("manage.customers"))


@bp.route("/customers/<int:customer_id>/edit", methods=["GET", "POST"])
@roles_required("admin", "staff")
def customer_edit(customer_id):
    row = db.query_one("SELECT * FROM v_customers WHERE customer_id = %s", (customer_id,))
    if not row:
        abort(404, "There is no customer with that number.")
    if request.method == "POST":
        try:
            db.call("sp_save_customer", customer_id, request.form.get("full_name", ""),
                    request.form.get("phone", ""), request.form.get("email", ""))
            flash("Customer saved.", "ok")
            return redirect(url_for("manage.customers"))
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    return show_form("Edit customer: " + row["full_name"], customer_fields(row),
                     url_for("manage.customers"))


@bp.route("/customers/<int:customer_id>/delete", methods=["POST"])
@roles_required("admin", "staff")
def customer_delete(customer_id):
    try:
        db.execute("DELETE FROM customers WHERE customer_id = %s", (customer_id,))
        flash("Customer deleted.", "ok")
    except db.MySQLError as error:
        if error.args and error.args[0] in db.ROW_IN_USE:
            flash("This customer has bookings, so it cannot be deleted.", "error")
        else:
            flash(db.friendly(error), "error")
    return redirect(url_for("manage.customers"))


# ---------------------------------------------------------------------------
# Pitches
# ---------------------------------------------------------------------------
PITCH_SORTS = {"name": "p.pitch_name", "type": "t.players_per_side",
               "surface": "p.surface", "status": "p.status"}


def pitch_type_options():
    return [(str(r["pitch_type_id"]), r["type_name"]) for r in db.query(
        "SELECT pitch_type_id, type_name FROM pitch_types ORDER BY players_per_side")]


@bp.route("/pitches")
@roles_required("admin")
def pitches():
    where, params = [], []
    if request.args.get("q", "").strip():
        where.append("p.pitch_name LIKE %s")
        params.append("%" + request.args["q"].strip() + "%")
    if request.args.get("type", type=int):
        where.append("p.pitch_type_id = %s")
        params.append(request.args.get("type", type=int))
    if request.args.get("status") in ("active", "maintenance"):
        where.append("p.status = %s")
        params.append(request.args["status"])
    key, column, direction = sort_of(PITCH_SORTS, "name")
    rows = db.query(
        "SELECT p.pitch_id, p.pitch_name, t.type_name, p.surface, p.status"
        " FROM pitches p JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id"
        + (" WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY %s %s, p.pitch_name" % (column, direction), params)
    return render_template("pitches.html", rows=rows, types=pitch_type_options(),
                           sort=key, direction=direction.lower())


def pitch_fields(row=None):
    row = row or {}
    return [field("pitch_name", "Pitch name", value=row.get("pitch_name", "")),
            field("pitch_type_id", "Type", "select", str(row.get("pitch_type_id", "")),
                  pitch_type_options()),
            field("surface", "Surface", "select", row.get("surface", "artificial"),
                  [("artificial", "artificial"), ("natural", "natural")]),
            field("status", "Status", "select", row.get("status", "active"),
                  [("active", "active"), ("maintenance", "maintenance")],
                  help="A pitch under maintenance cannot be booked.")]


def pitch_values():
    form = request.form
    return (form.get("pitch_name", "").strip(), form.get("pitch_type_id", ""),
            form.get("surface", ""), form.get("status", ""))


@bp.route("/pitches/new", methods=["GET", "POST"])
@roles_required("admin")
def pitch_new():
    if request.method == "POST":
        try:
            db.execute("INSERT INTO pitches (pitch_name, pitch_type_id, surface, status)"
                       " VALUES (%s, %s, %s, %s)", pitch_values())
            flash("Pitch added.", "ok")
            return redirect(url_for("manage.pitches"))
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    return show_form("New pitch", pitch_fields(), url_for("manage.pitches"))


@bp.route("/pitches/<int:pitch_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def pitch_edit(pitch_id):
    row = db.query_one("SELECT * FROM pitches WHERE pitch_id = %s", (pitch_id,))
    if not row:
        abort(404, "There is no pitch with that number.")
    if request.method == "POST":
        try:
            db.execute("UPDATE pitches SET pitch_name = %s, pitch_type_id = %s,"
                       " surface = %s, status = %s WHERE pitch_id = %s",
                       pitch_values() + (pitch_id,))
            flash("Pitch saved.", "ok")
            return redirect(url_for("manage.pitches"))
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    return show_form("Edit pitch: " + row["pitch_name"], pitch_fields(row),
                     url_for("manage.pitches"))


@bp.route("/pitches/<int:pitch_id>/delete", methods=["POST"])
@roles_required("admin")
def pitch_delete(pitch_id):
    try:
        db.execute("DELETE FROM pitches WHERE pitch_id = %s", (pitch_id,))
        flash("Pitch deleted.", "ok")
    except db.MySQLError as error:
        if error.args and error.args[0] in db.ROW_IN_USE:
            flash("This pitch has bookings, so it cannot be deleted."
                  " Set its status to maintenance instead.", "error")
        else:
            flash(db.friendly(error), "error")
    return redirect(url_for("manage.pitches"))


# ---------------------------------------------------------------------------
# Price rules
# ---------------------------------------------------------------------------
PRICE_SORTS = {"type": "t.players_per_side", "day": "r.day_type",
               "from": "r.start_time", "price": "r.price_per_hour"}


@bp.route("/prices")
@roles_required("admin")
def prices():
    where, params = [], []
    if request.args.get("type", type=int):
        where.append("r.pitch_type_id = %s")
        params.append(request.args.get("type", type=int))
    if request.args.get("day") in ("weekday", "weekend"):
        where.append("r.day_type = %s")
        params.append(request.args["day"])
    key, column, direction = sort_of(PRICE_SORTS, "type")
    rows = db.query(
        "SELECT r.price_rule_id, t.type_name, r.day_type, r.start_time, r.end_time,"
        " r.price_per_hour FROM price_rules r"
        " JOIN pitch_types t ON t.pitch_type_id = r.pitch_type_id"
        + (" WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY %s %s, t.players_per_side, r.day_type, r.start_time"
        % (column, direction), params)
    return render_template("prices.html", rows=rows, types=pitch_type_options(),
                           sort=key, direction=direction.lower())


def price_fields(row=None):
    row = row or {}

    def hm(value):
        if value is None:
            return ""
        minutes = int(value.total_seconds()) // 60
        return "%02d:%02d" % (minutes // 60, minutes % 60)

    return [field("pitch_type_id", "Pitch type", "select",
                  str(row.get("pitch_type_id", "")), pitch_type_options()),
            field("day_type", "Days", "select", row.get("day_type", "weekday"),
                  [("weekday", "weekday (Mon to Fri)"), ("weekend", "weekend (Sat, Sun)")]),
            field("start_time", "From", "time", hm(row.get("start_time"))),
            field("end_time", "To", "time", hm(row.get("end_time")),
                  help="Rules for the same pitch type and days must not overlap."),
            field("price_per_hour", "Price per hour (₫)", "number",
                  "%d" % row["price_per_hour"] if row else "")]


def price_values():
    form = request.form
    return (form.get("pitch_type_id", ""), form.get("day_type", ""),
            form.get("start_time", ""), form.get("end_time", ""),
            form.get("price_per_hour", ""))


@bp.route("/prices/new", methods=["GET", "POST"])
@roles_required("admin")
def price_new():
    if request.method == "POST":
        try:
            db.execute("INSERT INTO price_rules (pitch_type_id, day_type, start_time,"
                       " end_time, price_per_hour) VALUES (%s, %s, %s, %s, %s)",
                       price_values())
            flash("Price rule added.", "ok")
            return redirect(url_for("manage.prices"))
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    return show_form("New price rule", price_fields(), url_for("manage.prices"))


@bp.route("/prices/<int:rule_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def price_edit(rule_id):
    row = db.query_one("SELECT * FROM price_rules WHERE price_rule_id = %s", (rule_id,))
    if not row:
        abort(404, "There is no price rule with that number.")
    if request.method == "POST":
        try:
            db.execute("UPDATE price_rules SET pitch_type_id = %s, day_type = %s,"
                       " start_time = %s, end_time = %s, price_per_hour = %s"
                       " WHERE price_rule_id = %s", price_values() + (rule_id,))
            flash("Price rule saved. Existing bookings keep their old price.", "ok")
            return redirect(url_for("manage.prices"))
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    return show_form("Edit price rule", price_fields(row), url_for("manage.prices"))


@bp.route("/prices/<int:rule_id>/delete", methods=["POST"])
@roles_required("admin")
def price_delete(rule_id):
    try:
        db.execute("DELETE FROM price_rules WHERE price_rule_id = %s", (rule_id,))
        flash("Price rule deleted. The centre is now closed during those hours.", "ok")
    except db.MySQLError as error:
        flash(db.friendly(error), "error")
    return redirect(url_for("manage.prices"))


# ---------------------------------------------------------------------------
# User accounts
# ---------------------------------------------------------------------------
USER_SORTS = {"username": "username", "name": "full_name", "role": "role",
              "since": "created_at"}
ROLES = [("staff", "staff"), ("admin", "admin")]


@bp.route("/users")
@roles_required("admin")
def users():
    where, params = [], []
    q = request.args.get("q", "").strip()
    if q:
        where.append("(username LIKE %s OR full_name LIKE %s)")
        params += ["%" + q + "%"] * 2
    if request.args.get("role") in ("admin", "staff", "customer"):
        where.append("role = %s")
        params.append(request.args["role"])
    condition = " WHERE " + " AND ".join(where) if where else ""
    key, column, direction = sort_of(USER_SORTS, "username")
    page = page_number()
    total = db.query_one("SELECT COUNT(*) AS n FROM users" + condition, params)["n"]
    # The password columns are never selected.
    rows = db.query(
        "SELECT user_id, username, full_name, role, is_active, created_at FROM users"
        + condition
        + " ORDER BY %s %s, user_id LIMIT %%s OFFSET %%s" % (column, direction),
        params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    return render_template("users.html", rows=rows, total=total, page=page,
                           pages=max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1),
                           sort=key, direction=direction.lower())


@bp.route("/users/new", methods=["GET", "POST"])
@roles_required("admin")
def user_new():
    if request.method == "POST":
        role = request.form.get("role", "")
        try:
            if role not in ("admin", "staff"):
                raise ValueError
            db.call("sp_create_user", request.form.get("username", ""),
                    request.form.get("password", ""), role,
                    request.form.get("full_name", ""))
            flash("User added.", "ok")
            return redirect(url_for("manage.users"))
        except ValueError:
            flash("Choose the role staff or admin.", "error")
        except db.MySQLError as error:
            flash(db.friendly(error), "error")
    fields = [field("username", "User name", help="At least 3 characters."),
              field("full_name", "Full name"),
              field("role", "Role", "select", "staff", ROLES,
                    help="Customers create their own account on the Register page."),
              field("password", "Password", "password", help="At least 8 characters.")]
    return show_form("New user", fields, url_for("manage.users"))


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def user_edit(user_id):
    row = db.query_one("SELECT user_id, username, full_name, role FROM users"
                       " WHERE user_id = %s", (user_id,))
    if not row:
        abort(404, "There is no user with that number.")
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        conn = db.get_db()
        try:
            if not full_name:
                raise ValueError
            # One transaction: a refused password must not leave a changed name.
            conn.begin()
            db.execute("UPDATE users SET full_name = %s WHERE user_id = %s",
                       (full_name, user_id))
            if request.form.get("password"):
                db.call("sp_set_password", user_id, request.form["password"])
            conn.commit()
            flash("User saved.", "ok")
            return redirect(url_for("manage.users"))
        except ValueError:
            flash("The name cannot be empty.", "error")
        except db.MySQLError as error:
            conn.rollback()
            flash(db.friendly(error), "error")
    fields = [field("full_name", "Full name", value=row["full_name"]),
              field("password", "New password", "password", required=False,
                    help="Leave empty to keep the current password.")]
    return show_form("Edit user: " + row["username"], fields, url_for("manage.users"))


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@roles_required("admin")
def user_toggle(user_id):
    if user_id == session["user_id"]:
        flash("You cannot deactivate your own account.", "error")
    else:
        db.execute("UPDATE users SET is_active = 1 - is_active WHERE user_id = %s",
                   (user_id,))
        flash("User updated.", "ok")
    # Back to the same filtered list, but only if the request came from this site.
    referrer = request.referrer or ""
    if urlsplit(referrer).netloc == request.host:
        return redirect(referrer)
    return redirect(url_for("manage.users"))


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------
AUDIT_TABLES = ["bookings", "payments", "price_rules", "pitches", "users"]


@bp.route("/audit")
@roles_required("admin")
def audit():
    args = request.args
    # A date range is always applied, so MySQL reads only the partitions
    # (years) that the range touches.
    date_from = parse_date(args.get("date_from"), date.today() - timedelta(days=7))
    date_to = parse_date(args.get("date_to"), date.today())
    where = ["a.logged_at >= %s", "a.logged_at < %s"]
    params = [date_from, date_to + timedelta(days=1)]
    if args.get("table") in AUDIT_TABLES:
        where.append("a.table_name = %s")
        params.append(args["table"])
    if args.get("action") in ("INSERT", "UPDATE", "DELETE"):
        where.append("a.action = %s")
        params.append(args["action"])
    if args.get("record_id", type=int):
        where.append("a.record_id = %s")
        params.append(args.get("record_id", type=int))
    condition = " WHERE " + " AND ".join(where)
    page = page_number()
    total = db.query_one("SELECT COUNT(*) AS n FROM audit_log a" + condition, params)["n"]
    rows = db.query(
        "SELECT a.log_id, a.logged_at, a.table_name, a.action, a.record_id,"
        " u.username, a.db_user, a.old_values, a.new_values"
        " FROM audit_log a LEFT JOIN users u ON u.user_id = a.app_user_id"
        + condition + " ORDER BY a.logged_at DESC, a.log_id DESC LIMIT %s OFFSET %s",
        params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    return render_template("audit.html", rows=rows, total=total, page=page,
                           pages=max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1),
                           tables=AUDIT_TABLES, date_from=date_from, date_to=date_to)
