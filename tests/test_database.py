"""Tests of the database itself: constraints, triggers, procedures, security
and reports. Run from the project folder:

    python -m unittest discover -v
"""
import threading
import unittest
from datetime import datetime, timedelta

import pymysql

from tests.helpers import (MONDAY, PASSWORD, SATURDAY, TEST_PITCH, at, cleanup,
                           connect, error_code, error_text, fixtures, one, run, soon)

SIGNAL, DUPLICATE, CHECK = 1644, 1062, 3819
FK_PARENT_MISSING, FK_CHILD_EXISTS = 1452, 1451
TABLE_DENIED, COLUMN_DENIED, ROUTINE_DENIED = 1142, 1143, 1370


def setUpModule():
    global admin, staff, customer, F
    admin, staff, customer = connect("admin"), connect("staff"), connect("customer")
    F = fixtures(admin)


def tearDownModule():
    cleanup(admin)
    for conn in (admin, staff, customer):
        conn.close()


def insert_booking(start, end, status="confirmed", pitch_id=None, price=300000):
    """Insert a booking directly as admin. Returns its id."""
    run(admin, "INSERT INTO bookings (pitch_id, customer_id, start_time, end_time,"
               " status, total_price) VALUES (%s, %s, %s, %s, %s, %s)",
        (pitch_id or F["pitch_id"], F["customer_a"], start, end, status, price))
    return one(admin, "SELECT LAST_INSERT_ID() AS id")["id"]


def book(conn, actor, customer_id, start, end, pitch_id=None):
    return one(conn, "CALL sp_create_booking(%s, %s, %s, %s, %s)",
               (actor, customer_id, pitch_id or F["pitch_id"], start, end))


class Base(unittest.TestCase):
    def setUp(self):
        # Every test starts with an empty test pitch.
        run(admin, "DELETE y FROM payments y JOIN bookings b ON b.booking_id = y.booking_id"
                   " WHERE b.pitch_id = %s", (F["pitch_id"],))
        run(admin, "DELETE FROM bookings WHERE pitch_id = %s", (F["pitch_id"],))
        run(admin, "UPDATE pitches SET status = 'active' WHERE pitch_id = %s",
            (F["pitch_id"],))


