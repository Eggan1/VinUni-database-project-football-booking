-- Football Pitch Booking System
-- Step 5: MySQL roles, accounts and least-privilege grants.
--
-- The web site connects with a different MySQL account for each role of the
-- logged-in user, so these grants are enforced by the database itself.
--
--   fb_customer  visitors and customers: can see pitches, prices and which
--                times are taken, and can only change data through procedures.
--   fb_staff     front desk: customers, bookings and payments, no reports,
--                no user accounts, no audit log.
--   fb_admin     owner: everything inside this database, nothing outside it.
--
-- The accounts are created locked and without a password. Give each one a
-- password and unlock it with, for example:
--   ALTER USER 'fb_staff'@'localhost' IDENTIFIED BY '<password>' ACCOUNT UNLOCK;
-- (scripts/setup_db.py does this with the passwords in the .env file.)

CREATE ROLE IF NOT EXISTS 'fb_role_customer', 'fb_role_staff', 'fb_role_admin';

-- Customer role --------------------------------------------------------------
GRANT SELECT ON football_booking.pitch_types       TO 'fb_role_customer';
GRANT SELECT ON football_booking.pitches           TO 'fb_role_customer';
GRANT SELECT ON football_booking.price_rules       TO 'fb_role_customer';
GRANT SELECT ON football_booking.v_public_schedule TO 'fb_role_customer';
GRANT EXECUTE ON PROCEDURE football_booking.sp_login             TO 'fb_role_customer';
GRANT EXECUTE ON PROCEDURE football_booking.sp_register_customer TO 'fb_role_customer';
GRANT EXECUTE ON PROCEDURE football_booking.sp_create_booking    TO 'fb_role_customer';
GRANT EXECUTE ON PROCEDURE football_booking.sp_cancel_booking    TO 'fb_role_customer';
GRANT EXECUTE ON PROCEDURE football_booking.sp_my_bookings       TO 'fb_role_customer';
GRANT EXECUTE ON FUNCTION  football_booking.fn_booking_price     TO 'fb_role_customer';

-- Staff role: everything a customer can do, plus the front-desk work ----------
GRANT 'fb_role_customer' TO 'fb_role_staff';
GRANT SELECT ON football_booking.v_customers       TO 'fb_role_staff';
GRANT SELECT ON football_booking.v_booking_details TO 'fb_role_staff';
GRANT SELECT ON football_booking.payments          TO 'fb_role_staff';
-- A staff member can delete a customer (only one without bookings, because of
-- the foreign key). SELECT on the key column is needed for the WHERE clause.
GRANT SELECT (customer_id), DELETE ON football_booking.customers TO 'fb_role_staff';
GRANT EXECUTE ON PROCEDURE football_booking.sp_save_customer      TO 'fb_role_staff';
GRANT EXECUTE ON PROCEDURE football_booking.sp_record_payment     TO 'fb_role_staff';
GRANT EXECUTE ON PROCEDURE football_booking.sp_set_booking_status TO 'fb_role_staff';

-- Admin role: full rights on this database only, and no right to grant -------
GRANT ALL PRIVILEGES ON football_booking.* TO 'fb_role_admin';

-- Accounts --------------------------------------------------------------------
CREATE USER IF NOT EXISTS 'fb_customer'@'localhost' ACCOUNT LOCK;
CREATE USER IF NOT EXISTS 'fb_staff'@'localhost'    ACCOUNT LOCK;
CREATE USER IF NOT EXISTS 'fb_admin'@'localhost'    ACCOUNT LOCK;

GRANT 'fb_role_customer' TO 'fb_customer'@'localhost';
GRANT 'fb_role_staff'    TO 'fb_staff'@'localhost';
GRANT 'fb_role_admin'    TO 'fb_admin'@'localhost';

SET DEFAULT ROLE 'fb_role_customer' TO 'fb_customer'@'localhost';
SET DEFAULT ROLE 'fb_role_staff'    TO 'fb_staff'@'localhost';
SET DEFAULT ROLE 'fb_role_admin'    TO 'fb_admin'@'localhost';
