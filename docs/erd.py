"""Draws docs/erd.png: crow's foot notation.
Solid line = identifying relationship (the foreign key is part of the child's primary key).
Dashed line = non-identifying relationship (the foreign key is an ordinary column)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, Circle

W, RH = 3.6, 0.42
T = {
 "users": [("user_id","PK"),("username","UK"),("password_salt",""),("password_hash",""),("role",""),("full_name",""),("is_active",""),("created_at","")],
 "customers": [("customer_id","PK"),("user_id","FK UK"),("full_name",""),("phone_enc",""),("email","UK"),("created_at","")],
 "bookings": [("booking_id","PK"),("pitch_id","FK"),("customer_id","FK"),("start_time",""),("end_time",""),("status",""),("total_price",""),("created_by","FK"),("created_at",""),("cancelled_at","")],
 "payments": [("payment_id","PK"),("booking_id","FK"),("amount",""),("method",""),("payment_type",""),("paid_at",""),("received_by","FK")],
 "pitch_types": [("pitch_type_id","PK"),("type_name","UK"),("players_per_side","")],
 "pitches": [("pitch_id","PK"),("pitch_name","UK"),("pitch_type_id","FK"),("surface",""),("status","")],
 "price_rules": [("price_rule_id","PK"),("pitch_type_id","FK"),("day_type",""),("start_time",""),("end_time",""),("price_per_hour","")],
 "daily_pitch_stats": [("stat_date","PK"),("pitch_id","PK FK"),("bookings_count",""),("hours_booked",""),("revenue",""),("cancelled_count",""),("no_show_count","")],
 "audit_log": [("log_id","PK"),("logged_at","PK"),("table_name",""),("action",""),("record_id",""),("app_user_id",""),("db_user",""),("old_values",""),("new_values","")],
}
POS = {"users":(0,13.2),"customers":(5.6,13.2),"bookings":(11.2,13.2),"payments":(16.8,13.2),
       "pitch_types":(5.6,6.4),"price_rules":(0,6.4),"pitches":(11.2,6.4),
       "daily_pitch_stats":(16.8,6.4),"audit_log":(5.6,3.0)}
BLUE, ORANGE, GREY, INK = "#257de0", "#f47230", "#6b7280", "#1f2937"
fig, ax = plt.subplots(figsize=(17.5, 10.5))
box = {}
for n, cols in T.items():
    x, y = POS[n]; h = (len(cols)+1)*RH
    box[n] = (x, y, W, h)
    color = GREY if n == "audit_log" else BLUE
    ax.add_patch(Rectangle((x, y-h), W, h, fc="white", ec=color, lw=1.6, zorder=2))
    ax.add_patch(Rectangle((x, y-RH), W, RH, fc=color, ec=color, zorder=3))
    ax.text(x+W/2, y-RH/2, n, ha="center", va="center", color="white", fontsize=11, fontweight="bold", zorder=4)
    for i, (c, k) in enumerate(cols):
        yy = y-RH*(i+1.5)
        ax.text(x+0.15, yy, c, va="center", fontsize=9.5, zorder=4, fontweight="bold" if "PK" in k else "normal")
        if k: ax.text(x+W-0.15, yy, k, va="center", ha="right", fontsize=8,
                      color=ORANGE if "FK" in k else GREY, zorder=4)

def mark(p, d, kind, lw=1.5):
    """Crow's foot symbol at point p (on the entity edge); d = unit vector pointing away from the entity."""
    px, py = p; dx, dy = d; nx, ny = -dy, dx          # n = perpendicular
    P = lambda a, b: (px + dx*a + nx*b, py + dy*a + ny*b)
    def line(a1, b1, a2, b2):
        (x1, y1), (x2, y2) = P(a1, b1), P(a2, b2)
        ax.plot([x1, x2], [y1, y2], color=INK, lw=lw, zorder=5, solid_capstyle="butt")
    def ring(a):
        cx, cy = P(a, 0); ax.add_patch(Circle((cx, cy), 0.13, fc="white", ec=INK, lw=lw, zorder=6))
    if kind == "one":            # exactly one
        line(0.30, -0.17, 0.30, 0.17); line(0.50, -0.17, 0.50, 0.17)
    elif kind == "zero_one":     # zero or one
        line(0.30, -0.17, 0.30, 0.17); ring(0.58)
    elif kind == "zero_many":    # zero or many
        line(0.42, 0, 0, 0.19); line(0.42, 0, 0, -0.19); line(0.42, 0, 0, 0); ring(0.68)

