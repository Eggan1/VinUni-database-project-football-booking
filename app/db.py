"""Database access for the web site.

Each request opens one connection with the MySQL account that matches the role
of the logged-in user (fb_admin, fb_staff or fb_customer), so the grants in
sql/05_security.sql apply to everything the page does.
Every query passes its values as parameters, never inside the SQL text.
"""
import pymysql
from flask import current_app, g, session

from scripts.common import connect_role


def get_db():
    if "db" not in g:
        g.db = connect_role(current_app.config["ENV_VALUES"],
                            session.get("role", "customer"))
        with g.db.cursor() as cur:
            cur.execute("SET @app_user_id = %s", (session.get("user_id"),))
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, params=()):
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def query_one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.lastrowid


def call(procedure, *args):
    """Call a stored procedure and return the rows of its first result set."""
    marks = ", ".join(["%s"] * len(args))
    with get_db().cursor() as cur:
        cur.execute("CALL %s(%s)" % (procedure, marks), args)
        rows = cur.fetchall()
        while cur.nextset():
            pass
        return rows


# "Row is used by other rows". MySQL 8.0 reports 1217 instead of 1451 when the
# account may not read the other table.
ROW_IN_USE = (1451, 1217)


def friendly(error):
    """Turn a MySQL error into a message for the user."""
    code = error.args[0] if error.args else 0
    text = error.args[1] if len(error.args) > 1 else str(error)
    if code == 1644:                       # SIGNAL from a procedure or trigger
        return text
    if code == 1062:
        return "That value is already used by another record."
    if code in ROW_IN_USE:
        return "This record is used by other records, so it cannot be deleted."
    if code == 1452:
        return "The record it refers to does not exist."
    if code in (3819, 1265, 1366, 1292, 1406, 1048):
        return "One of the values is not allowed."
    if code in (1142, 1143, 1370, 1044, 1045):
        return "Your role is not allowed to do this."
    return "The database refused the change (error %s)." % code


MySQLError = pymysql.MySQLError
