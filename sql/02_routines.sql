-- Football Pitch Booking System
-- Step 2: stored functions and procedures (the business rules).
--
-- The web site sets two session variables after it connects:
--   @app_key      secret used to encrypt and decrypt phone numbers
--   @app_user_id  id of the logged-in web user (written to the audit log)

DELIMITER $$

-- ---------------------------------------------------------------------------
-- Functions
-- ---------------------------------------------------------------------------

-- SHA-256 of salt + password. The salt is different for every user.
CREATE FUNCTION fn_hash_password(p_salt CHAR(32), p_password VARCHAR(100))
RETURNS CHAR(64)
DETERMINISTIC NO SQL
BEGIN
    RETURN SHA2(CONCAT(p_salt, p_password), 256);
END$$

CREATE FUNCTION fn_encrypt_phone(p_phone VARCHAR(20))
RETURNS VARBINARY(64)
NO SQL
BEGIN
    IF p_phone IS NULL OR p_phone = '' THEN
        RETURN NULL;
    END IF;
    IF @app_key IS NULL OR @app_key = '' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The encryption key is not set for this session';
    END IF;
    RETURN AES_ENCRYPT(p_phone, UNHEX(SHA2(@app_key, 256)));
END$$

-- Returns NULL when the session has no key or the wrong key.
CREATE FUNCTION fn_decrypt_phone(p_phone_enc VARBINARY(64))
RETURNS VARCHAR(20)
NO SQL
BEGIN
    IF p_phone_enc IS NULL OR @app_key IS NULL OR @app_key = '' THEN
        RETURN NULL;
    END IF;
    RETURN CONVERT(AES_DECRYPT(p_phone_enc, UNHEX(SHA2(@app_key, 256))) USING utf8mb4);
END$$

-- Price of a booking. The time is cut into 30-minute pieces and each piece is
-- charged at the rule that covers it, so a booking that crosses from off-peak
-- into peak time pays both rates. A piece with no rule means the centre is closed.
CREATE FUNCTION fn_booking_price(p_pitch_id INT, p_start DATETIME, p_end DATETIME)
RETURNS DECIMAL(12,2)
READS SQL DATA
BEGIN
    DECLARE v_type_id INT DEFAULT NULL;
    DECLARE v_time DATETIME;
    DECLARE v_rate DECIMAL(10,2);
    DECLARE v_total DECIMAL(12,2) DEFAULT 0;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_rate = NULL;

    IF p_start IS NULL OR p_end IS NULL OR p_end <= p_start THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid booking time range';
    END IF;

    SELECT pitch_type_id INTO v_type_id FROM pitches WHERE pitch_id = p_pitch_id;
    IF v_type_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Pitch not found';
    END IF;

    SET v_time = p_start;
    WHILE v_time < p_end DO
        SET v_rate = NULL;
        SELECT price_per_hour INTO v_rate
        FROM price_rules
        WHERE pitch_type_id = v_type_id
          AND day_type = IF(DAYOFWEEK(v_time) IN (1, 7), 'weekend', 'weekday')
          AND start_time <= TIME(v_time)
          AND end_time > TIME(v_time)
        LIMIT 1;
        IF v_rate IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'The centre is closed for part of that time';
        END IF;
        SET v_total = v_total + v_rate / 2;
        SET v_time = v_time + INTERVAL 30 MINUTE;
    END WHILE;
    RETURN v_total;
END$$

-- ---------------------------------------------------------------------------
-- Accounts
-- ---------------------------------------------------------------------------

-- Returns one row when the user name and password match, and no row otherwise.
-- The web site calls this with its lowest-privilege account, which cannot
-- read the users table directly.
CREATE PROCEDURE sp_login(IN p_username VARCHAR(50), IN p_password VARCHAR(100))
BEGIN
    SELECT u.user_id, u.username, u.role, u.full_name, c.customer_id
    FROM users u
    LEFT JOIN customers c ON c.user_id = u.user_id
    WHERE u.username = p_username
      AND u.is_active = 1
      AND u.password_hash = fn_hash_password(u.password_salt, p_password);
END$$

CREATE PROCEDURE sp_create_user(
    IN p_username VARCHAR(50), IN p_password VARCHAR(100),
    IN p_role VARCHAR(10), IN p_full_name VARCHAR(100))
