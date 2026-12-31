# Design Document: Football Pitch Booking

COMP3030 final group project, Fall 2026. Database design part: requirements, ERD, normalisation, DDL.

DDL scripts: [`sql/00_create_database.sql`](../sql/00_create_database.sql), [`sql/01_schema.sql`](../sql/01_schema.sql), [`sql/06_indexes.sql`](../sql/06_indexes.sql). Run them in this order on MySQL 8.4.

## 1. Requirements

The full list is in the [README](../README.md). The design rests on these rules:

| # | Rule | Where it is enforced |
|---|---|---|
| R1 | A pitch cannot have two active bookings that overlap in time. Back-to-back bookings are allowed. | Trigger on `bookings`, plus a row lock on the pitch in the booking procedure |
| R2 | A booking lasts 60 to 180 minutes, in steps of 30, starts on the hour or half hour, and stays within one day. | `CHECK` constraints on `bookings` |
| R3 | The price is the sum of each 30-minute piece charged at the rule that covers it. The price is saved with the booking. | Function `fn_booking_price`, column `bookings.total_price` |
| R4 | A deposit, a balance and a refund are separate payment rows. Refund rows are positive amounts and count as negative money. | `payments.payment_type`, `CHECK (amount > 0)` |
| R5 | Cancelling at least 24 hours before the start refunds what was paid. Later cancellation refunds nothing. | Procedure `sp_cancel_booking` |
| R6 | Passwords are never stored. Phone numbers are stored encrypted. | `users.password_salt/hash`, `customers.phone_enc` |
| R7 | These changes are logged with the web user and the MySQL account: every insert, update and delete of a booking; new payments; updates of price rules, pitches and user accounts. Changes to customers are not logged yet. | Triggers writing to `audit_log` |

## 2. ERD

![ERD in crow's foot notation](erd.png)

Crow's foot notation. A solid line is an identifying relationship (the foreign key is part of the child's primary key); a dashed line is non-identifying. The only identifying one is `pitches` to `daily_pitch_stats`. The picture is drawn by [`erd.py`](erd.py) (matplotlib).

`audit_log` has no foreign keys because MySQL does not allow them on a partitioned table. It is filled by triggers, so it refers to rows by `table_name` and `record_id`.

## 3. Tables, keys and indexes

| Table | Primary key | Foreign keys | Other keys and indexes |
|---|---|---|---|
| `users` | `user_id` | none | `UNIQUE (username)` |
| `customers` | `customer_id` | `user_id` → `users` (set NULL on delete) | `UNIQUE (user_id)`, `UNIQUE (email)`, `INDEX (full_name)` for name search |
| `pitch_types` | `pitch_type_id` | none | `UNIQUE (type_name)` |
| `pitches` | `pitch_id` | `pitch_type_id` → `pitch_types` | `UNIQUE (pitch_name)` |
| `price_rules` | `price_rule_id` | `pitch_type_id` → `pitch_types` | `UNIQUE (pitch_type_id, day_type, start_time)` |
| `bookings` | `booking_id` | `pitch_id` → `pitches`, `customer_id` → `customers`, `created_by` → `users` (set NULL) | `INDEX (pitch_id, start_time)` for the overlap check and the day timetable; `INDEX (start_time, status)` added after loading data (file 06) |
| `payments` | `payment_id` | `booking_id` → `bookings`, `received_by` → `users` (set NULL) | `INDEX (paid_at, method, payment_type, amount)` added after loading data (file 06); it covers the "money collected" query |
| `audit_log` | `(log_id, logged_at)` | none | `INDEX (table_name, record_id)`; partitioned by year on `logged_at` |
| `daily_pitch_stats` | `(stat_date, pitch_id)` | `pitch_id` → `pitches` (cascade) | none |

Check constraints (examples): username at least 3 characters, email shape, 3 to 11 players per side, `start_time < end_time` on price rules, price above 0, booking end after start on the same day, booking length rule R2, `total_price >= 0`, `status = 'cancelled'` exactly when `cancelled_at` is set, payment amount above 0.

