-- Football Pitch Booking System
-- Step 4: triggers for data validation and for the audit log.

DELIMITER $$

-- ---------------------------------------------------------------------------
-- Validation
-- ---------------------------------------------------------------------------

-- No two active bookings on the same pitch may overlap.
-- A booking is at most 180 minutes long (check constraint), so only rows that
-- start less than 180 minutes before the new one can overlap it. That bound
-- lets the check read a few rows of idx_bookings_pitch_start instead of the
-- whole history of the pitch.
CREATE TRIGGER trg_bookings_bi BEFORE INSERT ON bookings
FOR EACH ROW
BEGIN
    IF NEW.status = 'cancelled' THEN
        SET NEW.cancelled_at = COALESCE(NEW.cancelled_at, NOW());
    ELSE
        SET NEW.cancelled_at = NULL;
        IF EXISTS (
            SELECT 1 FROM bookings
            WHERE pitch_id = NEW.pitch_id
              AND status <> 'cancelled'
              AND start_time < NEW.end_time
              AND start_time > NEW.start_time - INTERVAL 180 MINUTE
              AND end_time > NEW.start_time
        ) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'This pitch is already booked for that time';
        END IF;
    END IF;
END$$

-- The same rule when a booking is moved, or when a cancelled booking is reopened.
CREATE TRIGGER trg_bookings_bu BEFORE UPDATE ON bookings
FOR EACH ROW
BEGIN
    IF NEW.status = 'cancelled' THEN
        SET NEW.cancelled_at = COALESCE(NEW.cancelled_at, NOW());
    ELSE
        SET NEW.cancelled_at = NULL;
        IF (NEW.pitch_id <> OLD.pitch_id
            OR NEW.start_time <> OLD.start_time
            OR NEW.end_time <> OLD.end_time
            OR OLD.status = 'cancelled')
           AND EXISTS (
            SELECT 1 FROM bookings
            WHERE pitch_id = NEW.pitch_id
              AND booking_id <> OLD.booking_id
              AND status <> 'cancelled'
              AND start_time < NEW.end_time
              AND start_time > NEW.start_time - INTERVAL 180 MINUTE
              AND end_time > NEW.start_time
        ) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'This pitch is already booked for that time';
        END IF;
    END IF;
END$$

-- Two price rules for the same pitch type and day type may not overlap,
-- otherwise the price of a booking would not be clear.
CREATE TRIGGER trg_price_rules_bi BEFORE INSERT ON price_rules
FOR EACH ROW
BEGIN
    IF EXISTS (
        SELECT 1 FROM price_rules
        WHERE pitch_type_id = NEW.pitch_type_id
          AND day_type = NEW.day_type
          AND start_time < NEW.end_time
          AND end_time > NEW.start_time
    ) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'This price rule overlaps another rule';
    END IF;
END$$

CREATE TRIGGER trg_price_rules_bu BEFORE UPDATE ON price_rules
FOR EACH ROW
BEGIN
    IF EXISTS (
        SELECT 1 FROM price_rules
        WHERE pitch_type_id = NEW.pitch_type_id
          AND day_type = NEW.day_type
          AND price_rule_id <> OLD.price_rule_id
          AND start_time < NEW.end_time
          AND end_time > NEW.start_time
    ) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'This price rule overlaps another rule';
    END IF;
END$$

-- ---------------------------------------------------------------------------
-- Audit log
-- USER() is the MySQL account of the connection; @app_user_id is the web user.
-- ---------------------------------------------------------------------------

CREATE TRIGGER trg_bookings_ai AFTER INSERT ON bookings
FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user, new_values)
    VALUES ('bookings', 'INSERT', NEW.booking_id, @app_user_id, USER(),
            JSON_OBJECT('pitch_id', NEW.pitch_id, 'customer_id', NEW.customer_id,
                        'start_time', DATE_FORMAT(NEW.start_time, '%Y-%m-%d %H:%i'),
                        'end_time', DATE_FORMAT(NEW.end_time, '%Y-%m-%d %H:%i'),
                        'status', NEW.status, 'total_price', NEW.total_price));
END$$

