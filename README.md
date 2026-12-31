# Football Pitch Booking System

COMP3030 Databases and Database Systems, Fall 2026, final group project.

## Project Title

Football Pitch Booking System: a MySQL database and a web site for a football centre that rents out 5-a-side, 7-a-side and 11-a-side pitches by the hour.

## Brief Description

A small football centre usually takes bookings by phone or chat and writes them in a notebook or a spreadsheet. This causes three problems:

- Two teams are sometimes given the same pitch at the same time.
- Deposits and refunds are hard to track.
- The owner cannot see which pitches and hours make money.

Our system keeps pitches, customers, bookings and payments in one MySQL database. The database itself refuses a booking that overlaps another one on the same pitch, calculates the price from the price rules, and logs booking changes, new payments and price updates. A web site lets customers book a pitch, lets front-desk staff manage bookings and payments, and shows the owner daily, monthly and annual reports.

## Functional Requirements

Booking

- A customer can see which pitches are free on a given day and book a free time.
- A booking lasts 60 to 180 minutes and starts on the hour or the half hour.
- Two active bookings on the same pitch can never overlap. A cancelled booking frees the time.
- The price is calculated from the pitch type, weekday or weekend, and the time of day.
- A booking can be cancelled. A cancellation at least 24 hours before kick-off refunds the money paid.

Entities management

- Admin can add, edit, delete and search pitches, price rules and user accounts.
- Staff can add, edit, delete and search customers.
- Staff can create and cancel bookings for walk-in or phone customers, record payments, and mark a booking as completed or no-show.
- Lists can be filtered and sorted (for example bookings by date, pitch, status or customer).

Analytics and reporting

- Revenue and number of bookings by day, month and year.
- Month-on-month change and running total for the year.
- Pitch utilisation (hours booked out of hours open) and busiest hours.
- Top customers ranked by spending.
- Cancellation and no-show rates.

Users and roles

- Three roles: admin, staff, customer.
- Login with a user name and password. Each role sees only its own pages.

## Non-functional Requirements

- **Integrity:** primary keys, foreign keys, unique and check constraints on every table. Booking rules are enforced inside the database (triggers and stored procedures), so they hold no matter which program writes the data.
- **Security:** one MySQL account per role with the least privileges it needs. Passwords are stored as salted hashes and phone numbers are encrypted with MySQL functions. Every query from the web site uses parameters.
- **Auditability:** changes to bookings, payments and prices are written to an audit log by triggers.
- **Performance:** common pages and reports should answer in well under one second on about 100,000 bookings. Indexes, a summary table and a partitioned log table are used, with before and after measurements.
- **Reproducibility:** the schema, the sample data (generated with a fixed random seed) and the tests can be rebuilt from this repository with a few commands.
- **Usability:** the main tasks (book a pitch, take a payment, open a report) take a few clicks each.

## Planned Core Entities

| Entity | Main attributes | Notes |
|---|---|---|
| `users` | user_id, username, password hash and salt, role, full name, active flag | Login accounts for admin, staff and customers |
| `customers` | customer_id, full name, phone (encrypted), email, user_id | A customer may have a login account or be a walk-in |
| `pitch_types` | pitch_type_id, type name, players per side | 5-a-side, 7-a-side, 11-a-side |
| `pitches` | pitch_id, pitch name, pitch_type_id, surface, status | Status is active or maintenance |
| `price_rules` | price_rule_id, pitch_type_id, day type, start time, end time, price per hour | Peak and off-peak prices |
| `bookings` | booking_id, pitch_id, customer_id, start time, end time, status, total price, created by | Status is confirmed, completed, cancelled or no-show |
| `payments` | payment_id, booking_id, amount, method, payment type, paid at, received by | Deposit, balance or refund |
| `audit_log` | log_id, logged at, table name, action, record id, old and new values | Written by triggers, partitioned by year |

Main relationships:

- A pitch type has many pitches and many price rules.
- A pitch has many bookings. A customer has many bookings.
- A booking has many payments.
- A user (staff) creates bookings and receives payments.

## Tech Stack

| Layer | Technology |
|---|---|
| Database | MySQL 8.4 (InnoDB): tables, views, stored procedures, functions, triggers, roles, partitioning |
| Back end | Python 3 with Flask, PyMySQL driver |
| Front end | HTML, CSS and JavaScript (server-rendered pages) |
| Tools | MySQL Workbench, Git and GitHub |

## How to Run

You need MySQL 8.4 running on your computer, Python 3 (we used 3.12 and 3.13), and Git.

1. Get the code:

   ```
   git clone https://github.com/Eggan1/VinUni-database-project-football-booking.git
   cd VinUni-database-project-football-booking
   ```

2. Create a Python environment and install the packages.

   Windows (PowerShell):

   ```
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   copy .env.example .env
   ```

   macOS or Linux:

   ```
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```

   If PowerShell refuses to run `Activate.ps1`, use the Command Prompt and run `.venv\Scripts\activate.bat`.

3. Open `.env` and fill in `MYSQL_ADMIN_USER` and `MYSQL_ADMIN_PASSWORD`: a MySQL account that may create databases and users, such as `root`. Leave the other empty values empty. The next step fills them with random passwords and keys. Never commit `.env`.

4. Build the database `football_booking`, the three MySQL accounts and the sample data (about one minute):

   ```
   python scripts/setup_db.py
   ```

   Add `--reset` to delete the database and build it again.

5. Run the tests:

   ```
   python -m unittest discover -v
   ```

6. Start the web site and open http://127.0.0.1:5000

   ```
   python run.py
   ```

Demo logins (sample data only):

| Role | User name | Password |
|---|---|---|
| Admin | `admin` | `Admin#2026` |
| Staff | `staff1` to `staff3` | `Staff#2026` |
| Customer | `customer1` to `customer100` | `Customer#2026` |

**Same numbers every time.** The sample data has a fixed random seed and a fixed "today", 27 December 2026, so every build gives the same 115,317 bookings and the same report numbers. In the reports, choose the year 2026. For a live demo with bookings around the real date, use `python scripts/setup_db.py --reset --today`; the numbers are then different.

**Timings.** `python scripts/benchmark.py` measures the tuning steps again and overwrites `docs/performance.md` with the times of your computer.

## Team Members and Roles

| Member | Student ID | Role |
|---|---|---|
| Nguyen Khanh An | V202401290 | Database design: requirements, ERD, normalisation, DDL |
| Dam Viet Thanh | V202401669 | Database objects and security: procedures, triggers, views, roles |
| Nguyen Tien Khoi Nguyen | V202502936 | Web back end: Flask pages and database integration |
| Lam Minh Tuan | V202502742 | Web front end, testing, performance report, slides |

## Project Timeline

| Date | Activity |
|---|---|
| Sun 13 Dec | Team registration, topic selection, repository and README |
| 14–18 Dec | Requirements and ERD; peer review of other teams' proposals (due Fri 18 Dec) |
| 19–22 Dec | Schema, sample data, procedures, triggers, views, roles |
| 22–25 Dec | Web site; design document with ERD, DDL and task division (due Fri 25 Dec) |
| 25–27 Dec | Testing, performance tuning, report and slides; final submission (due Sun 27 Dec) |
| Mon 28 Dec | Final presentation |
