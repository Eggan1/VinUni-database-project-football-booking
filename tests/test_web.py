"""End-to-end tests of the web site with Flask's test client: each test acts
as a visitor, a customer, a staff member or the admin, and checks both the
page and what ended up in the database.

    python -m unittest discover -v
"""
import re
import unittest
from datetime import timedelta

from app import create_app
from tests.helpers import (MONDAY, PASSWORD, TEST_PITCH, at, cleanup, connect, fixtures,
                           one, run)


def setUpModule():
    global admin, F, app
    admin = connect("admin")
    F = fixtures(admin)
    app = create_app()
    app.testing = True


def tearDownModule():
    cleanup(admin)
    admin.close()


class Browser:
    """A visitor with a cookie jar. post() adds the CSRF token like a real form."""

    def __init__(self, username=None, password=PASSWORD):
        self.client = app.test_client()
        if username:
            page = self.post("/login", username=username, password=password)
            assert "Wrong user name" not in page, "login failed for " + username

    def get(self, url):
        response = self.client.get(url, follow_redirects=True)
        self.status = response.status_code
        return response.get_data(as_text=True)

    def post(self, url, **form):
        self.client.get("/login")                       # makes sure a token exists
        with self.client.session_transaction() as session:
            form["csrf_token"] = session["csrf"]
        response = self.client.post(url, data=form, follow_redirects=True)
        self.status = response.status_code
        return response.get_data(as_text=True)


def book_form(day=MONDAY, time="18:00", minutes="90", **extra):
    form = {"pitch_id": str(F["pitch_id"]), "date": day.strftime("%Y-%m-%d"),
            "time": time, "minutes": minutes}
    form.update(extra)
    return form


class Base(unittest.TestCase):
    def setUp(self):
        run(admin, "DELETE y FROM payments y JOIN bookings b ON b.booking_id = y.booking_id"
                   " WHERE b.pitch_id = %s", (F["pitch_id"],))
        run(admin, "DELETE FROM bookings WHERE pitch_id = %s", (F["pitch_id"],))

    def bookings(self):
        return run(admin, "SELECT * FROM bookings WHERE pitch_id = %s ORDER BY booking_id",
                   (F["pitch_id"],))


class Visitor(Base):
    def test_timetable_is_public_but_the_rest_needs_login(self):
        visitor = Browser()
        page = visitor.get("/schedule?date=2026-06-13")
        self.assertEqual(visitor.status, 200)
        self.assertIn("Pitch A1", page)
        self.assertIn("Booked", page)
        self.assertNotIn("/bookings/", page)            # no names, no booking links
        for url in ("/book", "/my-bookings", "/bookings", "/customers", "/reports",
                    "/pitches", "/prices", "/users", "/audit"):
            self.assertIn("<h1>Log in</h1>", visitor.get(url), url)

    def test_login_failures(self):
        visitor = Browser()
        self.assertIn("Wrong user name", visitor.post("/login", username="admin", password="nope"))
        self.assertIn("Wrong user name", visitor.post(
            "/login", username="admin' OR '1'='1' -- ", password="x"))
        self.assertIn("Wrong user name", visitor.post(
            "/login", username="admin", password="' OR '1'='1"))
        self.assertIn("<h1>Log in</h1>", visitor.get("/reports"))

    def test_post_without_csrf_token_is_refused(self):
        client = app.test_client()
        response = client.post("/login", data={"username": "admin", "password": "Admin#2026"})
        self.assertEqual(response.status_code, 400)
        response = client.post("/bookings/1/cancel")
        self.assertEqual(response.status_code, 400)

    def test_non_ascii_csrf_token_is_refused(self):
        client = app.test_client()
        client.get("/login")
        self.assertEqual(client.post("/login", data={"csrf_token": "é"}).status_code, 400)

    def test_login_only_redirects_inside_the_site(self):
        for target, expected in (("/book", "/book"), ("//evil.example", "/"),
                                 ("/\\evil.example", "/"), ("/\t/evil.example", "/"),
                                 ("https://evil.example", "/")):
            client = app.test_client()
            client.get("/login")
            with client.session_transaction() as session:
                token = session["csrf"]
            response = client.post("/login", query_string={"next": target}, data={
                "username": "zz_test_cust_a", "password": PASSWORD, "csrf_token": token})
            self.assertEqual(response.headers["Location"], expected, repr(target))

    def test_extreme_dates_do_not_break_the_timetable(self):
        visitor = Browser()
        for day in ("0001-01-01", "9999-12-31", "banana"):
            visitor.get("/schedule?date=" + day)
            self.assertEqual(visitor.status, 200, day)

    def test_register_then_login(self):
        visitor = Browser()
        form = dict(username="zz_test_new", full_name="ZZ Test New Player",
                    phone="0911222333", email="zz_test_new@example.com",
                    password=PASSWORD, password2=PASSWORD)
        self.assertIn("not the same", visitor.post("/register", **dict(form, password2="other-pass")))
        self.assertIn("at least 8", visitor.post("/register", **dict(form, password="short", password2="short")))
        self.assertIn("8 to 15 digits", visitor.post("/register", **dict(form, phone="12ab")))
        self.assertIn("Your account is ready", visitor.post("/register", **form))
        self.assertIn("already registered", visitor.post("/register", **form))
        self.assertIn("ZZ Test New Player (customer)", Browser("zz_test_new").get("/schedule"))


