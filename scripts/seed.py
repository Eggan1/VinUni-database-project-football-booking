"""Generate the sample data.

Everything comes from one random generator with a fixed seed and a fixed
"today" (AS_OF), so every run on every machine produces the same rows and the
same report numbers. Bookings before that day are closed (completed, cancelled
or no-show), bookings from that day on are open, and the data ends 45 days
after it. Another day gives other random rows; setup_db.py --today uses the
real date, which is handy for a live demo.

No real people are in the data: names are random combinations of common
Vietnamese names, phone numbers are random digits, emails use example.com.
"""
import random
import time
import unicodedata
from bisect import bisect
from datetime import date, datetime, timedelta

SEED = 3030
START_DATE = date(2022, 1, 1)
AS_OF = date(2026, 12, 27)          # the "today" of the sample data
DAYS_AHEAD = 45
OPEN_HOUR, CLOSE_HOUR = 6, 23

# Demo passwords of the web accounts. Change them before any real use.
DEMO_USERS = [
    ("admin", "Admin#2026", "admin", "Centre Owner"),
    ("staff1", "Staff#2026", "staff", "Front Desk One"),
    ("staff2", "Staff#2026", "staff", "Front Desk Two"),
    ("staff3", "Staff#2026", "staff", "Front Desk Three"),
]
CUSTOMER_PASSWORD = "Customer#2026"

PITCH_TYPES = [("5-a-side", 5), ("7-a-side", 7), ("11-a-side", 11)]
PITCHES = (
    [("Pitch A%d" % i, "5-a-side", "artificial") for i in range(1, 7)]
    + [("Pitch B%d" % i, "7-a-side", "artificial") for i in range(1, 5)]
    + [("Pitch C%d" % i, "11-a-side", "natural") for i in range(1, 3)]
)
MAINTENANCE_PITCH = "Pitch A6"

# (pitch type, day type, from, to, price per hour in VND)
PRICE_RULES = [
    ("5-a-side", "weekday", "06:00", "16:00", 300000),
    ("5-a-side", "weekday", "16:00", "23:00", 500000),
    ("5-a-side", "weekend", "06:00", "16:00", 400000),
    ("5-a-side", "weekend", "16:00", "23:00", 600000),
    ("7-a-side", "weekday", "06:00", "16:00", 500000),
    ("7-a-side", "weekday", "16:00", "23:00", 800000),
    ("7-a-side", "weekend", "06:00", "16:00", 600000),
    ("7-a-side", "weekend", "16:00", "23:00", 900000),
    ("11-a-side", "weekday", "06:00", "16:00", 1200000),
    ("11-a-side", "weekday", "16:00", "23:00", 1800000),
    ("11-a-side", "weekend", "06:00", "16:00", 1500000),
    ("11-a-side", "weekend", "16:00", "23:00", 2000000),
]

FAMILY = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ",
          "Đặng", "Bùi", "Đỗ", "Hồ", "Ngô", "Dương", "Lý"]
MIDDLE = ["Văn", "Hữu", "Đức", "Minh", "Quang", "Thành", "Công", "Ngọc", "Xuân",
          "Gia", "Anh", "Thị"]
GIVEN = ["An", "Bình", "Cường", "Dũng", "Đạt", "Hải", "Hiếu", "Hùng", "Huy",
         "Khánh", "Khoa", "Long", "Nam", "Phong", "Phúc", "Quân", "Sơn", "Thắng",
         "Tuấn", "Việt", "Vinh", "Linh", "Trang", "Hà", "Mai", "Tâm"]
