"""Analytics and reporting (admin only)."""
import csv
import io
from datetime import date, timedelta

from flask import Blueprint, Response, render_template, request

from . import db
from .auth import roles_required
from .booking import opening_hours

bp = Blueprint("reports", __name__)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def refresh_recent_stats():
    """Bring the summary table up to date for the last week and all future days.
    Older days do not change any more, so they are not recalculated."""
    last = db.query_one("SELECT DATE(MAX(start_time)) AS d FROM bookings")["d"]
    if last:
        db.call("sp_refresh_daily_stats", date.today() - timedelta(days=7),
                max(last, date.today()))


def chosen_year(years):
    year = request.args.get("year", type=int)
    if year in years:
        return year
    return date.today().year if date.today().year in years else (years[-1] if years else None)


@bp.route("/reports")
@roles_required("admin")
def dashboard():
    refresh_recent_stats()
    annual = db.query("SELECT * FROM v_annual_summary ORDER BY stat_year")
    years = [row["stat_year"] for row in annual]
    year = chosen_year(years)
    if year is None:
        return render_template("reports.html", year=None, years=[])
    first, after = date(year, 1, 1), date(year + 1, 1, 1)
    today = date.today()

    monthly = db.query("SELECT * FROM v_monthly_revenue WHERE stat_year = %s"
                       " ORDER BY stat_month", (year,))
    daily = db.query("SELECT stat_date, revenue, revenue_7day_avg FROM v_daily_revenue"
                     " WHERE stat_date BETWEEN %s AND %s ORDER BY stat_date",
                     (today - timedelta(days=59), today))

    # Utilisation: hours booked out of hours open, for days up to today.
    open_at, close_at = opening_hours()
    hours_open = (close_at - open_at) / 60
    days_open = db.query_one(
        "SELECT COUNT(DISTINCT stat_date) AS n FROM daily_pitch_stats"
        " WHERE stat_date >= %s AND stat_date < %s AND stat_date <= %s",
        (first, after, today))["n"] or 1
    pitches = db.query(
        "SELECT r.pitch_name, r.type_name, r.revenue, r.revenue_rank,"
        " (SELECT SUM(s.hours_booked) FROM daily_pitch_stats s"
        "  WHERE s.pitch_id = r.pitch_id AND s.stat_date >= %s AND s.stat_date < %s"
        "    AND s.stat_date <= %s) AS hours_played"
        " FROM v_pitch_yearly_rank r WHERE r.stat_year = %s ORDER BY r.revenue_rank",
        (first, after, today, year))
    for row in pitches:
        row["utilisation"] = 100 * float(row["hours_played"] or 0) / (hours_open * days_open)

    customers = db.query(
        "SELECT spending_rank, full_name, bookings_count, spending"
        " FROM v_customer_yearly_rank WHERE booking_year = %s AND spending_rank <= 10"
        " ORDER BY spending_rank, full_name", (year,))

    # Average number of bookings that start in each hour, per weekday and per
    # weekend day (a plain count would make weekdays look busier, there are more).
    hours = db.query(
        "SELECT HOUR(start_time) AS hour,"
        " SUM(DAYOFWEEK(start_time) NOT IN (1, 7))"
        "   / NULLIF(COUNT(DISTINCT IF(DAYOFWEEK(start_time) NOT IN (1, 7),"
        "                             DATE(start_time), NULL)), 0) AS weekday,"
        " SUM(DAYOFWEEK(start_time) IN (1, 7))"
        "   / NULLIF(COUNT(DISTINCT IF(DAYOFWEEK(start_time) IN (1, 7),"
        "                             DATE(start_time), NULL)), 0) AS weekend"
        " FROM bookings"
        " WHERE start_time >= %s AND start_time < %s"
        "   AND status IN ('confirmed', 'completed')"
        " GROUP BY HOUR(start_time) ORDER BY hour", (first, after))

    methods = db.query(
        "SELECT method, COUNT(*) AS payments,"
        " SUM(IF(payment_type = 'refund', -amount, amount)) AS net_amount"
        " FROM payments WHERE paid_at >= %s AND paid_at < %s"
        " GROUP BY method ORDER BY net_amount DESC", (first, after))

    summary = next(row for row in annual if row["stat_year"] == year)
    total_hours = sum(float(row["hours_played"] or 0) for row in pitches)
    charts = {
        "monthly": {"labels": [MONTHS[m["stat_month"] - 1] for m in monthly],
                    "values": [float(m["revenue"]) for m in monthly]},
        "daily": {"labels": [d["stat_date"].strftime("%d %b") for d in daily],
                  "revenue": [float(d["revenue"]) for d in daily],
                  "average": [float(d["revenue_7day_avg"]) for d in daily]},
        "hours": {"labels": ["%02d:00" % h["hour"] for h in hours],
                  "weekday": [round(float(h["weekday"] or 0), 2) for h in hours],
                  "weekend": [round(float(h["weekend"] or 0), 2) for h in hours]},
    }
    return render_template(
        "reports.html", year=year, years=years, annual=annual, summary=summary,
        monthly=monthly, months=MONTHS, pitches=pitches, customers=customers,
        methods=methods, charts=charts,
        utilisation=100 * total_hours / (hours_open * days_open * max(len(pitches), 1)))


@bp.route("/reports/monthly.csv")
@roles_required("admin")
def monthly_csv():
    """The monthly report of all years as a CSV file."""
    rows = db.query("SELECT * FROM v_monthly_revenue ORDER BY stat_year, stat_month")
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["year", "month", "bookings", "hours_booked", "revenue",
                     "change_pct", "revenue_year_to_date"])
    for r in rows:
        writer.writerow([r["stat_year"], r["stat_month"], r["bookings_count"],
                         r["hours_booked"], r["revenue"], r["change_pct"],
                         r["revenue_ytd"]])
    return Response(out.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": "attachment; filename=monthly_revenue.csv"})