class Customer(Base):
    def test_book_see_and_cancel(self):
        me = Browser("zz_test_cust_a")
        self.assertIn("Confirm booking", me.get("/book?pitch_id=%d&date=2031-03-03&time=18:00" % F["pitch_id"]))
        page = me.post("/book", **book_form())
        self.assertIn("is confirmed. Price: 750,000", page)
        self.assertIn(TEST_PITCH, page)                              # now on "My bookings"
        saved = self.bookings()
        self.assertEqual((len(saved), saved[0]["customer_id"], saved[0]["created_by"]),
                         (1, F["customer_a"], F["user_a"]))

        # Somebody else wants an overlapping time: the database refuses it.
        other = Browser("zz_test_cust_b")
        self.assertIn("already booked", other.post("/book", **book_form(time="19:00", minutes="60")))
        self.assertEqual(len(self.bookings()), 1)
        self.assertNotIn(TEST_PITCH, other.get("/my-bookings"))      # sees only own bookings
        # ... and cannot cancel a booking that is not theirs.
        self.assertIn("not your booking", other.post("/bookings/%d/cancel" % saved[0]["booking_id"]))

        self.assertIn("is cancelled", me.post("/bookings/%d/cancel" % saved[0]["booking_id"]))
        self.assertEqual(self.bookings()[0]["status"], "cancelled")
        self.assertIn("is confirmed", other.post("/book", **book_form(time="19:00", minutes="60")))

    def test_bad_booking_forms(self):
        me = Browser("zz_test_cust_a")
        self.assertIn("Please fill in", me.post("/book", **book_form(minutes="45")))
        self.assertIn("Please fill in", me.post("/book", **book_form(time="banana")))
        self.assertIn("must be in the future", me.post("/book", **book_form(
            day=MONDAY.replace(year=2020))))
        self.assertIn("closed", me.post("/book", **book_form(time="22:30", minutes="60")))
        # A customer cannot book in another customer's name by adding a field.
        me.post("/book", **book_form(customer="%d | x" % F["customer_b"]))
        self.assertEqual(self.bookings()[0]["customer_id"], F["customer_a"])

    def test_price_preview(self):
        me = Browser("zz_test_cust_a")
        reply = me.get("/price?pitch_id=%d&date=2031-03-03&time=15:30&minutes=90" % F["pitch_id"])
        self.assertIn("650000", reply)

    def test_staff_and_admin_pages_are_forbidden(self):
        me = Browser("zz_test_cust_a")
        for url in ("/bookings", "/customers", "/reports", "/pitches", "/prices", "/users",
                    "/audit", "/bookings/1", "/reports/monthly.csv"):
            me.get(url)
            self.assertEqual(me.status, 403, url)
        me.post("/customers/%d/delete" % F["customer_b"])
        self.assertEqual(me.status, 403)
        me.post("/bookings/1/pay", amount="1000", method="cash")
        self.assertEqual(me.status, 403)


