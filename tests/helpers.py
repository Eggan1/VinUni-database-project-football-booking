"""Shared pieces of the tests.

The tests run against the real database built by scripts/setup_db.py. They
create their own pitch, customers and users (all named "ZZ Test ..." or
"zz_test...") and delete them again at the end, so the sample data stays as it
was. Only the audit log keeps a trace of the test run, as an audit log should.
"""
import os
import sys
from datetime import datetime, timedelta

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from scripts.common import connect_role, load_env  # noqa: E402

ENV = load_env()
TEST_PITCH = "ZZ Test Pitch"
PASSWORD = "Test#Password1"
MONDAY = datetime(2031, 3, 3)           # a weekday far in the future
SATURDAY = datetime(2031, 3, 8)


def connect(role):
    return connect_role(ENV, role)


def at(day, hour, minute=0):
    return day + timedelta(hours=hour, minutes=minute)


def run(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
        while cur.nextset():
            pass
        return rows


def one(conn, sql, params=()):
    rows = run(conn, sql, params)
    return rows[0] if rows else None


def error_code(conn, sql, params=()):
    """Run a statement that should fail and return the MySQL error number."""
    try:
        run(conn, sql, params)
    except pymysql.MySQLError as error:
        return error.args[0]
    return None


def error_text(conn, sql, params=()):
    try:
        run(conn, sql, params)
    except pymysql.MySQLError as error:
        return error.args[1]
    return None


def soon():
    """A start time that is in the future but less than 24 hours away."""
    now = datetime.now()
    slot = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if 6 <= slot.hour <= 21 and slot.date() == now.date():
        return slot
    tomorrow = now.date() + timedelta(days=1) if now.hour >= 6 else now.date()
    return datetime.combine(tomorrow, datetime.min.time()) + timedelta(hours=6)


def cleanup(admin):
    """Delete everything the tests created."""
    run(admin, "DELETE y FROM payments y JOIN bookings b ON b.booking_id = y.booking_id"
               " JOIN pitches p ON p.pitch_id = b.pitch_id WHERE p.pitch_name LIKE 'ZZ Test%%'")
    run(admin, "DELETE b FROM bookings b JOIN pitches p ON p.pitch_id = b.pitch_id"
               " WHERE p.pitch_name LIKE 'ZZ Test%%'")
    run(admin, "DELETE FROM pitches WHERE pitch_name LIKE 'ZZ Test%%'")
    run(admin, "DELETE FROM customers WHERE full_name LIKE 'ZZ Test%%'")
    run(admin, "DELETE FROM users WHERE username LIKE 'zz\\_test%%'")
    run(admin, "DELETE FROM price_rules WHERE start_time >= '23:00'")


def fixtures(admin):
    """Create the test pitch, one staff user and two customers with accounts."""
    cleanup(admin)
    type_id = one(admin, "SELECT pitch_type_id FROM pitch_types"
                         " WHERE type_name = '5-a-side'")["pitch_type_id"]
    run(admin, "INSERT INTO pitches (pitch_name, pitch_type_id) VALUES (%s, %s)",
        (TEST_PITCH, type_id))
    data = {"pitch_id": one(admin, "SELECT LAST_INSERT_ID() AS id")["id"]}
    data["staff_id"] = one(admin, "CALL sp_create_user(%s, %s, 'staff', %s)",
                           ("zz_test_staff", PASSWORD, "ZZ Test Staff"))["user_id"]
    for key in ("a", "b"):
        row = one(admin, "CALL sp_register_customer(%s, %s, %s, %s, %s)",
                  ("zz_test_cust_" + key, PASSWORD, "ZZ Test Customer " + key.upper(),
                   "0900000001" if key == "a" else "0900000002", None))
        data["user_" + key] = row["user_id"]
        data["customer_" + key] = row["customer_id"]
    return data
