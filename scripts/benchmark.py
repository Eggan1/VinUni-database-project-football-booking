"""Measure the effect of each tuning step and write docs/performance.md.

    python scripts/benchmark.py

For every case the same question is asked twice, before and after the tuning
step, and the script records the execution plan (EXPLAIN) and the median time
of 30 runs. Indexes that are dropped for a "before" measurement are always
created again, so the database ends in its tuned state.
"""
import os
import statistics
import sys
import time
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, connect_role, load_env  # noqa: E402

RUNS = 30
OUT = os.path.join(ROOT, "docs", "performance.md")


def run(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def median_ms(conn, sql):
    run(conn, sql)                                    # warm the buffer pool
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        run(conn, sql)
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times)


def plan(conn, sql):
    """The rows of EXPLAIN as short text lines."""
    lines = []
    for row in run(conn, "EXPLAIN " + sql):
        parts = ["table %s" % row["table"], "type %s" % row["type"],
                 "key %s" % (row["key"] or "none"), "rows %s" % row["rows"]]
        if row.get("partitions") and "," not in row["partitions"]:
            parts.append("partitions %s" % row["partitions"])
        elif row.get("partitions"):
            parts.append("partitions %d of them" % (row["partitions"].count(",") + 1))
        if row["Extra"]:
            parts.append(row["Extra"])
        lines.append("; ".join(parts))
    return lines


def measure(conn, sql):
    return {"sql": sql, "plan": plan(conn, sql), "ms": median_ms(conn, sql)}


def has_index(conn, table, name):
    return bool(run(conn, "SHOW INDEX FROM %s WHERE Key_name = '%s'" % (table, name)))


def index_case(conn, title, why, table, name, columns, sql):
    """Before = without the index, after = with it."""
    if has_index(conn, table, name):
        run(conn, "DROP INDEX %s ON %s" % (name, table))
    try:
        before = measure(conn, sql)
    finally:
        run(conn, "CREATE INDEX %s ON %s (%s)" % (name, table, columns))
        run(conn, "ANALYZE TABLE %s" % table)
    after = measure(conn, sql)
    step = "`CREATE INDEX %s ON %s (%s)`" % (name, table, columns)
    return {"title": title, "why": why, "step": step, "before": before, "after": after}