class Staff(Base):
    def test_customers_crud_search_and_sort(self):
        desk = Browser("zz_test_staff")
        self.assertIn("Customer added", desk.post(
            "/customers/new", full_name="ZZ Test <b>Walk-in</b>", phone="0933444555", email=""))
        row = one(admin, "SELECT * FROM v_customers WHERE full_name LIKE 'ZZ Test <b>%%'")
        self.assertEqual(row["phone"], "0933444555")

        page = desk.get("/customers?q=ZZ+Test+%3Cb%3E")
        self.assertIn("ZZ Test &lt;b&gt;Walk-in&lt;/b&gt;", page)      # shown as text, not HTML
        self.assertNotIn("<b>Walk-in</b>", page)
        self.assertIn("0933444555", desk.get("/customers?q=0933444555"))   # search by phone
        self.assertIn("No customers match", desk.get("/customers?q=%27+OR+1%3D1+--+"))
        page = desk.get("/customers?sort=since&dir=desc&q=ZZ+Test")
        self.assertLess(page.index("Walk-in"), page.index("ZZ Test Customer A"))
        self.assertEqual(desk.status, 200)
        desk.get("/customers?sort=full_name%3BDROP+TABLE+users&dir=sideways")
        self.assertEqual(desk.status, 200)                           # unknown sort is ignored

        edit = "/customers/%d/edit" % row["customer_id"]
        self.assertIn("8 to 15 digits", desk.post(edit, full_name="ZZ Test Renamed", phone="x", email=""))
        self.assertIn("Customer saved", desk.post(
            edit, full_name="ZZ Test Renamed", phone="0933444556", email="zz_test_r@example.com"))
        saved = one(admin, "SELECT * FROM v_customers WHERE customer_id = %s", (row["customer_id"],))
        self.assertEqual((saved["full_name"], saved["phone"], saved["email"]),
                         ("ZZ Test Renamed", "0933444556", "zz_test_r@example.com"))

        self.assertIn("Customer deleted", desk.post("/customers/%d/delete" % row["customer_id"]))
        run(admin, "INSERT INTO bookings (pitch_id, customer_id, start_time, end_time, total_price)"
                   " VALUES (%s, %s, %s, %s, 1)",
            (F["pitch_id"], F["customer_b"], at(MONDAY, 8), at(MONDAY, 9)))
        self.assertIn("has bookings", desk.post("/customers/%d/delete" % F["customer_b"]))

    def test_booking_payment_and_cancel(self):
        desk = Browser("zz_test_staff")
        self.assertIn("Please fill in", desk.post("/book", **book_form(customer="nobody")))
        page = desk.post("/book", **book_form(customer="%d | ZZ Test Customer B" % F["customer_b"]))
        self.assertIn("is confirmed", page)
        booking = self.bookings()[0]
        url = "/bookings/%d" % booking["booking_id"]
        self.assertEqual((booking["customer_id"], booking["created_by"]),
                         (F["customer_b"], F["staff_id"]))

        self.assertIn("more than the balance due", desk.post(url + "/pay", amount="800000", method="cash"))
        self.assertIn("must be a number", desk.post(url + "/pay", amount="lots", method="cash"))
        self.assertIn("Balance due: 550,000", desk.post(url + "/pay", amount="200000", method="transfer"))
        self.assertIn("before it starts", desk.post(url + "/status", status="completed"))

        listing = desk.get("/bookings?date_from=2031-03-03&date_to=2031-03-03&status=confirmed&sort=price&dir=desc")
        self.assertIn("ZZ Test Customer B", listing)
        self.assertIn("200,000", listing)
        self.assertNotIn("ZZ Test Customer B", desk.get("/bookings?date_from=2031-03-03&status=completed"))
        self.assertIn("ZZ Test Customer B", desk.get("/schedule?date=2031-03-03"))   # staff see names

        self.assertIn("Refund: 200,000", desk.post(url + "/cancel"))
        log = run(admin, "SELECT a.action, u.username FROM audit_log a LEFT JOIN users u"
                         " ON u.user_id = a.app_user_id WHERE a.table_name = 'bookings'"
                         " AND a.record_id = %s ORDER BY a.log_id", (booking["booking_id"],))
        self.assertEqual([(e["action"], e["username"]) for e in log],
                         [("INSERT", "zz_test_staff"), ("UPDATE", "zz_test_staff")])

    def test_admin_pages_are_forbidden(self):
        desk = Browser("zz_test_staff")
        for url in ("/reports", "/pitches", "/prices", "/users", "/audit", "/users/new"):
            desk.get(url)
            self.assertEqual(desk.status, 403, url)
        desk.post("/pitches/%d/delete" % F["pitch_id"])
        self.assertEqual(desk.status, 403)


