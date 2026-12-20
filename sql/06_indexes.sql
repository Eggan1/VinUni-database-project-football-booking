-- Indexes added after the sample data is loaded (timings in docs/performance.md).

-- Date-range queries over all pitches: day timetable, bookings between two dates, daily summary refresh.
CREATE INDEX idx_bookings_start_status ON bookings (start_time, status);

-- Money collected between two dates, by method (covering index).
CREATE INDEX idx_payments_paid_at ON payments (paid_at, method, payment_type, amount);
