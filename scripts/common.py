"""Shared helpers for the scripts and the web site: settings and connections."""
import os

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env")
DB_NAME = "football_booking"

# MySQL account used by the web site for each role of the logged-in user.
ROLE_ACCOUNTS = {
    "admin": ("fb_admin", "FB_ADMIN_PASSWORD"),
    "staff": ("fb_staff", "FB_STAFF_PASSWORD"),
    "customer": ("fb_customer", "FB_CUSTOMER_PASSWORD"),
}


def load_env(path=ENV_PATH):
    """Read KEY=VALUE lines from the .env file into a dictionary."""
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    env[key.strip()] = value.strip()
    return env


def _server_args(env):
    if env.get("DB_SOCKET"):
        return {"unix_socket": env["DB_SOCKET"]}
    return {"host": env.get("DB_HOST", "127.0.0.1"),
            "port": int(env.get("DB_PORT", "3306"))}


def connect_admin(env, database=None):
    """Connection for setup work (create database, users, roles)."""
    args = {"charset": "utf8mb4", "autocommit": True,
            "cursorclass": pymysql.cursors.DictCursor}
    if database:
        args["database"] = database
    option_file = env.get("MYSQL_ADMIN_OPTION_FILE")
    if option_file:
        args["read_default_file"] = os.path.expanduser(option_file)
    else:
        args.update(_server_args(env))
        args["user"] = env.get("MYSQL_ADMIN_USER", "root")
        args["password"] = env.get("MYSQL_ADMIN_PASSWORD", "")
    return pymysql.connect(**args)


def connect_role(env, role):
    """Connection with the least-privilege MySQL account of a web role."""
    user, password_key = ROLE_ACCOUNTS[role]
    conn = pymysql.connect(
        user=user, password=env.get(password_key, ""), database=DB_NAME,
        charset="utf8mb4", autocommit=True,
        cursorclass=pymysql.cursors.DictCursor, **_server_args(env))
    with conn.cursor() as cur:
        cur.execute("SET @app_key = %s", (env.get("APP_AES_KEY", ""),))
    return conn