class Admin(Base):
    def test_pitches_crud(self):
        boss = Browser("admin", "Admin#2026")
        type_id = str(one(admin, "SELECT pitch_type_id FROM pitches WHERE pitch_id = %s",
                          (F["pitch_id"],))["pitch_type_id"])
        form = dict(pitch_name="ZZ Test New Pitch", pitch_type_id=type_id,
                    surface="natural", status="active")
        self.assertIn("Pitch added", boss.post("/pitches/new", **form))
        self.assertIn("already used", boss.post("/pitches/new", **form))
        self.assertIn("not allowed", boss.post("/pitches/new", **dict(form, pitch_name="ZZ Test P2", surface="sand")))
        pid = one(admin, "SELECT pitch_id FROM pitches WHERE pitch_name = 'ZZ Test New Pitch'")["pitch_id"]
        self.assertIn("Pitch saved", boss.post("/pitches/%d/edit" % pid, **dict(form, status="maintenance")))
        page = boss.get("/pitches?q=ZZ+Test&status=maintenance")
        self.assertIn("ZZ Test New Pitch", page)
        self.assertNotIn(TEST_PITCH + "<", page)
        # A pitch under maintenance cannot be booked.
        self.assertIn("maintenance", boss.post("/book", **book_form(
            pitch_id=str(pid), customer="%d | x" % F["customer_a"])))
        self.assertIn("Pitch deleted", boss.post("/pitches/%d/delete" % pid))
        run(admin, "INSERT INTO bookings (pitch_id, customer_id, start_time, end_time, total_price)"
                   " VALUES (%s, %s, %s, %s, 1)",
            (F["pitch_id"], F["customer_a"], at(MONDAY, 8), at(MONDAY, 9)))
        self.assertIn("has bookings", boss.post("/pitches/%d/delete" % F["pitch_id"]))

    def test_price_rules_crud(self):
        boss = Browser("admin", "Admin#2026")
        type_id = str(one(admin, "SELECT pitch_type_id FROM pitches WHERE pitch_id = %s",
                          (F["pitch_id"],))["pitch_type_id"])
        form = dict(pitch_type_id=type_id, day_type="weekday", start_time="23:00",
                    end_time="23:30", price_per_hour="450000")
        self.assertIn("overlaps", boss.post("/prices/new", **dict(form, start_time="08:00", end_time="09:00")))
        self.assertIn("not allowed", boss.post("/prices/new", **dict(form, end_time="22:00")))
        self.assertIn("Price rule added", boss.post("/prices/new", **form))
        rule = one(admin, "SELECT price_rule_id FROM price_rules WHERE start_time = '23:00'")["price_rule_id"]
        self.assertIn("Price rule saved", boss.post("/prices/%d/edit" % rule, **dict(form, price_per_hour="470000")))
        self.assertIn("470,000", boss.get("/prices?type=%s&day=weekday&sort=price&dir=desc" % type_id))
        self.assertIn("Price rule deleted", boss.post("/prices/%d/delete" % rule))
        self.assertIn("price_rules", boss.get("/audit?table=price_rules"))

    def test_users(self):
        boss = Browser("admin", "Admin#2026")
        form = dict(username="zz_test_desk2", full_name="ZZ Test Desk Two", role="staff", password=PASSWORD)
        self.assertIn("at least 8", boss.post("/users/new", **dict(form, password="short")))
        self.assertIn("Choose the role", boss.post("/users/new", **dict(form, role="superuser")))
        self.assertIn("User added", boss.post("/users/new", **form))
        self.assertIn("already used", boss.post("/users/new", **form))
        uid = one(admin, "SELECT user_id FROM users WHERE username = 'zz_test_desk2'")["user_id"]
        page = boss.get("/users?q=zz_test&role=staff&sort=since&dir=desc")
        self.assertIn("zz_test_desk2", page)
        self.assertNotIn("password_hash", page)
        self.assertIn("ZZ Test Desk Two (staff)", Browser("zz_test_desk2").get("/schedule"))

        self.assertIn("User saved", boss.post("/users/%d/edit" % uid, full_name="ZZ Test Desk 2", password="New#Password2"))
        self.assertIn("Wrong user name", Browser().post("/login", username="zz_test_desk2", password=PASSWORD))
        self.assertIn("(staff)", Browser("zz_test_desk2", "New#Password2").get("/schedule"))

        self.assertIn("User updated", boss.post("/users/%d/toggle" % uid))            # deactivate
        self.assertIn("Wrong user name", Browser().post("/login", username="zz_test_desk2", password="New#Password2"))
        me = one(admin, "SELECT user_id FROM users WHERE username = 'admin'")["user_id"]
        self.assertIn("cannot deactivate your own", boss.post("/users/%d/toggle" % me))

    def test_refused_user_edit_changes_nothing(self):
        boss = Browser("admin", "Admin#2026")
        url = "/users/%d/edit" % F["staff_id"]
        self.assertIn("at least 8", boss.post(url, full_name="ZZ Test Changed", password="short"))
        self.assertIn("cannot be empty", boss.post(url, full_name="   ", password=""))
        row = one(admin, "SELECT full_name FROM users WHERE user_id = %s", (F["staff_id"],))
        self.assertEqual(row["full_name"], "ZZ Test Staff")

    def test_extreme_pages_and_dates(self):
        boss = Browser("admin", "Admin#2026")
        for url in ("/bookings?page=99999999999999999999", "/customers?page=99999999999999999999",
                    "/users?page=99999999999999999999", "/audit?page=99999999999999999999",
                    "/bookings?date_to=9999-12-31", "/audit?date_to=9999-12-31"):
            boss.get(url)
            self.assertEqual(boss.status, 200, url)

    def test_reports(self):
        boss = Browser("admin", "Admin#2026")
        page = boss.get("/reports?year=2025")
        self.assertEqual(boss.status, 200)
        year = one(admin, "SELECT * FROM v_annual_summary WHERE stat_year = 2025")
        self.assertIn("{:,}".format(year["bookings_count"]), page)
        self.assertIn("{:,.0f} ₫".format(year["revenue"]), page)
        for heading in ("Revenue by month", "Busiest hours", "Pitches ranked by revenue",
                        "Top 10 customers", "by method", "All years"):
            self.assertIn(heading, page)
        self.assertEqual(len(re.findall(r"data-chart=", page)), 3)
        csv = boss.get("/reports/monthly.csv")
        lines = csv.strip().splitlines()
        self.assertEqual(lines[0], "year,month,bookings,hours_booked,revenue,change_pct,revenue_year_to_date")
        january = one(admin, "SELECT * FROM v_monthly_revenue WHERE stat_year = 2025 AND stat_month = 1")
        self.assertIn("2025,1,%d," % january["bookings_count"], csv)

    def test_reports_follow_new_bookings(self):
        """A booking made now shows up in the report without any manual refresh."""
        boss = Browser("admin", "Admin#2026")
        boss.get("/reports")
        day = MONDAY.date()
        before = one(admin, "SELECT COALESCE(SUM(revenue), 0) AS r FROM daily_pitch_stats"
                            " WHERE stat_date = %s", (day,))["r"]
        boss.post("/book", **book_form(customer="%d | x" % F["customer_a"]))
        boss.get("/reports")
        after = one(admin, "SELECT COALESCE(SUM(revenue), 0) AS r FROM daily_pitch_stats"
                           " WHERE stat_date = %s", (day,))["r"]
        self.assertEqual(after - before, 750000)

    def test_audit_page(self):
        boss = Browser("admin", "Admin#2026")
        boss.post("/book", **book_form(customer="%d | x" % F["customer_a"]))
        bid = self.bookings()[0]["booking_id"]
        page = boss.get("/audit?table=bookings&record_id=%d" % bid)
        self.assertIn("fb_admin@", page)
        self.assertIn(">admin<", page)
        self.assertIn("750000", page)
        self.assertEqual(boss.get("/audit?date_from=2023-05-01&date_to=2023-05-02&action=INSERT")
                         .count("<pre"), 100)                   # one full page of 50 rows


if __name__ == "__main__":
    unittest.main()
