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
| R7 | Every insert, update and delete on the main tables is logged. | Triggers writing to `audit_log` |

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

## 5. Task division

From the roles in the README; the dates follow the project timeline.

| Member | Task | By |
|---|---|---|
| Nguyen Khanh An | Requirements, ERD, normalisation, DDL (this document and `sql/`) | 25 Dec |
| Dam Viet Thanh | Procedures, triggers, views, roles and grants, encrypted columns | 22 Dec for a first version |
| Nguyen Tien Khoi Nguyen | Flask pages, login, CRUD with search, filter and sort, database connection per role | 25 Dec for the main pages |
| Lam Minh Tuan | Web front end, tests, performance report (before and after timings), slides | 27 Dec |
| All | Sample data, report review, final run-through of the demo | 27 Dec |