def _ascii(text):
    """'Đạt' -> 'dat' (for the email addresses)."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _batches(rows, size):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def _demand(hour, weekday, month, year, pitch_type):
    """Chance that a free pitch gets booked at this hour."""
    if hour < 8:
        p = 0.30
    elif hour < 16:
        p = 0.22
    elif hour < 17:
        p = 0.50
    elif hour < 21:
        p = 0.88
    else:
        p = 0.55
    if weekday >= 5:                       # Saturday, Sunday
        p *= 1.25 if hour < 16 else 1.05
    p *= {2022: 0.62, 2023: 0.70, 2024: 0.78, 2025: 0.90}.get(year, 1.0)   # growth
    p *= {2: 0.70, 5: 1.08, 6: 1.12, 7: 1.12, 8: 1.05}.get(month, 1.0)
    p *= {"5-a-side": 1.0, "7-a-side": 0.92, "11-a-side": 0.55}[pitch_type]
    return min(p, 0.97)


def seed(conn, app_key, small=False, now=None, log=print):
    """Load the sample data. `now` is the moment the data pretends to be made."""
    rng = random.Random(SEED)
    now = now or datetime.combine(AS_OF, datetime.min.time()) + timedelta(hours=12)
    today = now.date()
    start_date = today - timedelta(days=60) if small else START_DATE
    end_date = today + timedelta(days=DAYS_AHEAD)
    n_customers = 100 if small else 800
    cur = conn.cursor()
    cur.execute("SET @app_key = %s", (app_key,))
    cur.execute("SET @app_user_id = NULL")

    # --- reference data -----------------------------------------------------
    cur.executemany(
        "INSERT INTO pitch_types (type_name, players_per_side) VALUES (%s, %s)",
        PITCH_TYPES)
    cur.execute("SELECT type_name, pitch_type_id FROM pitch_types")
    type_id = {r["type_name"]: r["pitch_type_id"] for r in cur.fetchall()}
    cur.executemany(
        "INSERT INTO pitches (pitch_name, pitch_type_id, surface) VALUES (%s, %s, %s)",
        [(name, type_id[t], surface) for name, t, surface in PITCHES])
    cur.executemany(
        "INSERT INTO price_rules (pitch_type_id, day_type, start_time, end_time,"
        " price_per_hour) VALUES (%s, %s, %s, %s, %s)",
        [(type_id[t], d, a, b, price) for t, d, a, b, price in PRICE_RULES])
    cur.execute("SELECT p.pitch_id, p.pitch_name, t.type_name FROM pitches p"
                " JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id"
                " ORDER BY p.pitch_id")
    pitches = cur.fetchall()

    # --- users ----------------------------------------------------------------
    def add_user(username, password, role, full_name, created_at):
        salt = "%032X" % rng.getrandbits(128)
        cur.execute(
            "INSERT INTO users (username, password_salt, password_hash, role,"
            " full_name, created_at)"
            " VALUES (%s, %s, fn_hash_password(%s, %s), %s, %s, %s)",
            (username, salt, salt, password, role, full_name, created_at))
        return cur.lastrowid

    first_day = datetime.combine(start_date, datetime.min.time())
    staff_ids = []
    for username, password, role, full_name in DEMO_USERS:
        user_id = add_user(username, password, role, full_name, first_day)
        if role == "staff":
            staff_ids.append(user_id)

    # --- customers --------------------------------------------------------------
    # The first customers signed up in the month before the centre opened.
    span_days = max((today - start_date).days, 1)
    signup_start = first_day - timedelta(days=30)
    customers = []          # (customer_id, user_id or None, created_at)
    for i in range(1, n_customers + 1):
        name = "%s %s %s" % (rng.choice(FAMILY), rng.choice(MIDDLE), rng.choice(GIVEN))
        phone = "09" + "".join(rng.choice("0123456789") for _ in range(8))
        slug = _ascii(name.split()[-1])
        email = "%s%d@example.com" % (slug, i) if rng.random() < 0.7 else None
        # Most customers join early, some join later.
        created = signup_start + timedelta(days=int(span_days * rng.random() ** 2),
                                        hours=rng.randint(7, 21))
        user_id = None
        if i <= n_customers // 8:          # every eighth customer has a login
            user_id = add_user("customer%d" % i, CUSTOMER_PASSWORD, "customer",
                               name, created)
        cur.execute(
            "INSERT INTO customers (user_id, full_name, phone_enc, email, created_at)"
            " VALUES (%s, %s, fn_encrypt_phone(%s), %s, %s)",
            (user_id, name, phone, email, created))
        customers.append((cur.lastrowid, user_id, created))
    # Regular teams book more often than occasional players.
    cum_weights, running = [], 0.0
    for rank in range(1, n_customers + 1):
        running += 1.0 / rank ** 0.35
        cum_weights.append(running)
    log("  users and customers: %d customers" % n_customers)

    # --- bookings ---------------------------------------------------------------
    t0 = time.time()
    rows = []
    day = start_date
    while day <= end_date:
        for pitch in pitches:
            if pitch["pitch_name"] == MAINTENANCE_PITCH and day >= today:
                continue
            minute = OPEN_HOUR * 60
            while minute <= CLOSE_HOUR * 60 - 60:
                p = _demand(minute // 60, day.weekday(), day.month, day.year,
                            pitch["type_name"])
                if day > today:             # days far ahead are still mostly free
                    p *= max(0.10, 1 - 0.06 * (day - today).days)
                if rng.random() >= p:
                    minute += rng.choice((30, 60))
                    continue
                length = rng.choices((60, 90, 120), weights=(30, 50, 20))[0]
                length = min(length, CLOSE_HOUR * 60 - minute)
                start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=minute)
                end = start + timedelta(minutes=length)
                minute += length

                # Pick a customer who had already signed up one hour before kick-off.
                while True:
                    customer_id, user_id, joined = customers[
                        bisect(cum_weights, rng.random() * cum_weights[-1])]
                    if joined <= start - timedelta(hours=1):
                        break
                created = start - timedelta(days=rng.randint(0, 10),
                                            minutes=rng.randint(30, 600))
                if created > now:           # a future booking was made before now
                    created = now - timedelta(minutes=rng.randint(10, 7000))
                created = max(created, joined).replace(microsecond=0)
                roll = rng.random()
                cancelled_at = None
                if day < today:
                    status = ("cancelled" if roll < 0.07 else
                              "no_show" if roll < 0.10 else "completed")
                else:
                    status = "cancelled" if roll < 0.05 else "confirmed"
                if status == "cancelled":
                    gap = (start - created).total_seconds()
                    cancelled_at = created + timedelta(seconds=int(gap * rng.random()))
                    cancelled_at = min(cancelled_at, now).replace(microsecond=0)
                created_by = (user_id if user_id and rng.random() < 0.7
                              else rng.choice(staff_ids))
                rows.append((pitch["pitch_id"], customer_id, start, end, status,
                             pitch["pitch_id"], start, end, created_by, created,
                             cancelled_at))
        day += timedelta(days=1)

    one = "(%s,%s,%s,%s,%s,fn_booking_price(%s,%s,%s),%s,%s,%s)"
    for batch in _batches(rows, 500):
        cur.execute(
            "INSERT INTO bookings (pitch_id, customer_id, start_time, end_time, status,"
            " total_price, created_by, created_at, cancelled_at) VALUES "
            + ",".join([one] * len(batch)),
            [value for row in batch for value in row])
    log("  bookings: %d rows in %.0f s" % (len(rows), time.time() - t0))

    # --- payments ---------------------------------------------------------------
    t0 = time.time()
    cur.execute("SELECT booking_id, status, total_price, start_time, created_at,"
                " cancelled_at FROM bookings ORDER BY booking_id")
    pay = []
    for b in cur.fetchall():
        total = int(b["total_price"])
        deposit = max(int(total * 0.3) // 1000 * 1000, 1000)
        method = rng.choices(("cash", "transfer", "card"), weights=(45, 45, 10))[0]
        staff = rng.choice(staff_ids)
        roll = rng.random()
        bid, status = b["booking_id"], b["status"]
        if status == "completed":
            if roll < 0.55:
                pay.append((bid, deposit, method, "deposit", b["created_at"], staff))
                pay.append((bid, total - deposit, method, "balance", b["start_time"], staff))
            else:
                pay.append((bid, total, method, "balance", b["start_time"], staff))
        elif status == "no_show":
            if roll < 0.7:
                pay.append((bid, deposit, method, "deposit", b["created_at"], staff))
        elif status == "cancelled":
            if roll < 0.6:
                pay.append((bid, deposit, method, "deposit", b["created_at"], staff))
                if b["cancelled_at"] <= b["start_time"] - timedelta(hours=24):
                    pay.append((bid, deposit, method, "refund", b["cancelled_at"], staff))
        else:                               # confirmed, not played yet
            if roll < 0.10:
                pay.append((bid, total, method, "balance", b["created_at"], staff))
            elif roll < 0.65:
                pay.append((bid, deposit, method, "deposit", b["created_at"], staff))
    for batch in _batches(pay, 1000):
        cur.executemany(
            "INSERT INTO payments (booking_id, amount, method, payment_type, paid_at,"
            " received_by) VALUES (%s, %s, %s, %s, %s, %s)", batch)
    log("  payments: %d rows in %.0f s" % (len(pay), time.time() - t0))

    # --- finish -----------------------------------------------------------------
    # The audit triggers stamped every sample row with the time of this run.
    # Move the stamps back to when each booking or payment happened, so the
    # sample log covers the same years as the data.
    t0 = time.time()
    cur.execute("UPDATE audit_log a JOIN bookings b ON b.booking_id = a.record_id"
                " SET a.logged_at = b.created_at WHERE a.table_name = 'bookings'")
    cur.execute("UPDATE audit_log a JOIN payments p ON p.payment_id = a.record_id"
                " SET a.logged_at = p.paid_at WHERE a.table_name = 'payments'")
    cur.execute("UPDATE pitches SET status = 'maintenance' WHERE pitch_name = %s",
                (MAINTENANCE_PITCH,))
    log("  audit log dated in %.0f s" % (time.time() - t0))
    cur.close()
    return start_date, end_date