BEGIN
    DECLARE v_salt CHAR(32);
    IF p_full_name IS NULL OR TRIM(p_full_name) = '' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The name cannot be empty';
    END IF;
    IF p_password IS NULL OR CHAR_LENGTH(p_password) < 8 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The password must have at least 8 characters';
    END IF;
    SET v_salt = HEX(RANDOM_BYTES(16));
    INSERT INTO users (username, password_salt, password_hash, role, full_name)
    VALUES (TRIM(p_username), v_salt, fn_hash_password(v_salt, p_password),
            p_role, TRIM(p_full_name));
    SELECT LAST_INSERT_ID() AS user_id;
END$$

CREATE PROCEDURE sp_set_password(IN p_user_id INT, IN p_password VARCHAR(100))
BEGIN
    DECLARE v_salt CHAR(32);
    IF p_password IS NULL OR CHAR_LENGTH(p_password) < 8 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The password must have at least 8 characters';
    END IF;
    SET v_salt = HEX(RANDOM_BYTES(16));
    UPDATE users
    SET password_salt = v_salt,
        password_hash = fn_hash_password(v_salt, p_password)
    WHERE user_id = p_user_id;
END$$

-- Adds a customer (p_customer_id is NULL) or updates one.
CREATE PROCEDURE sp_save_customer(
    IN p_customer_id INT, IN p_full_name VARCHAR(100),
    IN p_phone VARCHAR(20), IN p_email VARCHAR(100))
BEGIN
    SET p_phone = NULLIF(TRIM(p_phone), '');
    SET p_email = NULLIF(TRIM(p_email), '');
    IF p_full_name IS NULL OR TRIM(p_full_name) = '' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The name cannot be empty';
    END IF;
    IF p_phone IS NOT NULL AND p_phone NOT REGEXP '^[+]?[0-9]{8,15}$' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The phone number must have 8 to 15 digits';
    END IF;

    IF p_customer_id IS NULL THEN
        INSERT INTO customers (full_name, phone_enc, email)
        VALUES (TRIM(p_full_name), fn_encrypt_phone(p_phone), p_email);
        SELECT LAST_INSERT_ID() AS customer_id;
    ELSE
        UPDATE customers
        SET full_name = TRIM(p_full_name),
            phone_enc = fn_encrypt_phone(p_phone),
            email = p_email
        WHERE customer_id = p_customer_id;
        SELECT p_customer_id AS customer_id;
    END IF;
END$$

-- Self-registration on the web site: a login account and a customer profile
-- are created together, or not at all.
CREATE PROCEDURE sp_register_customer(
    IN p_username VARCHAR(50), IN p_password VARCHAR(100),
    IN p_full_name VARCHAR(100), IN p_phone VARCHAR(20), IN p_email VARCHAR(100))
BEGIN
    DECLARE v_salt CHAR(32);
    DECLARE v_user_id INT;
    DECLARE v_customer_id INT;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET p_phone = NULLIF(TRIM(p_phone), '');
    SET p_email = NULLIF(TRIM(p_email), '');
    IF p_password IS NULL OR CHAR_LENGTH(p_password) < 8 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The password must have at least 8 characters';
    END IF;
    IF p_full_name IS NULL OR TRIM(p_full_name) = '' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The name cannot be empty';
    END IF;
    IF p_phone IS NOT NULL AND p_phone NOT REGEXP '^[+]?[0-9]{8,15}$' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The phone number must have 8 to 15 digits';
    END IF;

    START TRANSACTION;
    SET v_salt = HEX(RANDOM_BYTES(16));
    INSERT INTO users (username, password_salt, password_hash, role, full_name)
    VALUES (TRIM(p_username), v_salt, fn_hash_password(v_salt, p_password),
            'customer', TRIM(p_full_name));
    SET v_user_id = LAST_INSERT_ID();
    INSERT INTO customers (user_id, full_name, phone_enc, email)
    VALUES (v_user_id, TRIM(p_full_name), fn_encrypt_phone(p_phone), p_email);
    SET v_customer_id = LAST_INSERT_ID();
    COMMIT;
    SELECT v_user_id AS user_id, v_customer_id AS customer_id;
END$$

-- ---------------------------------------------------------------------------
-- Bookings
-- ---------------------------------------------------------------------------

-- Creates a booking. A customer can only book for himself or herself;
-- staff and admin can book for any customer.
-- The pitch row is locked first, so two people who book the same pitch at the
-- same moment are handled one after the other and the second one is refused.
CREATE PROCEDURE sp_create_booking(
    IN p_actor_user_id INT, IN p_customer_id INT, IN p_pitch_id INT,
    IN p_start DATETIME, IN p_end DATETIME)