class Constraints(Base):
    def insert_error(self, start, end, price=300000):
        return error_code(admin, "INSERT INTO bookings (pitch_id, customer_id, start_time,"
                                 " end_time, total_price) VALUES (%s, %s, %s, %s, %s)",
                          (F["pitch_id"], F["customer_a"], start, end, price))

    def test_booking_must_last_60_to_180_minutes(self):
        self.assertEqual(self.insert_error(at(MONDAY, 10), at(MONDAY, 10, 30)), CHECK)
        self.assertEqual(self.insert_error(at(MONDAY, 10), at(MONDAY, 13, 30)), CHECK)

    def test_booking_must_start_on_the_hour_or_half_hour(self):
        self.assertEqual(self.insert_error(at(MONDAY, 10, 15), at(MONDAY, 11, 15)), CHECK)

    def test_booking_end_after_start_and_price_not_negative(self):
        self.assertEqual(self.insert_error(at(MONDAY, 11), at(MONDAY, 10)), CHECK)
        self.assertEqual(self.insert_error(at(MONDAY, 10), at(MONDAY, 11), -1), CHECK)

    def test_foreign_keys(self):
        self.assertEqual(error_code(
            admin, "INSERT INTO bookings (pitch_id, customer_id, start_time, end_time,"
                   " total_price) VALUES (999999, %s, %s, %s, 1)",
            (F["customer_a"], at(MONDAY, 10), at(MONDAY, 11))), FK_PARENT_MISSING)
        insert_booking(at(MONDAY, 10), at(MONDAY, 11))
        self.assertEqual(error_code(admin, "DELETE FROM pitches WHERE pitch_id = %s",
                                    (F["pitch_id"],)), FK_CHILD_EXISTS)
        self.assertEqual(error_code(admin, "DELETE FROM customers WHERE customer_id = %s",
                                    (F["customer_a"],)), FK_CHILD_EXISTS)

    def test_unique_names(self):
        self.assertEqual(error_code(admin, "INSERT INTO pitches (pitch_name, pitch_type_id)"
                                           " SELECT pitch_name, pitch_type_id FROM pitches"
                                           " WHERE pitch_id = %s", (F["pitch_id"],)), DUPLICATE)
        self.assertEqual(error_code(admin, "CALL sp_create_user('zz_test_staff', %s,"
                                           " 'staff', 'Copy')", (PASSWORD,)), DUPLICATE)

    def test_other_checks(self):
        self.assertEqual(error_code(admin, "UPDATE price_rules SET price_per_hour = 0"
                                           " LIMIT 1"), CHECK)
        self.assertEqual(error_code(admin, "UPDATE customers SET email = 'not-an-email'"
                                           " WHERE customer_id = %s", (F["customer_a"],)), CHECK)
        booking = insert_booking(at(MONDAY, 10), at(MONDAY, 11))
        self.assertEqual(error_code(admin, "INSERT INTO payments (booking_id, amount, method,"
                                           " payment_type) VALUES (%s, 0, 'cash', 'deposit')",
                                    (booking,)), CHECK)
        self.assertIsNotNone(error_code(admin, "INSERT INTO payments (booking_id, amount,"
                                               " method, payment_type) VALUES (%s, 1000,"
                                               " 'bitcoin', 'deposit')", (booking,)))

    def test_short_password_is_refused(self):
        self.assertEqual(error_code(admin, "CALL sp_create_user('zz_test_short', 'abc',"
                                           " 'staff', 'Short')"), SIGNAL)
        self.assertEqual(error_code(admin, "CALL sp_create_user('zz_test_nullpw', NULL,"
                                           " 'staff', 'NullPw')"), SIGNAL)