## 4. Normalisation (to 3NF)

Each table has a single-column key (or a composite key in the two special tables), and every other column depends on that key only.

- **`users`**: all columns describe the account. The role is a column, not a separate table, because there are only three fixed roles with no extra data.
- **`customers`**: a customer can exist without a login (walk-in or phone booking), so `user_id` is optional and unique. Name, phone and email belong to the customer, not to the user.
- **`pitch_types` / `pitches`**: players per side depends on the type, not on the pitch, so it sits in `pitch_types`. Without this split the same fact would repeat for every pitch of that type.
- **`price_rules`**: the price depends on type, day type and time band. It is not stored on `pitches`, so one price change applies to every pitch of the type.
- **`bookings`**: every column depends on `booking_id`. Pitch and customer details are reached through foreign keys, not copied.
- **`payments`**: a booking can have many payments, so they are a separate table, not columns on `bookings`.
- **Two deliberate exceptions to full 3NF:**
  - `bookings.total_price` can be calculated from `price_rules`. We store it because the rules can change after the booking was made, and the customer must keep the agreed price.
  - `daily_pitch_stats` is a summary table that repeats data from `bookings`. It is refreshed by a procedure and exists only to make the daily, monthly and annual reports fast.

## 5. Answers to the peer review (Group 9)

**Concurrent bookings.** The booking procedure starts a transaction and locks the pitch row with `SELECT ... FOR UPDATE`, so requests for the same pitch wait for each other, while other pitches are not blocked. A `BEFORE INSERT/UPDATE` trigger then refuses a row that overlaps an active booking on that pitch. Tests in `tests/test_database.py`: overlapping times are refused; eight connections at once, exactly one succeeds; back-to-back bookings both succeed.

**Price across rate bands.** Each 30-minute piece is charged at half the hourly rate of the band it falls in. Example for a 5-a-side pitch on a weekday with bands 06:00–16:00 at 300,000 VND/hour and 16:00–23:00 at 500,000 VND/hour, booking 15:30 to 17:00:

| Piece | Band | Charge (VND) |
|---|---|---|
| 15:30–16:00 | off-peak | 150,000 |
| 16:00–16:30 | peak | 250,000 |
| 16:30–17:00 | peak | 250,000 |
| **Total** | | **650,000** |

All rates are whole hundreds of thousands, so halves are exact and no rounding is needed. The total is saved in `bookings.total_price`, so a later change to `price_rules` does not change it. A booking that touches a time with no price rule (the centre is closed) is refused.

**Refunds in reports.** We keep two reports, because they answer different questions:

- **Revenue report** (`daily_pitch_stats`): by the day the match is played, counting only `confirmed` and `completed` bookings at `total_price`. A cancelled booking counts 0.
- **Cash report** (from `payments`): by `paid_at`, refunds as negative amounts, so it shows net cash collected.

Example: a booking for 5 Jan, deposit of 100,000 VND paid on 30 Dec, cancelled on 2 Jan (more than 24 hours before the start) and refunded on 2 Jan. The cash report shows +100,000 in December and −100,000 in January (net 0 over both months). The revenue report shows 0 for 5 Jan.

## 6. Task division

From the roles in the README; the dates follow the project timeline.

| Member | Task | By |
|---|---|---|
| Nguyen Khanh An | Requirements, ERD, normalisation, DDL (this document and `sql/`) | 25 Dec |
| Dam Viet Thanh | Procedures, triggers, views, roles and grants, encrypted columns | 22 Dec for a first version |
| Nguyen Tien Khoi Nguyen | Flask pages, login, CRUD with search, filter and sort, database connection per role | 25 Dec for the main pages |
| Lam Minh Tuan | Web front end, tests, performance report (before and after timings), slides | 27 Dec |
| All | Sample data, report review, final run-through of the demo | 27 Dec |
