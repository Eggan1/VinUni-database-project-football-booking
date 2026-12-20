-- Tables, keys and constraints (3NF, except the summary table daily_pitch_stats).

-- Web logins. Only a random salt and SHA-256(salt + password) are stored.
CREATE TABLE users (
    user_id        INT           NOT NULL AUTO_INCREMENT,
    username       VARCHAR(50)   NOT NULL,
    password_salt  CHAR(32)      NOT NULL,
    password_hash  CHAR(64)      NOT NULL,
    role           ENUM('admin', 'staff', 'customer') NOT NULL DEFAULT 'customer',
    full_name      VARCHAR(100)  NOT NULL,
    is_active      TINYINT(1)    NOT NULL DEFAULT 1,
    created_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_users_username (username),
    CONSTRAINT chk_users_username CHECK (CHAR_LENGTH(username) >= 3)
);

-- A customer may have a login (user_id) or be a walk-in. The phone is stored AES-encrypted.
CREATE TABLE customers (
    customer_id  INT            NOT NULL AUTO_INCREMENT,
    user_id      INT            NULL,
    full_name    VARCHAR(100)   NOT NULL,
    phone_enc    VARBINARY(64)  NULL,
    email        VARCHAR(100)   NULL,
    created_at   DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (customer_id),
    UNIQUE KEY uq_customers_user (user_id),
    UNIQUE KEY uq_customers_email (email),
    KEY idx_customers_name (full_name),
    CONSTRAINT fk_customers_user FOREIGN KEY (user_id)
        REFERENCES users (user_id) ON DELETE SET NULL,
    CONSTRAINT chk_customers_email CHECK (email IS NULL OR email LIKE '_%@_%._%')
);

CREATE TABLE pitch_types (
    pitch_type_id     INT          NOT NULL AUTO_INCREMENT,
    type_name         VARCHAR(30)  NOT NULL,
    players_per_side  TINYINT      NOT NULL,
    PRIMARY KEY (pitch_type_id),
    UNIQUE KEY uq_pitch_types_name (type_name),
    CONSTRAINT chk_pitch_types_players CHECK (players_per_side BETWEEN 3 AND 11)
);

CREATE TABLE pitches (
    pitch_id       INT          NOT NULL AUTO_INCREMENT,
    pitch_name     VARCHAR(50)  NOT NULL,
    pitch_type_id  INT          NOT NULL,
    surface        ENUM('artificial', 'natural') NOT NULL DEFAULT 'artificial',
    status         ENUM('active', 'maintenance') NOT NULL DEFAULT 'active',
    PRIMARY KEY (pitch_id),
    UNIQUE KEY uq_pitches_name (pitch_name),
    CONSTRAINT fk_pitches_type FOREIGN KEY (pitch_type_id)
        REFERENCES pitch_types (pitch_type_id)
);

-- Price per hour by pitch type, day type and time band. The centre is open only in priced bands.
CREATE TABLE price_rules (
    price_rule_id   INT            NOT NULL AUTO_INCREMENT,
    pitch_type_id   INT            NOT NULL,
    day_type        ENUM('weekday', 'weekend') NOT NULL,
    start_time      TIME           NOT NULL,
    end_time        TIME           NOT NULL,
    price_per_hour  DECIMAL(10,2)  NOT NULL,
    PRIMARY KEY (price_rule_id),
    UNIQUE KEY uq_price_rules_band (pitch_type_id, day_type, start_time),
    CONSTRAINT fk_price_rules_type FOREIGN KEY (pitch_type_id)
        REFERENCES pitch_types (pitch_type_id),
    CONSTRAINT chk_price_rules_time CHECK (start_time < end_time),
    CONSTRAINT chk_price_rules_price CHECK (price_per_hour > 0)
);