def main():
    conn = connect_role(load_env(), "admin")
    cases = []

    cases.append(index_case(
        conn, "Timetable of one day",
        "The timetable page asks for all bookings of one day on all pitches. The"
        " only index on the start time was (pitch_id, start_time),"
        " which starts with the pitch, so MySQL could not jump to the day.",
        "bookings", "idx_bookings_start_status", "start_time, status",
        "SELECT pitch_id, start_time, end_time FROM bookings"
        " WHERE start_time >= '2026-06-13' AND start_time < '2026-06-14'"
        " AND status <> 'cancelled'"))

    cases.append(index_case(
        conn, "Money received in one month, by method",
        "Used by the reports page. Without an index on paid_at every payment is"
        " read. The new index also holds the other three columns the query needs"
        " (a covering index), so the table itself is not touched.",
        "payments", "idx_payments_paid_at", "paid_at, method, payment_type, amount",
        "SELECT method, SUM(IF(payment_type = 'refund', -amount, amount)) AS net"
        " FROM payments WHERE paid_at >= '2026-05-01' AND paid_at < '2026-06-01'"
        " GROUP BY method"))

    live = ("SELECT YEAR(start_time) AS y, MONTH(start_time) AS m,"
            " SUM(status IN ('confirmed', 'completed')) AS bookings,"
            " SUM(IF(status IN ('confirmed', 'completed'), total_price, 0)) AS revenue"
            " FROM bookings GROUP BY YEAR(start_time), MONTH(start_time)")
    cases.append({
        "title": "Monthly revenue report",
        "why": "The report needs totals for every month of every year. Calculating"
               " them from the bookings table reads every booking each time the page"
               " opens. The summary table daily_pitch_stats holds one row per pitch"
               " per day, and the view v_monthly_revenue reads that instead.",
        "step": "Summary table `daily_pitch_stats`, kept up to date by"
                " `sp_refresh_daily_stats`",
        "before": measure(conn, live),
        "after": measure(conn, "SELECT * FROM v_monthly_revenue")})

    month = (" WHERE logged_at >= '2026-11-01' AND logged_at < '2026-12-01'"
             " GROUP BY table_name, action")
    run(conn, "DROP TABLE IF EXISTS audit_log_flat")
    run(conn, "CREATE TABLE audit_log_flat LIKE audit_log")
    run(conn, "ALTER TABLE audit_log_flat REMOVE PARTITIONING")
    try:
        run(conn, "INSERT INTO audit_log_flat SELECT * FROM audit_log")
        run(conn, "ANALYZE TABLE audit_log_flat")
        cases.append({
            "title": "Audit log of one month",
            "why": "The audit log only grows and is almost always read for a recent"
                   " period. It is partitioned by year, so a question about one month"
                   " reads one partition. The \"before\" side is a copy of the same"
                   " rows in a table without partitions, made only for this test.",
            "step": "`PARTITION BY RANGE COLUMNS (logged_at)`, one partition per year",
            "before": measure(conn, "SELECT table_name, action, COUNT(*) FROM audit_log_flat" + month),
            "after": measure(conn, "SELECT table_name, action, COUNT(*) FROM audit_log" + month)})
    finally:
        run(conn, "DROP TABLE IF EXISTS audit_log_flat")

    overlap = ("SELECT EXISTS (SELECT 1 FROM bookings WHERE pitch_id = 1"
               " AND status <> 'cancelled' AND start_time < '2031-01-06 19:30'%s"
               " AND end_time > '2031-01-06 18:00') AS taken")
    cases.append({
        "title": "Overlap check of a new booking",
        "why": "The trigger that refuses double bookings runs this check for every"
               " new booking. Written the plain way, it has to look at every earlier"
               " booking of the pitch when the time is free. Because a booking is at"
               " most 180 minutes long (a check constraint), only bookings that start"
               " in the 180 minutes before can overlap. Adding that bound lets the"
               " index (pitch_id, start_time) go straight to those few rows.",
        "step": "Rewrite the query: add `start_time > new start - 180 minutes`",
        "before": measure(conn, overlap % ""),
        "after": measure(conn, overlap % " AND start_time > '2031-01-06 18:00' - INTERVAL 180 MINUTE")})

    rows = {t: run(conn, "SELECT COUNT(*) AS n FROM %s" % t)[0]["n"]
            for t in ("bookings", "payments", "audit_log", "daily_pitch_stats")}
    version = run(conn, "SELECT VERSION() AS v")[0]["v"]
    conn.close()

    out = ["# Performance tuning: before and after", "",
           "Written by `scripts/benchmark.py` on %s, MySQL %s." % (date.today().isoformat(), version),
           "Each time is the median of %d runs on a laptop, in milliseconds. The times"
           " change a little from run to run and from machine to machine; the plans"
           " and the row counts do not." % RUNS, "",
           "Rows in the database: " + ", ".join("%s %s" % (t, "{:,}".format(n)) for t, n in rows.items()) + ".",
           "", "## Summary", "",
           "| Case | Tuning step | Before (ms) | After (ms) | Faster |", "|---|---|---:|---:|---:|"]
    for c in cases:
        out.append("| %s | %s | %.2f | %.2f | %.0f times |" % (
            c["title"], c["step"], c["before"]["ms"], c["after"]["ms"],
            c["before"]["ms"] / max(c["after"]["ms"], 0.001)))
    for i, c in enumerate(cases, 1):
        out += ["", "## %d. %s" % (i, c["title"]), "", c["why"], "", "Tuning step: %s" % c["step"], ""]
        for label in ("before", "after"):
            side = c[label]
            out += ["**%s:** %.2f ms" % (label.capitalize(), side["ms"]), "",
                    "```sql", side["sql"], "```", "", "Execution plan:", ""]
            out += ["- " + line for line in side["plan"]]
            out.append("")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(out).rstrip() + "\n")
    print("Wrote %s" % os.path.relpath(OUT, ROOT))
    for c in cases:
        print("  %-42s %8.2f ms -> %6.2f ms" % (c["title"], c["before"]["ms"], c["after"]["ms"]))


if __name__ == "__main__":
    main()
