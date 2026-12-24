# Performance tuning: before and after

Written by `scripts/benchmark.py` on 2026-12-24, MySQL 8.4.9.
Each time is the median of 30 runs on a laptop, in milliseconds. The times change a little from run to run and from machine to machine; the plans and the row counts do not.

Rows in the database: bookings 115,074, payments 170,017, audit_log 285,222, daily_pitch_stats 22,110.

## Summary

| Case | Tuning step | Before (ms) | After (ms) | Faster |
|---|---|---:|---:|---:|
| Timetable of one day | `CREATE INDEX idx_bookings_start_status ON bookings (start_time, status)` | 16.64 | 0.80 | 21 times |
| Money received in one month, by method | `CREATE INDEX idx_payments_paid_at ON payments (paid_at, method, payment_type, amount)` | 21.19 | 2.22 | 10 times |
| Monthly revenue report | Summary table `daily_pitch_stats`, kept up to date by `sp_refresh_daily_stats` | 77.91 | 12.96 | 6 times |
| Audit log of one month | `PARTITION BY RANGE COLUMNS (logged_at)`, one partition per year | 40.03 | 12.76 | 3 times |
| Overlap check of a new booking | Rewrite the query: add `start_time > new start - 180 minutes` | 9.94 | 0.13 | 75 times |

## 1. Timetable of one day

The timetable page asks for all bookings of one day on all pitches. The only index on the start time was (pitch_id, start_time), which starts with the pitch, so MySQL could not jump to the day.

Tuning step: `CREATE INDEX idx_bookings_start_status ON bookings (start_time, status)`

**Before:** 16.64 ms

```sql
SELECT pitch_id, start_time, end_time FROM bookings WHERE start_time >= '2026-06-13' AND start_time < '2026-06-14' AND status <> 'cancelled'
```

Execution plan:

- table bookings; type ALL; key none; rows 114908; Using where

**After:** 0.80 ms

```sql
SELECT pitch_id, start_time, end_time FROM bookings WHERE start_time >= '2026-06-13' AND start_time < '2026-06-14' AND status <> 'cancelled'
```

Execution plan:

- table bookings; type range; key idx_bookings_start_status; rows 85; Using index condition


## 2. Money received in one month, by method

Used by the reports page. Without an index on paid_at every payment is read. The new index also holds the other three columns the query needs (a covering index), so the table itself is not touched.

Tuning step: `CREATE INDEX idx_payments_paid_at ON payments (paid_at, method, payment_type, amount)`

**Before:** 21.19 ms

```sql
SELECT method, SUM(IF(payment_type = 'refund', -amount, amount)) AS net FROM payments WHERE paid_at >= '2026-05-01' AND paid_at < '2026-06-01' GROUP BY method
```

Execution plan:

- table payments; type ALL; key none; rows 169818; Using where; Using temporary

**After:** 2.22 ms

```sql
SELECT method, SUM(IF(payment_type = 'refund', -amount, amount)) AS net FROM payments WHERE paid_at >= '2026-05-01' AND paid_at < '2026-06-01' GROUP BY method
```

Execution plan:

- table payments; type range; key idx_payments_paid_at; rows 3538; Using where; Using index; Using temporary


## 3. Monthly revenue report

The report needs totals for every month of every year. Calculating them from the bookings table reads every booking each time the page opens. The summary table daily_pitch_stats holds one row per pitch per day, and the view v_monthly_revenue reads that instead.

Tuning step: Summary table `daily_pitch_stats`, kept up to date by `sp_refresh_daily_stats`

**Before:** 77.91 ms

```sql
SELECT YEAR(start_time) AS y, MONTH(start_time) AS m, SUM(status IN ('confirmed', 'completed')) AS bookings, SUM(IF(status IN ('confirmed', 'completed'), total_price, 0)) AS revenue FROM bookings GROUP BY YEAR(start_time), MONTH(start_time)
```

Execution plan:

- table bookings; type ALL; key none; rows 114864; Using temporary

**After:** 12.96 ms

```sql
SELECT * FROM v_monthly_revenue
```

Execution plan:

- table <derived2>; type ALL; key none; rows 21898
- table <derived3>; type ALL; key none; rows 21898; Using filesort
- table daily_pitch_stats; type ALL; key none; rows 21898; Using temporary


## 4. Audit log of one month

The audit log only grows and is almost always read for a recent period. It is partitioned by year, so a question about one month reads one partition. The "before" side is a copy of the same rows in a table without partitions, made only for this test.

Tuning step: `PARTITION BY RANGE COLUMNS (logged_at)`, one partition per year

**Before:** 40.03 ms

```sql
SELECT table_name, action, COUNT(*) FROM audit_log_flat WHERE logged_at >= '2026-11-01' AND logged_at < '2026-12-01' GROUP BY table_name, action
```

Execution plan:

- table audit_log_flat; type ALL; key none; rows 285934; Using where; Using temporary

**After:** 12.76 ms

```sql
SELECT table_name, action, COUNT(*) FROM audit_log WHERE logged_at >= '2026-11-01' AND logged_at < '2026-12-01' GROUP BY table_name, action
```

Execution plan:

- table audit_log; type ALL; key none; rows 65933; partitions p2026; Using where; Using temporary


## 5. Overlap check of a new booking

The trigger that refuses double bookings runs this check for every new booking. Written the plain way, it has to look at every earlier booking of the pitch when the time is free. Because a booking is at most 180 minutes long (a check constraint), only bookings that start in the 180 minutes before can overlap. Adding that bound lets the index (pitch_id, start_time) go straight to those few rows.

Tuning step: Rewrite the query: add `start_time > new start - 180 minutes`

**Before:** 9.94 ms

```sql
SELECT EXISTS (SELECT 1 FROM bookings WHERE pitch_id = 1 AND status <> 'cancelled' AND start_time < '2031-01-06 19:30' AND end_time > '2031-01-06 18:00') AS taken
```

Execution plan:

- table None; type None; key none; rows None; No tables used
- table bookings; type range; key idx_bookings_pitch_start; rows 19110; Using index condition; Using where

**After:** 0.13 ms

```sql
SELECT EXISTS (SELECT 1 FROM bookings WHERE pitch_id = 1 AND status <> 'cancelled' AND start_time < '2031-01-06 19:30' AND start_time > '2031-01-06 18:00' - INTERVAL 180 MINUTE AND end_time > '2031-01-06 18:00') AS taken
```

Execution plan:

- table None; type None; key none; rows None; No tables used
- table bookings; type range; key idx_bookings_pitch_start; rows 1; Using index condition; Using where