CREATE TRIGGER trg_bookings_au AFTER UPDATE ON bookings
FOR EACH ROW
BEGIN
    IF NEW.pitch_id <> OLD.pitch_id OR NEW.customer_id <> OLD.customer_id
       OR NEW.start_time <> OLD.start_time OR NEW.end_time <> OLD.end_time
       OR NEW.status <> OLD.status OR NEW.total_price <> OLD.total_price THEN
        INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user,
                               old_values, new_values)
        VALUES ('bookings', 'UPDATE', NEW.booking_id, @app_user_id, USER(),
                JSON_OBJECT('pitch_id', OLD.pitch_id, 'customer_id', OLD.customer_id,
                            'start_time', DATE_FORMAT(OLD.start_time, '%Y-%m-%d %H:%i'),
                            'end_time', DATE_FORMAT(OLD.end_time, '%Y-%m-%d %H:%i'),
                            'status', OLD.status, 'total_price', OLD.total_price),
                JSON_OBJECT('pitch_id', NEW.pitch_id, 'customer_id', NEW.customer_id,
                            'start_time', DATE_FORMAT(NEW.start_time, '%Y-%m-%d %H:%i'),
                            'end_time', DATE_FORMAT(NEW.end_time, '%Y-%m-%d %H:%i'),
                            'status', NEW.status, 'total_price', NEW.total_price));
    END IF;
END$$

CREATE TRIGGER trg_bookings_ad AFTER DELETE ON bookings
FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user, old_values)
    VALUES ('bookings', 'DELETE', OLD.booking_id, @app_user_id, USER(),
            JSON_OBJECT('pitch_id', OLD.pitch_id, 'customer_id', OLD.customer_id,
                        'start_time', DATE_FORMAT(OLD.start_time, '%Y-%m-%d %H:%i'),
                        'end_time', DATE_FORMAT(OLD.end_time, '%Y-%m-%d %H:%i'),
                        'status', OLD.status, 'total_price', OLD.total_price));
END$$

CREATE TRIGGER trg_payments_ai AFTER INSERT ON payments
FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user, new_values)
    VALUES ('payments', 'INSERT', NEW.payment_id, @app_user_id, USER(),
            JSON_OBJECT('booking_id', NEW.booking_id, 'amount', NEW.amount,
                        'method', NEW.method, 'payment_type', NEW.payment_type));
END$$

CREATE TRIGGER trg_price_rules_au AFTER UPDATE ON price_rules
FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user,
                           old_values, new_values)
    VALUES ('price_rules', 'UPDATE', NEW.price_rule_id, @app_user_id, USER(),
            JSON_OBJECT('start_time', TIME_FORMAT(OLD.start_time, '%H:%i'),
                        'end_time', TIME_FORMAT(OLD.end_time, '%H:%i'),
                        'price_per_hour', OLD.price_per_hour),
            JSON_OBJECT('start_time', TIME_FORMAT(NEW.start_time, '%H:%i'),
                        'end_time', TIME_FORMAT(NEW.end_time, '%H:%i'),
                        'price_per_hour', NEW.price_per_hour));
END$$

CREATE TRIGGER trg_pitches_au AFTER UPDATE ON pitches
FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user,
                           old_values, new_values)
    VALUES ('pitches', 'UPDATE', NEW.pitch_id, @app_user_id, USER(),
            JSON_OBJECT('pitch_name', OLD.pitch_name, 'pitch_type_id', OLD.pitch_type_id,
                        'surface', OLD.surface, 'status', OLD.status),
            JSON_OBJECT('pitch_name', NEW.pitch_name, 'pitch_type_id', NEW.pitch_type_id,
                        'surface', NEW.surface, 'status', NEW.status));
END$$

-- Password values are never written to the log, only the fact that they changed.
CREATE TRIGGER trg_users_au AFTER UPDATE ON users
FOR EACH ROW
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, app_user_id, db_user,
                           old_values, new_values)
    VALUES ('users', 'UPDATE', NEW.user_id, @app_user_id, USER(),
            JSON_OBJECT('role', OLD.role, 'is_active', OLD.is_active,
                        'full_name', OLD.full_name),
            JSON_OBJECT('role', NEW.role, 'is_active', NEW.is_active,
                        'full_name', NEW.full_name,
                        'password_changed', NEW.password_hash <> OLD.password_hash));
END$$

DELIMITER ;