def rel(pts, kind1, kind2, solid=False):
    """pts: polyline from entity 1 to entity 2."""
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=INK, lw=1.3, zorder=1, linestyle="-" if solid else (0, (5, 3)))
    def unit(a, b):
        l = ((b[0]-a[0])**2 + (b[1]-a[1])**2) ** .5
        return ((b[0]-a[0])/l, (b[1]-a[1])/l)
    mark(pts[0], unit(pts[0], pts[1]), kind1)
    mark(pts[-1], unit(pts[-1], pts[-2]), kind2)

def r(n, dx=0): x, y, w, h = box[n]; return x + w + dx
def l(n): return box[n][0]
def row_y(n, i=1.5): return box[n][1] - RH*(i+1)   # centre of column row i (0 = first column)
rel([(r("users"), row_y("users", 1)), (l("customers"), row_y("customers", 1))], "zero_one", "zero_one")
rel([(r("customers"), row_y("customers", 2)), (l("bookings"), row_y("customers", 2))], "one", "zero_many")
rel([(r("bookings"), row_y("bookings", 2)), (l("payments"), row_y("bookings", 2))], "one", "zero_many")
rel([(box["pitches"][0]+1.5, box["pitches"][1]), (box["bookings"][0]+1.5, box["bookings"][1]-box["bookings"][3])], "one", "zero_many")
yp = row_y("pitch_types", 1)
rel([(r("pitch_types"), yp), (l("pitches"), yp)], "one", "zero_many")
rel([(l("pitch_types"), yp), (r("price_rules"), yp)], "one", "zero_many")
yd = row_y("pitches", 1)
rel([(r("pitches"), yd), (l("daily_pitch_stats"), yd)], "one", "zero_many", solid=True)   # FK is part of the PK
top = 14.9
rel([(1.2, box["users"][1]), (1.2, top), (12.4, top), (12.4, box["bookings"][1])], "zero_one", "zero_many")
ax.text(6.8, top+0.15, "created_by", ha="center", fontsize=9, color=GREY)
top2 = 15.5
rel([(2.4, box["users"][1]), (2.4, top2), (18.6, top2), (18.6, box["payments"][1])], "zero_one", "zero_many")
ax.text(10.5, top2+0.15, "received_by", ha="center", fontsize=9, color=GREY)

ax.text(11.2, 2.4, "audit_log has no foreign keys: MySQL does not allow them on a\npartitioned table (partitioned by year on logged_at).\nTriggers fill it; rows point to others by table_name and record_id.", fontsize=9, color=GREY, va="top")

# legend
lx, ly = 11.2, 0.3
ax.add_patch(Rectangle((lx-0.3, ly-2.0), 10.0, 2.55, fc="white", ec="#d1d5db", lw=1))
ax.text(lx, ly+0.25, "Legend", fontsize=10, fontweight="bold")
items = [("one", "exactly one"), ("zero_one", "zero or one"), ("zero_many", "zero or many")]
for i, (k, t) in enumerate(items):
    yy = ly-0.35-0.45*i
    ax.plot([lx, lx+1.2], [yy, yy], color=INK, lw=1.3, zorder=1)
    mark((lx+1.2, yy), (-1, 0), k)
    ax.text(lx+1.5, yy, t, va="center", fontsize=9)
ax.plot([lx+4.3, lx+5.9], [ly-0.35, ly-0.35], color=INK, lw=1.3)
ax.text(lx+6.1, ly-0.35, "identifying (FK is part of the PK)", va="center", fontsize=9)
ax.plot([lx+4.3, lx+5.9], [ly-0.8, ly-0.8], color=INK, lw=1.3, linestyle=(0, (5, 3)))
ax.text(lx+6.1, ly-0.8, "non-identifying", va="center", fontsize=9)
ax.text(lx+4.3, ly-1.3, "PK primary key, FK foreign key, UK unique", fontsize=9, color=GREY, va="center")

ax.set_xlim(-0.4, 21.2); ax.set_ylim(-2.2, 16.4); ax.axis("off")
ax.text(10.4, 16.1, "Football Pitch Booking: ERD (crow's foot notation)", ha="center", fontsize=14, fontweight="bold")
fig.savefig("erd.png", dpi=160, bbox_inches="tight", facecolor="white")
