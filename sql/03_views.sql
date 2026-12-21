-- Football Pitch Booking System
-- Step 3: views for the web pages and for reports.

-- What a customer may see of the timetable: which times are taken,
-- but not who booked them.
CREATE VIEW v_public_schedule AS
SELECT pitch_id, start_time, end_time
FROM bookings
WHERE status <> 'cancelled';

-- Customers with the phone number decrypted, for staff and admin.
-- The phone shows as NULL if the session does not have the key.
CREATE VIEW v_customers AS
SELECT c.customer_id, c.full_name, fn_decrypt_phone(c.phone_enc) AS phone,
       c.email, c.user_id, u.username, c.created_at
FROM customers c
LEFT JOIN users u ON u.user_id = c.user_id;

-- One row per booking with names and the money paid so far.
CREATE VIEW v_booking_details AS
SELECT b.booking_id, b.pitch_id, p.pitch_name, t.type_name,
       b.customer_id, c.full_name AS customer_name,
       b.start_time, b.end_time,
       TIMESTAMPDIFF(MINUTE, b.start_time, b.end_time) AS minutes,
       b.status, b.total_price,
       (SELECT COALESCE(SUM(IF(y.payment_type = 'refund', -y.amount, y.amount)), 0)
        FROM payments y WHERE y.booking_id = b.booking_id) AS amount_paid,
       b.created_by, b.created_at, b.cancelled_at
FROM bookings b
JOIN pitches p ON p.pitch_id = b.pitch_id
JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id
JOIN customers c ON c.customer_id = b.customer_id;

-- ---------------------------------------------------------------------------
-- Reports. These read the summary table daily_pitch_stats.
-- ---------------------------------------------------------------------------

-- Daily totals with a 7-day moving average of revenue.
CREATE VIEW v_daily_revenue AS
SELECT stat_date, bookings_count, hours_booked, revenue,
       ROUND(AVG(revenue) OVER (ORDER BY stat_date
                                ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 0)
           AS revenue_7day_avg
FROM (
    SELECT stat_date,
           SUM(bookings_count) AS bookings_count,
           SUM(hours_booked) AS hours_booked,
           SUM(revenue) AS revenue
    FROM daily_pitch_stats
    GROUP BY stat_date
) d;

-- Monthly totals, change against the month before, and running total for the year.
CREATE VIEW v_monthly_revenue AS
SELECT stat_year, stat_month, bookings_count, hours_booked, revenue,
       LAG(revenue) OVER (ORDER BY stat_year, stat_month) AS previous_revenue,
       ROUND(100 * (revenue - LAG(revenue) OVER (ORDER BY stat_year, stat_month))
             / NULLIF(LAG(revenue) OVER (ORDER BY stat_year, stat_month), 0), 1)
           AS change_pct,
       SUM(revenue) OVER (PARTITION BY stat_year ORDER BY stat_month) AS revenue_ytd
FROM (
    SELECT YEAR(stat_date) AS stat_year, MONTH(stat_date) AS stat_month,
           SUM(bookings_count) AS bookings_count,
           SUM(hours_booked) AS hours_booked,
           SUM(revenue) AS revenue
    FROM daily_pitch_stats
    GROUP BY YEAR(stat_date), MONTH(stat_date)
) m;

-- Annual totals with the cancellation and no-show rates.
CREATE VIEW v_annual_summary AS
SELECT stat_year, bookings_count, hours_booked, revenue,
       cancelled_count, no_show_count,
       ROUND(100 * cancelled_count
             / NULLIF(bookings_count + cancelled_count + no_show_count, 0), 1)
           AS cancelled_pct,
       ROUND(100 * no_show_count
             / NULLIF(bookings_count + cancelled_count + no_show_count, 0), 1)
           AS no_show_pct,
       ROUND(100 * (revenue - LAG(revenue) OVER (ORDER BY stat_year))
             / NULLIF(LAG(revenue) OVER (ORDER BY stat_year), 0), 1) AS change_pct
FROM (
    SELECT YEAR(stat_date) AS stat_year,
           SUM(bookings_count) AS bookings_count,
           SUM(hours_booked) AS hours_booked,
           SUM(revenue) AS revenue,
           SUM(cancelled_count) AS cancelled_count,
           SUM(no_show_count) AS no_show_count
    FROM daily_pitch_stats
    GROUP BY YEAR(stat_date)
) y;

-- Pitches ranked by revenue inside each year.
CREATE VIEW v_pitch_yearly_rank AS
SELECT stat_year, pitch_id, pitch_name, type_name, hours_booked, revenue,
       RANK() OVER (PARTITION BY stat_year ORDER BY revenue DESC) AS revenue_rank
FROM (
    SELECT YEAR(s.stat_date) AS stat_year, s.pitch_id, p.pitch_name, t.type_name,
           SUM(s.hours_booked) AS hours_booked,
           SUM(s.revenue) AS revenue
    FROM daily_pitch_stats s
    JOIN pitches p ON p.pitch_id = s.pitch_id
    JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id
    GROUP BY YEAR(s.stat_date), s.pitch_id, p.pitch_name, t.type_name
) r;

-- Customers ranked by spending inside each year (reads the bookings table).
CREATE VIEW v_customer_yearly_rank AS
SELECT booking_year, customer_id, full_name, bookings_count, spending,
       RANK() OVER (PARTITION BY booking_year ORDER BY spending DESC) AS spending_rank
FROM (
    SELECT YEAR(b.start_time) AS booking_year, b.customer_id, c.full_name,
           COUNT(*) AS bookings_count,
           SUM(b.total_price) AS spending
    FROM bookings b
    JOIN customers c ON c.customer_id = b.customer_id
    WHERE b.status IN ('confirmed', 'completed')
    GROUP BY YEAR(b.start_time), b.customer_id, c.full_name
) s;
