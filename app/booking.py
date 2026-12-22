"""Timetable, booking, payments: the pages customers and front-desk staff use."""
from datetime import date, datetime, timedelta

from flask import (Blueprint, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from . import db
from .auth import is_local_path, roles_required

bp = Blueprint("booking", __name__)

STATUSES = ["confirmed", "completed", "cancelled", "no_show"]
LENGTHS = [60, 90, 120, 150, 180]
PAGE_SIZE = 50
# Sort keys of the bookings list. Only these fixed column names reach ORDER BY.
BOOKING_SORTS = {"start": "start_time", "pitch": "pitch_name",
                 "customer": "customer_name", "price": "total_price",
                 "status": "status", "created": "created_at"}


def parse_date(text, default=None):
    """Read a yyyy-mm-dd date. Years far outside the data count as invalid, so
    adding or subtracting a day can never overflow."""
    try:
        day = datetime.strptime(text or "", "%Y-%m-%d").date()
    except ValueError:
        return default
    return day if 2000 <= day.year <= 2100 else default


def page_number():
    """Read ?page= and keep it in a range that MySQL accepts as an OFFSET."""
    return min(max(request.args.get("page", 1, type=int), 1), 1_000_000)


def to_minutes(value):
    """MySQL TIME values arrive as timedelta."""
    return int(value.total_seconds()) // 60


def opening_hours():
    row = db.query_one("SELECT MIN(start_time) AS open_at, MAX(end_time) AS close_at"
                       " FROM price_rules")
    if not row or row["open_at"] is None:
        return 6 * 60, 23 * 60
    return to_minutes(row["open_at"]), to_minutes(row["close_at"])


def is_staff():
    return session.get("role") in ("admin", "staff")


@bp.route("/")
def home():
    if session.get("role") == "admin":
        return redirect(url_for("reports.dashboard"))
    return redirect(url_for("booking.schedule"))


@bp.route("/schedule")
def schedule():
    """Timetable of one day: a column per pitch, a row per half hour."""
    day = parse_date(request.args.get("date"), date.today())
    start = datetime.combine(day, datetime.min.time())
    pitches = db.query(
        "SELECT p.pitch_id, p.pitch_name, p.status, t.type_name"
        " FROM pitches p JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id"
        " ORDER BY t.players_per_side, p.pitch_name")
    if is_staff():
        bookings = db.query(
            "SELECT booking_id, pitch_id, customer_name, start_time, end_time, status"
            " FROM v_booking_details"
            " WHERE start_time >= %s AND start_time < %s AND status <> 'cancelled'",
            (start, start + timedelta(days=1)))
    else:       # customers only learn that a time is taken, not by whom
        bookings = db.query(
            "SELECT pitch_id, start_time, end_time FROM v_public_schedule"
            " WHERE start_time >= %s AND start_time < %s",
            (start, start + timedelta(days=1)))

    open_at, close_at = opening_hours()
    slots = [start + timedelta(minutes=m) for m in range(open_at, close_at, 30)]
    taken = {(b["pitch_id"], b["start_time"]): b for b in bookings}
    now = datetime.now()
    rows = []
    skip = {p["pitch_id"]: 0 for p in pitches}
    for slot in slots:
        cells = []
        for pitch in pitches:
            pid = pitch["pitch_id"]
            booking = taken.get((pid, slot))
            if booking:
                span = int((booking["end_time"] - booking["start_time"]).total_seconds()) // 1800
                skip[pid] = span - 1
                cells.append({"kind": "booked", "span": span, "booking": booking})
            elif skip[pid] > 0:
                skip[pid] -= 1                  # covered by the booking above
            else:
                free = (pitch["status"] == "active" and slot > now
                        and slot <= start + timedelta(minutes=close_at - 60))
                cells.append({"kind": "free" if free else "closed",
                              "pitch_id": pid, "start": slot})
        rows.append({"slot": slot, "cells": cells})
    return render_template("schedule.html", day=day, pitches=pitches, rows=rows,
                           previous=day - timedelta(days=1),
                           following=day + timedelta(days=1), staff=is_staff())


def booking_times(form):
    """Read date, start time and length from a form. Returns (start, end)."""
    day = parse_date(form.get("date"))
    if day is None:
        raise ValueError("date")
    start = datetime.combine(day, datetime.strptime(form.get("time", ""), "%H:%M").time())
    minutes = int(form.get("minutes", "0"))
    if minutes not in LENGTHS:
        raise ValueError("length")
    return start, start + timedelta(minutes=minutes)


@bp.route("/book", methods=["GET", "POST"])
@roles_required("admin", "staff", "customer")
def book():
    if request.method == "POST":
        try:
            start, end = booking_times(request.form)
            pitch_id = int(request.form.get("pitch_id", ""))
            customer_id = None
            if is_staff():
                customer_id = int(request.form.get("customer", "").split("|")[0])
        except ValueError:
            flash("Please fill in the pitch, date, time, length"
                  + (" and customer." if is_staff() else "."), "error")
        else:
            try:
                row = db.call("sp_create_booking", session["user_id"], customer_id,
                              pitch_id, start, end)[0]
                flash("Booking %d is confirmed. Price: %s ₫."
                      % (row["booking_id"], "{:,.0f}".format(row["total_price"])), "ok")
                if is_staff():
                    return redirect(url_for("booking.detail",
                                            booking_id=row["booking_id"]))
                return redirect(url_for("booking.my_bookings"))
            except db.MySQLError as error:
                flash(db.friendly(error), "error")

    values = request.form if request.method == "POST" else request.args
    open_at, close_at = opening_hours()
    times = ["%02d:%02d" % (m // 60, m % 60) for m in range(open_at, close_at - 30, 30)]
    pitches = db.query(
        "SELECT p.pitch_id, p.pitch_name, t.type_name FROM pitches p"
        " JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id"
        " WHERE p.status = 'active' ORDER BY t.players_per_side, p.pitch_name")
    customers = []
    if is_staff():
        customers = db.query("SELECT customer_id, full_name, phone FROM v_customers"
                             " ORDER BY full_name")
    return render_template("book.html", values=values, times=times, pitches=pitches,
                           lengths=LENGTHS, customers=customers, staff=is_staff())


@bp.route("/price")
@roles_required("admin", "staff", "customer")
def price():
    """Price of a booking that is being filled in (called by the booking form)."""
    try:
        start, end = booking_times(request.args)
        pitch_id = int(request.args.get("pitch_id", ""))
        row = db.query_one("SELECT fn_booking_price(%s, %s, %s) AS price",
                           (pitch_id, start, end))
        return jsonify(price=float(row["price"]))
    except ValueError:
        return jsonify(error="Choose a pitch, date, time and length.")
    except db.MySQLError as error:
        return jsonify(error=db.friendly(error))


@bp.route("/my-bookings")
@roles_required("customer")
def my_bookings():
    rows = db.call("sp_my_bookings", session["user_id"])
    return render_template("my_bookings.html", rows=rows, now=datetime.now())


@bp.route("/bookings")
@roles_required("admin", "staff")
def bookings():
    """List of bookings with filters, sorting and pages."""
    args = request.args
    where, params = [], []
    customer_id = args.get("customer_id", type=int)
    date_from = parse_date(args.get("date_from"))
    date_to = parse_date(args.get("date_to"))
    if customer_id is None and "date_from" not in args:
        date_from = date.today()              # default view: from today on
    if date_from:
        where.append("start_time >= %s")
        params.append(date_from)
    if date_to:
        where.append("start_time < %s")
        params.append(date_to + timedelta(days=1))
    if customer_id is not None:
        where.append("customer_id = %s")
        params.append(customer_id)
    if args.get("pitch_id", type=int):
        where.append("pitch_id = %s")
        params.append(args.get("pitch_id", type=int))
    if args.get("status") in STATUSES:
        where.append("status = %s")
        params.append(args["status"])
    if args.get("q", "").strip():
        where.append("customer_name LIKE %s")
        params.append("%" + args["q"].strip() + "%")
    condition = " WHERE " + " AND ".join(where) if where else ""

    sort = args.get("sort") if args.get("sort") in BOOKING_SORTS else "start"
    direction = "DESC" if args.get("dir") == "desc" else "ASC"
    page = page_number()
    total = db.query_one("SELECT COUNT(*) AS n FROM v_booking_details" + condition,
                         params)["n"]
    rows = db.query(
        "SELECT booking_id, pitch_name, customer_id, customer_name, start_time,"
        " end_time, status, total_price, amount_paid FROM v_booking_details"
        + condition
        + " ORDER BY %s %s, booking_id LIMIT %%s OFFSET %%s"
        % (BOOKING_SORTS[sort], direction),
        params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    pitches = db.query("SELECT pitch_id, pitch_name FROM pitches ORDER BY pitch_name")
    return render_template(
        "bookings.html", rows=rows, total=total, page=page,
        pages=max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1), pitches=pitches,
        statuses=STATUSES, sort=sort, direction=direction.lower(),
        date_from=date_from, date_to=date_to)


@bp.route("/bookings/<int:booking_id>")
@roles_required("admin", "staff")
def detail(booking_id):
    booking = db.query_one("SELECT * FROM v_booking_details WHERE booking_id = %s",
                           (booking_id,))
    if not booking:
        abort(404, "There is no booking with that number.")
    payments = db.query(
        "SELECT payment_id, amount, method, payment_type, paid_at FROM payments"
        " WHERE booking_id = %s ORDER BY paid_at, payment_id", (booking_id,))
    return render_template("booking_detail.html", b=booking, payments=payments,
                           due=booking["total_price"] - booking["amount_paid"],
                           started=booking["start_time"] <= datetime.now())


def back_to(default):
    """Where to go after an action: the page named in the form, if it is local."""
    target = request.form.get("next", "")
    if is_local_path(target):
        return redirect(target)
    return redirect(default)


@bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@roles_required("admin", "staff", "customer")
def cancel(booking_id):
    try:
        refunded = db.call("sp_cancel_booking", session["user_id"], booking_id)[0]["refunded"]
        if refunded:
            flash("Booking %d is cancelled. Refund: %s ₫."
                  % (booking_id, "{:,.0f}".format(refunded)), "ok")
        else:
            flash("Booking %d is cancelled. No refund is due." % booking_id, "ok")
    except db.MySQLError as error:
        flash(db.friendly(error), "error")
    if is_staff():
        return back_to(url_for("booking.detail", booking_id=booking_id))
    return redirect(url_for("booking.my_bookings"))


@bp.route("/bookings/<int:booking_id>/pay", methods=["POST"])
@roles_required("admin", "staff")
def pay(booking_id):
    try:
        amount = float(request.form.get("amount", "").replace(",", ""))
        row = db.call("sp_record_payment", session["user_id"], booking_id, amount,
                      request.form.get("method", ""))[0]
        flash("Payment recorded. Balance due: %s ₫."
              % "{:,.0f}".format(row["balance_due"]), "ok")
    except ValueError:
        flash("The amount must be a number.", "error")
    except db.MySQLError as error:
        flash(db.friendly(error), "error")
    return redirect(url_for("booking.detail", booking_id=booking_id))


@bp.route("/bookings/<int:booking_id>/status", methods=["POST"])
@roles_required("admin", "staff")
def set_status(booking_id):
    try:
        db.call("sp_set_booking_status", session["user_id"], booking_id,
                request.form.get("status", ""))
        flash("Booking %d is updated." % booking_id, "ok")
    except db.MySQLError as error:
        flash(db.friendly(error), "error")
    return redirect(url_for("booking.detail", booking_id=booking_id))