-- total_price is stored so the agreed price survives later changes to price_rules.
CREATE TABLE bookings (
    booking_id    INT            NOT NULL AUTO_INCREMENT,
    pitch_id      INT            NOT NULL,
    customer_id   INT            NOT NULL,
    start_time    DATETIME       NOT NULL,
    end_time      DATETIME       NOT NULL,
    status        ENUM('confirmed', 'completed', 'cancelled', 'no_show')
                                 NOT NULL DEFAULT 'confirmed',
    total_price   DECIMAL(12,2)  NOT NULL,
    created_by    INT            NULL,
    created_at    DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cancelled_at  DATETIME       NULL,
    PRIMARY KEY (booking_id),
    -- Overlap check and day timetable.
    KEY idx_bookings_pitch_start (pitch_id, start_time),
    CONSTRAINT fk_bookings_pitch FOREIGN KEY (pitch_id)
        REFERENCES pitches (pitch_id),
    CONSTRAINT fk_bookings_customer FOREIGN KEY (customer_id)
        REFERENCES customers (customer_id),
    CONSTRAINT fk_bookings_created_by FOREIGN KEY (created_by)
        REFERENCES users (user_id) ON DELETE SET NULL,
    CONSTRAINT chk_bookings_order CHECK (end_time > start_time),
    CONSTRAINT chk_bookings_same_day CHECK (DATE(start_time) = DATE(end_time)),
    -- 60 to 180 minutes in 30-minute steps, starting on the hour or half hour.
    CONSTRAINT chk_bookings_length CHECK (
        TIMESTAMPDIFF(MINUTE, start_time, end_time) BETWEEN 60 AND 180
        AND TIMESTAMPDIFF(MINUTE, start_time, end_time) % 30 = 0),
    CONSTRAINT chk_bookings_start CHECK (
        MINUTE(start_time) IN (0, 30) AND SECOND(start_time) = 0),
    CONSTRAINT chk_bookings_price CHECK (total_price >= 0),
    CONSTRAINT chk_bookings_cancelled CHECK (
        (status = 'cancelled') = (cancelled_at IS NOT NULL))
);

-- Deposits, balance payments and refunds. Amounts are positive; the type gives the sign.
CREATE TABLE payments (
    payment_id    INT            NOT NULL AUTO_INCREMENT,
    booking_id    INT            NOT NULL,
    amount        DECIMAL(12,2)  NOT NULL,
    method        ENUM('cash', 'transfer', 'card') NOT NULL,
    payment_type  ENUM('deposit', 'balance', 'refund') NOT NULL,
    paid_at       DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    received_by   INT            NULL,
    PRIMARY KEY (payment_id),
    CONSTRAINT fk_payments_booking FOREIGN KEY (booking_id)
        REFERENCES bookings (booking_id),
    CONSTRAINT fk_payments_received_by FOREIGN KEY (received_by)
        REFERENCES users (user_id) ON DELETE SET NULL,
    CONSTRAINT chk_payments_amount CHECK (amount > 0)
);

-- Written by triggers. Partitioned by year on logged_at.
CREATE TABLE audit_log (
    log_id       BIGINT       NOT NULL AUTO_INCREMENT,
    logged_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    table_name   VARCHAR(30)  NOT NULL,
    action       ENUM('INSERT', 'UPDATE', 'DELETE') NOT NULL,
    record_id    INT          NOT NULL,
    app_user_id  INT          NULL,
    db_user      VARCHAR(100) NOT NULL,
    old_values   JSON         NULL,
    new_values   JSON         NULL,
    PRIMARY KEY (log_id, logged_at),
    KEY idx_audit_record (table_name, record_id)
)
PARTITION BY RANGE COLUMNS (logged_at) (
    PARTITION p2022 VALUES LESS THAN ('2023-01-01'),
    PARTITION p2023 VALUES LESS THAN ('2024-01-01'),
    PARTITION p2024 VALUES LESS THAN ('2025-01-01'),
    PARTITION p2025 VALUES LESS THAN ('2026-01-01'),
    PARTITION p2026 VALUES LESS THAN ('2027-01-01'),
    PARTITION p2027 VALUES LESS THAN ('2028-01-01'),
    PARTITION pmax  VALUES LESS THAN (MAXVALUE)
);

-- One row per pitch per day for reports. Filled by sp_refresh_daily_stats.
CREATE TABLE daily_pitch_stats (
    stat_date        DATE           NOT NULL,
    pitch_id         INT            NOT NULL,
    bookings_count   INT            NOT NULL DEFAULT 0,
    hours_booked     DECIMAL(6,1)   NOT NULL DEFAULT 0,
    revenue          DECIMAL(14,2)  NOT NULL DEFAULT 0,
    cancelled_count  INT            NOT NULL DEFAULT 0,
    no_show_count    INT            NOT NULL DEFAULT 0,
    PRIMARY KEY (stat_date, pitch_id),
    CONSTRAINT fk_daily_stats_pitch FOREIGN KEY (pitch_id)
        REFERENCES pitches (pitch_id) ON DELETE CASCADE
);