class OverlapTrigger(Base):
    def test_same_time_is_refused(self):
        insert_booking(at(MONDAY, 18), at(MONDAY, 19, 30))
        with self.assertRaises(pymysql.MySQLError) as caught:
            insert_booking(at(MONDAY, 18), at(MONDAY, 19, 30))
        self.assertEqual(caught.exception.args[0], SIGNAL)
        self.assertIn("already booked", caught.exception.args[1])

    def test_partial_overlap_is_refused_both_ways(self):
        insert_booking(at(MONDAY, 18), at(MONDAY, 19, 30))
        for start, end in (((17, 0), (18, 30)), ((19, 0), (20, 0)), ((18, 30), (19, 30)),
                           ((16, 30), (19, 30))):
            with self.assertRaises(pymysql.MySQLError):
                insert_booking(at(MONDAY, *start), at(MONDAY, *end))

    def test_back_to_back_and_other_pitch_are_allowed(self):
        insert_booking(at(MONDAY, 18), at(MONDAY, 19, 30))
        insert_booking(at(MONDAY, 19, 30), at(MONDAY, 21))      # starts when the first ends
        insert_booking(at(MONDAY, 16, 30), at(MONDAY, 18))      # ends when the first starts
        other = one(admin, "SELECT pitch_id FROM pitches WHERE pitch_name = 'Pitch A1'")
        free_day = datetime(2031, 6, 2)
        booking = insert_booking(at(free_day, 18), at(free_day, 19), pitch_id=other["pitch_id"])
        run(admin, "DELETE FROM bookings WHERE booking_id = %s", (booking,))

    def test_cancelled_booking_frees_the_time(self):
        first = insert_booking(at(MONDAY, 18), at(MONDAY, 19, 30))
        run(admin, "UPDATE bookings SET status = 'cancelled' WHERE booking_id = %s", (first,))
        self.assertIsNotNone(one(admin, "SELECT cancelled_at FROM bookings WHERE"
                                        " booking_id = %s", (first,))["cancelled_at"])
        insert_booking(at(MONDAY, 18), at(MONDAY, 19, 30))
        # The cancelled one cannot be reopened on top of the new one.
        self.assertEqual(error_code(admin, "UPDATE bookings SET status = 'confirmed'"
                                           " WHERE booking_id = %s", (first,)), SIGNAL)

    def test_moving_a_booking_onto_another_is_refused(self):
        insert_booking(at(MONDAY, 18), at(MONDAY, 19))
        second = insert_booking(at(MONDAY, 20), at(MONDAY, 21))
        self.assertEqual(error_code(
            admin, "UPDATE bookings SET start_time = %s, end_time = %s WHERE booking_id = %s",
            (at(MONDAY, 18, 30), at(MONDAY, 19, 30), second)), SIGNAL)
        run(admin, "UPDATE bookings SET start_time = %s, end_time = %s WHERE booking_id = %s",
            (at(MONDAY, 19), at(MONDAY, 20), second))           # a free time is fine

    def test_two_people_booking_at_the_same_moment(self):
        """Eight connections try to book the same time together: one wins."""
        results = []

        def attempt():
            conn = connect("customer")
            try:
                book(conn, F["user_a"], None, at(MONDAY, 20), at(MONDAY, 21))
                results.append("ok")
            except pymysql.MySQLError as error:
                results.append(error.args[1])
            finally:
                conn.close()

        threads = [threading.Thread(target=attempt) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(one(admin, "SELECT COUNT(*) AS n FROM bookings WHERE pitch_id = %s",
                             (F["pitch_id"],))["n"], 1)


class PriceRules(Base):
    def price(self, start, end):
        return one(admin, "SELECT fn_booking_price(%s, %s, %s) AS p",
                   (F["pitch_id"], start, end))["p"]

    def test_price_follows_the_rules(self):
        self.assertEqual(self.price(at(MONDAY, 10), at(MONDAY, 11)), 300000)       # off-peak
        self.assertEqual(self.price(at(MONDAY, 18), at(MONDAY, 19, 30)), 750000)   # peak
        self.assertEqual(self.price(at(SATURDAY, 10), at(SATURDAY, 12)), 800000)   # weekend
        # 15:30 to 17:00 crosses from 300,000 to 500,000 per hour.
        self.assertEqual(self.price(at(MONDAY, 15, 30), at(MONDAY, 17)), 650000)

    def test_closed_hours_have_no_price(self):
        self.assertEqual(error_code(admin, "SELECT fn_booking_price(%s, %s, %s)",
                                    (F["pitch_id"], at(MONDAY, 5), at(MONDAY, 6, 30))), SIGNAL)
        self.assertEqual(error_code(admin, "SELECT fn_booking_price(%s, %s, %s)",
                                    (F["pitch_id"], at(MONDAY, 22, 30), at(MONDAY, 23, 30))),
                         SIGNAL)
        self.assertEqual(error_code(admin, "SELECT fn_booking_price(%s, %s, %s)",
                                    (F["pitch_id"], at(MONDAY, 12), at(MONDAY, 10))), SIGNAL)

    def test_overlapping_price_rule_is_refused(self):
        rule = one(admin, "SELECT * FROM price_rules LIMIT 1")
        self.assertEqual(error_code(
            admin, "INSERT INTO price_rules (pitch_type_id, day_type, start_time, end_time,"
                   " price_per_hour) VALUES (%s, %s, '07:00', '09:00', 1000)",
            (rule["pitch_type_id"], rule["day_type"])), SIGNAL)


class BookingProcedures(Base):
    def test_customer_books_and_price_is_calculated(self):
        row = book(customer, F["user_a"], None, at(MONDAY, 18), at(MONDAY, 19, 30))
        self.assertEqual(row["total_price"], 750000)
        saved = one(admin, "SELECT * FROM bookings WHERE booking_id = %s", (row["booking_id"],))
        self.assertEqual((saved["customer_id"], saved["status"], saved["created_by"]),
                         (F["customer_a"], "confirmed", F["user_a"]))

    def test_rules_of_create_booking(self):
        text = lambda *args: error_text(customer, "CALL sp_create_booking(%s, %s, %s, %s, %s)", args)
        self.assertIn("future", text(F["user_a"], None, F["pitch_id"],
                                     datetime(2020, 1, 6, 10), datetime(2020, 1, 6, 11)))
        self.assertIn("own account", text(F["user_a"], F["customer_b"], F["pitch_id"],
                                          at(MONDAY, 10), at(MONDAY, 11)))
        self.assertIn("closed", text(F["user_a"], None, F["pitch_id"],
                                     at(MONDAY, 4), at(MONDAY, 5)))
        self.assertIn("Unknown", text(987654, None, F["pitch_id"], at(MONDAY, 10), at(MONDAY, 11)))
        book(customer, F["user_a"], None, at(MONDAY, 10), at(MONDAY, 11))
        self.assertIn("already booked", text(F["user_b"], None, F["pitch_id"],
                                             at(MONDAY, 10, 30), at(MONDAY, 11, 30)))
        run(admin, "UPDATE pitches SET status = 'maintenance' WHERE pitch_id = %s",
            (F["pitch_id"],))
        self.assertIn("maintenance", text(F["user_a"], None, F["pitch_id"],
                                          at(MONDAY, 14), at(MONDAY, 15)))
        self.assertEqual(one(admin, "SELECT COUNT(*) AS n FROM bookings WHERE pitch_id = %s",
                             (F["pitch_id"],))["n"], 1)      # failed calls left nothing behind

    def test_staff_books_for_a_customer(self):
        row = book(staff, F["staff_id"], F["customer_b"], at(MONDAY, 9), at(MONDAY, 10))
        saved = one(admin, "SELECT * FROM bookings WHERE booking_id = %s", (row["booking_id"],))
        self.assertEqual((saved["customer_id"], saved["created_by"]),
                         (F["customer_b"], F["staff_id"]))

    def test_payments(self):
        booking = book(staff, F["staff_id"], F["customer_a"], at(MONDAY, 18), at(MONDAY, 19))
        bid = booking["booking_id"]                                  # price 500,000
        pay = lambda amount: one(staff, "CALL sp_record_payment(%s, %s, %s, 'cash')",
                                 (F["staff_id"], bid, amount))
        self.assertEqual(pay(150000)["balance_due"], 350000)
        self.assertEqual(error_code(staff, "CALL sp_record_payment(%s, %s, 400000, 'cash')",
                                    (F["staff_id"], bid)), SIGNAL)       # more than is owed
        self.assertEqual(pay(350000)["balance_due"], 0)
        types = [r["payment_type"] for r in run(admin, "SELECT payment_type FROM payments"
                                                       " WHERE booking_id = %s ORDER BY payment_id", (bid,))]
        self.assertEqual(types, ["deposit", "balance"])
        self.assertEqual(one(staff, "SELECT amount_paid FROM v_booking_details"
                                    " WHERE booking_id = %s", (bid,))["amount_paid"], 500000)
        # A customer account may not record payments, even through the admin connection.
        self.assertIn("Only staff", error_text(admin, "CALL sp_record_payment(%s, %s, 1000, 'cash')",
                                               (F["user_a"], bid)))

    def test_cancel_early_gives_a_refund(self):
        bid = book(staff, F["staff_id"], F["customer_a"], at(MONDAY, 18), at(MONDAY, 19))["booking_id"]
        run(staff, "CALL sp_record_payment(%s, %s, 150000, 'transfer')", (F["staff_id"], bid))
        self.assertIn("not your booking", error_text(
            customer, "CALL sp_cancel_booking(%s, %s)", (F["user_b"], bid)))
        refunded = one(customer, "CALL sp_cancel_booking(%s, %s)", (F["user_a"], bid))["refunded"]
        self.assertEqual(refunded, 150000)
        refund = one(admin, "SELECT * FROM payments WHERE booking_id = %s"
                            " AND payment_type = 'refund'", (bid,))
        self.assertEqual((refund["amount"], refund["method"]), (150000, "transfer"))
        self.assertEqual(one(admin, "SELECT status FROM bookings WHERE booking_id = %s",
                             (bid,))["status"], "cancelled")
        self.assertIn("Only a confirmed", error_text(
            customer, "CALL sp_cancel_booking(%s, %s)", (F["user_a"], bid)))
        self.assertIn("cancelled booking", error_text(
            staff, "CALL sp_record_payment(%s, %s, 1000, 'cash')", (F["staff_id"], bid)))

    def test_cancel_late_gives_no_refund(self):
        start = soon()
        bid = book(staff, F["staff_id"], F["customer_a"], start,
                   start + timedelta(hours=1))["booking_id"]
        run(staff, "CALL sp_record_payment(%s, %s, 100000, 'cash')", (F["staff_id"], bid))
        refunded = one(staff, "CALL sp_cancel_booking(%s, %s)", (F["staff_id"], bid))["refunded"]
        self.assertEqual(refunded, 0)
        self.assertEqual(one(admin, "SELECT COUNT(*) AS n FROM payments WHERE booking_id = %s",
                             (bid,))["n"], 1)

    def test_closing_a_booking(self):
        future = book(staff, F["staff_id"], F["customer_a"], at(MONDAY, 18), at(MONDAY, 19))
        self.assertIn("before it starts", error_text(
            staff, "CALL sp_set_booking_status(%s, %s, 'completed')",
            (F["staff_id"], future["booking_id"])))
        yesterday = datetime.combine(datetime.now().date() - timedelta(days=1), datetime.min.time())
        played = insert_booking(at(yesterday, 10), at(yesterday, 11))
        self.assertIn("completed or no_show", error_text(
            staff, "CALL sp_set_booking_status(%s, %s, 'cancelled')", (F["staff_id"], played)))
        run(staff, "CALL sp_set_booking_status(%s, %s, 'no_show')", (F["staff_id"], played))
        self.assertEqual(one(admin, "SELECT status FROM bookings WHERE booking_id = %s",
                             (played,))["status"], "no_show")
        self.assertIn("Only a confirmed", error_text(
            staff, "CALL sp_set_booking_status(%s, %s, 'completed')", (F["staff_id"], played)))

    def test_my_bookings_shows_only_own(self):
        book(customer, F["user_a"], None, at(MONDAY, 10), at(MONDAY, 11))
        book(customer, F["user_b"], None, at(MONDAY, 12), at(MONDAY, 13))
        mine = run(customer, "CALL sp_my_bookings(%s)", (F["user_a"],))
        self.assertEqual([r["start_time"] for r in mine], [at(MONDAY, 10)])


class AuditLog(Base):
    def log(self, table, record_id):
        return run(admin, "SELECT action, app_user_id, db_user, old_values, new_values"
                          " FROM audit_log WHERE table_name = %s AND record_id = %s"
                          " ORDER BY log_id", (table, record_id))

    def test_booking_changes_are_logged_with_the_user(self):
        run(staff, "SET @app_user_id = %s", (F["staff_id"],))
        bid = book(staff, F["staff_id"], F["customer_a"], at(MONDAY, 18), at(MONDAY, 19))["booking_id"]
        run(staff, "CALL sp_record_payment(%s, %s, 100000, 'cash')", (F["staff_id"], bid))
        run(staff, "CALL sp_cancel_booking(%s, %s)", (F["staff_id"], bid))
        entries = self.log("bookings", bid)
        self.assertEqual([e["action"] for e in entries], ["INSERT", "UPDATE"])
        self.assertEqual(entries[1]["app_user_id"], F["staff_id"])
        self.assertTrue(entries[1]["db_user"].startswith("fb_staff@"))
        self.assertIn('"status": "confirmed"', entries[1]["old_values"])
        self.assertIn('"status": "cancelled"', entries[1]["new_values"])
        payments = run(admin, "SELECT payment_id FROM payments WHERE booking_id = %s", (bid,))
        self.assertEqual(len(payments), 2)                              # deposit and refund
        for p in payments:
            self.assertEqual(len(self.log("payments", p["payment_id"])), 1)
        run(admin, "DELETE FROM payments WHERE booking_id = %s", (bid,))
        run(admin, "DELETE FROM bookings WHERE booking_id = %s", (bid,))
        self.assertEqual(self.log("bookings", bid)[-1]["action"], "DELETE")

    def test_price_and_user_changes_are_logged_without_passwords(self):
        rule = one(admin, "SELECT price_rule_id, price_per_hour FROM price_rules LIMIT 1")
        run(admin, "UPDATE price_rules SET price_per_hour = price_per_hour + 1000"
                   " WHERE price_rule_id = %s", (rule["price_rule_id"],))
        run(admin, "UPDATE price_rules SET price_per_hour = %s WHERE price_rule_id = %s",
            (rule["price_per_hour"], rule["price_rule_id"]))
        self.assertGreaterEqual(len(self.log("price_rules", rule["price_rule_id"])), 2)
        run(admin, "CALL sp_set_password(%s, %s)", (F["staff_id"], PASSWORD + "x"))
        run(admin, "CALL sp_set_password(%s, %s)", (F["staff_id"], PASSWORD))
        entry = self.log("users", F["staff_id"])[-1]
        self.assertIn('"password_changed": true', entry["new_values"])
        self.assertNotIn("hash", entry["new_values"])

    def test_log_is_partitioned_by_year(self):
        plan = one(admin, "EXPLAIN SELECT COUNT(*) FROM audit_log"
                          " WHERE logged_at >= '2025-03-01' AND logged_at < '2025-04-01'")
        self.assertEqual(plan["partitions"], "p2025")


class Security(Base):
    def test_customer_account_is_limited(self):
        for sql in ("SELECT * FROM users", "SELECT * FROM customers", "SELECT * FROM bookings",
                    "SELECT * FROM payments", "SELECT * FROM audit_log",
                    "SELECT * FROM v_customers", "SELECT * FROM v_booking_details",
                    "UPDATE pitches SET status = 'active'", "DELETE FROM price_rules",
                    "INSERT INTO bookings (pitch_id, customer_id, start_time, end_time,"
                    " total_price) VALUES (1, 1, '2031-01-06 10:00', '2031-01-06 11:00', 0)"):
            self.assertEqual(error_code(customer, sql), TABLE_DENIED, sql)
        for sql in ("CALL sp_record_payment(1, 1, 1000, 'cash')",
                    "CALL sp_create_user('zz_test_x', 'password123', 'admin', 'X')",
                    "CALL sp_set_password(1, 'password123')",
                    "CALL sp_save_customer(NULL, 'ZZ Test X', NULL, NULL)",
                    "SELECT fn_decrypt_phone(0x00)"):
            self.assertEqual(error_code(customer, sql), ROUTINE_DENIED, sql)
        columns = run(customer, "SELECT * FROM v_public_schedule LIMIT 1")[0].keys()
        self.assertEqual(sorted(columns), ["end_time", "pitch_id", "start_time"])
        # Passing the id of a staff member does not give staff rights.
        self.assertIn("only act for a customer", error_text(
            customer, "CALL sp_create_booking(%s, %s, %s, %s, %s)",
            (F["staff_id"], F["customer_b"], F["pitch_id"], at(MONDAY, 10), at(MONDAY, 11))))
        bid = book(staff, F["staff_id"], F["customer_b"], at(MONDAY, 12), at(MONDAY, 13))["booking_id"]
        self.assertIn("only act for a customer", error_text(
            customer, "CALL sp_cancel_booking(%s, %s)", (F["staff_id"], bid)))

    def test_staff_account_is_limited(self):
        for sql in ("SELECT * FROM users", "SELECT * FROM audit_log",
                    "SELECT * FROM daily_pitch_stats", "SELECT * FROM v_monthly_revenue",
                    "DELETE FROM bookings", "DELETE FROM payments",
                    "UPDATE price_rules SET price_per_hour = 1",
                    "UPDATE bookings SET total_price = 0", "INSERT INTO pitches"
                    " (pitch_name, pitch_type_id) VALUES ('ZZ Test Hack', 1)"):
            self.assertEqual(error_code(staff, sql), TABLE_DENIED, sql)
        self.assertEqual(error_code(staff, "SELECT phone_enc FROM customers"), COLUMN_DENIED)
        for sql in ("CALL sp_create_user('zz_test_x', 'password123', 'admin', 'X')",
                    "CALL sp_set_password(1, 'password123')",
                    "CALL sp_refresh_daily_stats('2026-01-01', '2026-01-02')"):
            self.assertEqual(error_code(staff, sql), ROUTINE_DENIED, sql)
        self.assertTrue(run(staff, "SELECT * FROM v_customers LIMIT 1"))

    def test_admin_account_stays_inside_the_database(self):
        self.assertEqual(error_code(admin, "SELECT user FROM mysql.user"), TABLE_DENIED)
        self.assertIsNotNone(error_code(admin, "CREATE USER 'zz_test_hacker'@'localhost'"))
        self.assertIsNotNone(error_code(admin, "GRANT SELECT ON football_booking.users"
                                               " TO 'fb_customer'@'localhost'"))
        self.assertIsNotNone(error_code(admin, "CREATE DATABASE zz_test_other"))

    def test_passwords_are_salted_hashes(self):
        rows = run(admin, "SELECT password_salt, password_hash FROM users"
                          " WHERE username LIKE 'zz\\_test\\_cust%%'")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertRegex(row["password_hash"], "^[0-9a-f]{64}$")
            self.assertNotIn(PASSWORD, row["password_hash"])
        # Same password, different salt, different hash.
        self.assertNotEqual(rows[0]["password_hash"], rows[1]["password_hash"])

    def test_login(self):
        ok = run(customer, "CALL sp_login(%s, %s)", ("zz_test_cust_a", PASSWORD))
        self.assertEqual((len(ok), ok[0]["role"], ok[0]["customer_id"]),
                         (1, "customer", F["customer_a"]))
        self.assertNotIn("password_hash", ok[0])
        self.assertEqual(run(customer, "CALL sp_login(%s, %s)", ("zz_test_cust_a", "wrong")), ())
        for attack in ("' OR '1'='1", "zz_test_cust_a' -- ", "admin'; DROP TABLE users; -- "):
            self.assertEqual(run(customer, "CALL sp_login(%s, %s)", (attack, attack)), ())
        run(admin, "UPDATE users SET is_active = 0 WHERE user_id = %s", (F["user_b"],))
        self.assertEqual(run(customer, "CALL sp_login(%s, %s)", ("zz_test_cust_b", PASSWORD)), ())
        run(admin, "UPDATE users SET is_active = 1 WHERE user_id = %s", (F["user_b"],))

    def test_phone_numbers_are_encrypted(self):
        raw = one(admin, "SELECT phone_enc FROM customers WHERE customer_id = %s",
                  (F["customer_a"],))["phone_enc"]
        self.assertNotIn(b"0900000001", raw)
        self.assertEqual(one(staff, "SELECT phone FROM v_customers WHERE customer_id = %s",
                             (F["customer_a"],))["phone"], "0900000001")
        other = connect("staff")
        run(other, "SET @app_key = 'a wrong key'")
        self.assertIsNone(one(other, "SELECT phone FROM v_customers WHERE customer_id = %s",
                              (F["customer_a"],))["phone"])
        run(other, "SET @app_key = NULL")
        self.assertEqual(error_code(other, "CALL sp_save_customer(NULL, 'ZZ Test No Key',"
                                           " '0900000009', NULL)"), SIGNAL)
        run(other, "SET @app_key = ''")
        self.assertEqual(error_code(other, "CALL sp_save_customer(NULL, 'ZZ Test Empty Key',"
                                           " '0900000009', NULL)"), SIGNAL)
        other.close()
        self.assertEqual(error_code(staff, "CALL sp_save_customer(NULL, 'ZZ Test Bad Phone',"
                                           " 'abc', NULL)"), SIGNAL)


class Reports(Base):
    def test_summary_table_matches_the_bookings(self):
        run(admin, "CALL sp_refresh_daily_stats('2026-03-01', '2026-03-31')")
        summary = one(admin, "SELECT SUM(bookings_count) AS n, SUM(revenue) AS revenue,"
                             " SUM(hours_booked) AS hours, SUM(cancelled_count) AS cancelled"
                             " FROM daily_pitch_stats WHERE stat_date BETWEEN '2026-03-01'"
                             " AND '2026-03-31'")
        live = one(admin, "SELECT SUM(status IN ('confirmed', 'completed')) AS n,"
                          " SUM(IF(status IN ('confirmed', 'completed'), total_price, 0)) AS revenue,"
                          " SUM(IF(status IN ('confirmed', 'completed'),"
                          "        TIMESTAMPDIFF(MINUTE, start_time, end_time), 0)) / 60 AS hours,"
                          " SUM(status = 'cancelled') AS cancelled FROM bookings"
                          " WHERE start_time >= '2026-03-01' AND start_time < '2026-04-01'")
        self.assertGreater(summary["n"], 1000)
        for key in ("n", "revenue", "hours", "cancelled"):
            self.assertEqual(float(summary[key]), float(live[key]), key)

    def test_monthly_view_window_functions(self):
        rows = run(admin, "SELECT * FROM v_monthly_revenue WHERE stat_year = 2025"
                          " ORDER BY stat_month")
        self.assertEqual(len(rows), 12)
        running = 0
        for i, row in enumerate(rows):
            running += row["revenue"]
            self.assertEqual(row["revenue_ytd"], running)
            if i:
                self.assertEqual(row["previous_revenue"], rows[i - 1]["revenue"])
                expected = 100 * (row["revenue"] - rows[i - 1]["revenue"]) / rows[i - 1]["revenue"]
                self.assertAlmostEqual(float(row["change_pct"]), float(expected), delta=0.06)
        december_2024 = one(admin, "SELECT revenue FROM v_monthly_revenue"
                                   " WHERE stat_year = 2024 AND stat_month = 12")["revenue"]
        self.assertEqual(rows[0]["previous_revenue"], december_2024)

    def test_rank_views(self):
        pitches = run(admin, "SELECT revenue, revenue_rank FROM v_pitch_yearly_rank"
                             " WHERE stat_year = 2025 ORDER BY revenue_rank")
        self.assertEqual(pitches[0]["revenue_rank"], 1)
        self.assertEqual([p["revenue"] for p in pitches],
                         sorted((p["revenue"] for p in pitches), reverse=True))
        top = run(admin, "SELECT * FROM v_customer_yearly_rank WHERE booking_year = 2025"
                         " AND spending_rank <= 3 ORDER BY spending_rank")
        check = one(admin, "SELECT SUM(total_price) AS s FROM bookings WHERE customer_id = %s"
                           " AND start_time >= '2025-01-01' AND start_time < '2026-01-01'"
                           " AND status IN ('confirmed', 'completed')", (top[0]["customer_id"],))
        self.assertEqual(top[0]["spending"], check["s"])

    def test_daily_view_moving_average(self):
        rows = run(admin, "SELECT * FROM v_daily_revenue WHERE stat_date BETWEEN"
                          " '2025-06-01' AND '2025-06-10' ORDER BY stat_date")
        week = [float(r["revenue"]) for r in rows[3:10]]
        self.assertAlmostEqual(float(rows[9]["revenue_7day_avg"]), sum(week) / 7, delta=1)


if __name__ == "__main__":
    unittest.main()