BEGIN
    DECLARE v_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_own_customer_id INT DEFAULT NULL;
    DECLARE v_pitch_status VARCHAR(15) DEFAULT NULL;
    DECLARE v_price DECIMAL(12,2);
    DECLARE v_booking_id INT;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SELECT role INTO v_role FROM users
    WHERE user_id = p_actor_user_id AND is_active = 1;
    IF v_role IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Unknown or inactive user';
    END IF;
    -- The customer MySQL account may only act for customers, never as staff.
    IF v_role <> 'customer' AND USER() LIKE 'fb\_customer@%' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'This connection can only act for a customer';
    END IF;

    IF v_role = 'customer' THEN
        SELECT customer_id INTO v_own_customer_id FROM customers
        WHERE user_id = p_actor_user_id;
        IF v_own_customer_id IS NULL
           OR (p_customer_id IS NOT NULL AND p_customer_id <> v_own_customer_id) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'A customer can only book for his or her own account';
        END IF;
        SET p_customer_id = v_own_customer_id;
    END IF;

    IF p_start <= NOW() THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The start time must be in the future';
    END IF;

    START TRANSACTION;

    SELECT status INTO v_pitch_status FROM pitches
    WHERE pitch_id = p_pitch_id FOR UPDATE;
    IF v_pitch_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Pitch not found';
    END IF;
    IF v_pitch_status <> 'active' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This pitch is under maintenance';
    END IF;

    SET v_price = fn_booking_price(p_pitch_id, p_start, p_end);

    -- The trigger trg_bookings_bi refuses the row if it overlaps another booking.
    INSERT INTO bookings (pitch_id, customer_id, start_time, end_time,
                          status, total_price, created_by)
    VALUES (p_pitch_id, p_customer_id, p_start, p_end,
            'confirmed', v_price, p_actor_user_id);
    SET v_booking_id = LAST_INSERT_ID();

    COMMIT;
    SELECT v_booking_id AS booking_id, v_price AS total_price;
END$$

-- Cancels a confirmed booking. If it is cancelled at least 24 hours before
-- the start, the money already paid is refunded.
CREATE PROCEDURE sp_cancel_booking(IN p_actor_user_id INT, IN p_booking_id INT)
BEGIN
    DECLARE v_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_start DATETIME;
    DECLARE v_customer_id INT;
    DECLARE v_owner_user_id INT DEFAULT NULL;
    DECLARE v_paid DECIMAL(12,2) DEFAULT 0;
    DECLARE v_refund DECIMAL(12,2) DEFAULT 0;
    DECLARE v_method VARCHAR(10);
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SELECT role INTO v_role FROM users
    WHERE user_id = p_actor_user_id AND is_active = 1;
    IF v_role IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Unknown or inactive user';
    END IF;
    -- The customer MySQL account may only act for customers, never as staff.
    IF v_role <> 'customer' AND USER() LIKE 'fb\_customer@%' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'This connection can only act for a customer';
    END IF;

    START TRANSACTION;

    SELECT status, start_time, customer_id
    INTO v_status, v_start, v_customer_id
    FROM bookings WHERE booking_id = p_booking_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found';
    END IF;

    IF v_role = 'customer' THEN
        SELECT user_id INTO v_owner_user_id FROM customers
        WHERE customer_id = v_customer_id;
        IF v_owner_user_id IS NULL OR v_owner_user_id <> p_actor_user_id THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This is not your booking';
        END IF;
        IF v_start <= NOW() THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'A booking that has started cannot be cancelled';
        END IF;
    END IF;

    IF v_status <> 'confirmed' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Only a confirmed booking can be cancelled';
    END IF;

    SELECT COALESCE(SUM(IF(payment_type = 'refund', -amount, amount)), 0)
    INTO v_paid FROM payments WHERE booking_id = p_booking_id;

    IF v_paid > 0 AND v_start >= NOW() + INTERVAL 24 HOUR THEN
        SELECT method INTO v_method FROM payments
        WHERE booking_id = p_booking_id AND payment_type <> 'refund'
        ORDER BY paid_at DESC, payment_id DESC LIMIT 1;
        INSERT INTO payments (booking_id, amount, method, payment_type, received_by)
        VALUES (p_booking_id, v_paid, v_method, 'refund',
                IF(v_role = 'customer', NULL, p_actor_user_id));
        SET v_refund = v_paid;
    END IF;

    UPDATE bookings SET status = 'cancelled', cancelled_at = NOW()
    WHERE booking_id = p_booking_id;

    COMMIT;
    SELECT v_refund AS refunded;
END$$

-- Records money received for a booking. The amount cannot be more than
-- what is still owed.
CREATE PROCEDURE sp_record_payment(
    IN p_actor_user_id INT, IN p_booking_id INT,
    IN p_amount DECIMAL(12,2), IN p_method VARCHAR(10))
