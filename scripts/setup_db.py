"""Build the whole database from nothing.

    python scripts/setup_db.py            create the database and load the sample data
    python scripts/setup_db.py --reset    drop the database first, then rebuild it
    python scripts/setup_db.py --small    load only about two months of data (fast)
    python scripts/setup_db.py --today    sample data up to the real date, not the fixed one

Steps: create .env if it is missing, run sql/00 to 05, give the three MySQL
accounts their passwords, load the sample data, add the tuning indexes
(sql/06) and fill the summary table.
"""
import argparse
import os
import secrets
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DB_NAME, ENV_PATH, ROLE_ACCOUNTS, ROOT, connect_admin, load_env  # noqa: E402
import seed  # noqa: E402

SQL_BEFORE_DATA = ["00_create_database.sql", "01_schema.sql", "02_routines.sql",
                   "03_views.sql", "04_triggers.sql", "05_security.sql"]
SQL_AFTER_DATA = ["06_indexes.sql"]
GENERATED = ["FB_ADMIN_PASSWORD", "FB_STAFF_PASSWORD", "FB_CUSTOMER_PASSWORD",
             "APP_AES_KEY", "FLASK_SECRET_KEY"]


def ensure_env():
    """Create .env from .env.example and fill empty secrets with random values."""
    if not os.path.exists(ENV_PATH):
        with open(os.path.join(ROOT, ".env.example"), encoding="utf-8") as f:
            text = f.read()
        with open(ENV_PATH, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(ENV_PATH, 0o600)
        print("Created .env from .env.example")
    with open(ENV_PATH, encoding="utf-8") as f:
        lines = f.read().split("\n")
    changed = False
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in GENERATED and line.split("=", 1)[1].strip() == "":
            lines[i] = "%s=%s" % (key, secrets.token_urlsafe(24))
            changed = True
    if changed:
        with open(ENV_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print("Filled random passwords and keys into .env")
    return load_env()


def statements(path):
    """Split a .sql file into statements. Understands the DELIMITER command."""
    delimiter, buffer = ";", []
    with open(path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith("--"):
                continue
            if stripped.upper().startswith("DELIMITER "):
                delimiter = stripped.split()[1]
                continue
            buffer.append(line.rstrip("\n"))
            if stripped.endswith(delimiter):
                statement = "\n".join(buffer).rstrip()[:-len(delimiter)].strip()
                buffer = []
                if statement:
                    yield statement


def run_file(conn, name):
    count = 0
    with conn.cursor() as cur:
        for statement in statements(os.path.join(ROOT, "sql", name)):
            cur.execute(statement)
            count += 1
    print("  %-26s %3d statements" % (name, count))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--reset", action="store_true",
                        help="drop the database first")
    parser.add_argument("--small", action="store_true",
                        help="load about two months of data instead of five years")
    parser.add_argument("--today", action="store_true",
                        help="build the sample data around the real date instead of"
                             " %s (the numbers then differ from the report)" % seed.AS_OF)
    args = parser.parse_args()

    env = ensure_env()
    try:
        conn = connect_admin(env)
    except Exception as error:
        sys.exit("Cannot connect to MySQL as the admin account: %s\n"
                 "Check DB_HOST, DB_PORT and the MYSQL_ADMIN_* lines in .env." % error)

    with conn.cursor() as cur:
        cur.execute("SHOW DATABASES LIKE %s", (DB_NAME,))
        exists = cur.fetchone() is not None
        if exists and not args.reset:
            sys.exit("The database %s already exists. Run again with --reset to"
                     " drop it and rebuild it." % DB_NAME)
        if exists:
            cur.execute("DROP DATABASE %s" % DB_NAME)
            print("Dropped the old database")

    started = time.time()
    print("Running the SQL files")
    for name in SQL_BEFORE_DATA:
        run_file(conn, name)

    with conn.cursor() as cur:
        for user, password_key in ROLE_ACCOUNTS.values():
            cur.execute("ALTER USER %s@'localhost' IDENTIFIED BY %s ACCOUNT UNLOCK",
                        (user, env[password_key]))
    print("Set the passwords of fb_admin, fb_staff and fb_customer")

    print("Loading the sample data (seed %d)" % seed.SEED)
    first, last = seed.seed(conn, env["APP_AES_KEY"], small=args.small,
                            now=datetime.now() if args.today else None)

    print("Adding the tuning indexes")
    for name in SQL_AFTER_DATA:
        run_file(conn, name)
    with conn.cursor() as cur:
        cur.execute("CALL sp_refresh_daily_stats(%s, %s)", (first, last))
        cur.execute("ANALYZE TABLE bookings, payments, customers, audit_log,"
                    " daily_pitch_stats")
        cur.fetchall()
        print("Rows:")
        for table in ("users", "customers", "pitches", "price_rules", "bookings",
                      "payments", "audit_log", "daily_pitch_stats"):
            cur.execute("SELECT COUNT(*) AS n FROM %s" % table)
            print("  %-18s %8d" % (table, cur.fetchone()["n"]))
    conn.close()
    print("Done in %.0f s. Start the web site with:  python run.py"
          % (time.time() - started))


if __name__ == "__main__":
    main()