BEGIN
    DECLARE v_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_total DECIMAL(12,2);
    DECLARE v_paid DECIMAL(12,2) DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SELECT role INTO v_role FROM users
    WHERE user_id = p_actor_user_id AND is_active = 1;
    IF v_role IS NULL OR v_role NOT IN ('admin', 'staff') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only staff can record a payment';
    END IF;
    IF p_amount IS NULL OR p_amount <= 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The amount must be more than zero';
    END IF;

    START TRANSACTION;

    SELECT status, total_price INTO v_status, v_total
    FROM bookings WHERE booking_id = p_booking_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found';
    END IF;
    IF v_status = 'cancelled' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A cancelled booking cannot take a payment';
    END IF;

    SELECT COALESCE(SUM(IF(payment_type = 'refund', -amount, amount)), 0)
    INTO v_paid FROM payments WHERE booking_id = p_booking_id;
    IF p_amount > v_total - v_paid THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The amount is more than the balance due';
    END IF;

    INSERT INTO payments (booking_id, amount, method, payment_type, received_by)
    VALUES (p_booking_id, p_amount, p_method,
            IF(v_paid = 0 AND p_amount < v_total, 'deposit', 'balance'),
            p_actor_user_id);

    COMMIT;
    SELECT LAST_INSERT_ID() AS payment_id,
           v_total - v_paid - p_amount AS balance_due;
END$$

-- After the match: mark a confirmed booking as completed or as a no-show.
CREATE PROCEDURE sp_set_booking_status(
    IN p_actor_user_id INT, IN p_booking_id INT, IN p_status VARCHAR(10))
BEGIN
    DECLARE v_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_start DATETIME;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SELECT role INTO v_role FROM users
    WHERE user_id = p_actor_user_id AND is_active = 1;
    IF v_role IS NULL OR v_role NOT IN ('admin', 'staff') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only staff can change the status';
    END IF;
    IF p_status NOT IN ('completed', 'no_show') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The new status must be completed or no_show';
    END IF;

    START TRANSACTION;

    SELECT status, start_time INTO v_status, v_start
    FROM bookings WHERE booking_id = p_booking_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found';
    END IF;
    IF v_status <> 'confirmed' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Only a confirmed booking can be closed';
    END IF;
    IF v_start > NOW() THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A booking cannot be closed before it starts';
    END IF;

    UPDATE bookings SET status = p_status WHERE booking_id = p_booking_id;
    COMMIT;
END$$

-- The bookings of one customer account, newest first.
CREATE PROCEDURE sp_my_bookings(IN p_user_id INT)
BEGIN
    SELECT b.booking_id, p.pitch_name, t.type_name, b.start_time, b.end_time,
           b.status, b.total_price,
           (SELECT COALESCE(SUM(IF(y.payment_type = 'refund', -y.amount, y.amount)), 0)
            FROM payments y WHERE y.booking_id = b.booking_id) AS amount_paid
    FROM bookings b
    JOIN customers c ON c.customer_id = b.customer_id
    JOIN pitches p ON p.pitch_id = b.pitch_id
    JOIN pitch_types t ON t.pitch_type_id = p.pitch_type_id
    WHERE c.user_id = p_user_id
    ORDER BY b.start_time DESC
    LIMIT 200;
END$$

-- ---------------------------------------------------------------------------
-- Reporting
-- ---------------------------------------------------------------------------

-- Rebuilds the summary table for a range of days.
-- Revenue and hours count confirmed and completed bookings only.
CREATE PROCEDURE sp_refresh_daily_stats(IN p_from DATE, IN p_to DATE)
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;
    DELETE FROM daily_pitch_stats WHERE stat_date BETWEEN p_from AND p_to;

    INSERT INTO daily_pitch_stats
        (stat_date, pitch_id, bookings_count, hours_booked, revenue,
         cancelled_count, no_show_count)
    SELECT DATE(start_time), pitch_id,
           SUM(status IN ('confirmed', 'completed')),
           SUM(IF(status IN ('confirmed', 'completed'),
                  TIMESTAMPDIFF(MINUTE, start_time, end_time) / 60, 0)),
           SUM(IF(status IN ('confirmed', 'completed'), total_price, 0)),
           SUM(status = 'cancelled'),
           SUM(status = 'no_show')
    FROM bookings
    WHERE start_time >= p_from AND start_time < p_to + INTERVAL 1 DAY
    GROUP BY DATE(start_time), pitch_id;
    COMMIT;
END$$

DELIMITER ;
