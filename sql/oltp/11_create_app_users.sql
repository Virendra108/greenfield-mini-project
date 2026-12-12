-- 11_create_app_users.sql
-- Login accounts for the Streamlit app.
--
-- Three roles:
--   admin   everything, including deletes, user accounts and warehouse refresh
--   hr      dashboards + adding and updating employees, projects and reviews
--   viewer  dashboards only (read-only)
--
-- Passwords are never stored, only a salted scrypt hash made by
-- greenfield.auth.passwords. After 5 wrong passwords in a row the account is
-- locked for 15 minutes (locked_until).
--
-- The table is separate from the HR data on purpose: the full OLTP reload
-- (sp_load_oltp_from_staging) empties the HR tables but never touches it.
-- Safe to run again; it only creates the table when it is missing.
--
-- Create the first admin with:  python scripts/create_user.py --role admin

USE gf_oltp;

CREATE TABLE IF NOT EXISTS app_users (
    user_id              INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    username             VARCHAR(50)   NOT NULL,
    full_name            VARCHAR(100)  NOT NULL,
    role                 ENUM('admin', 'hr', 'viewer') NOT NULL DEFAULT 'viewer',
    password_hash        VARCHAR(255)  NOT NULL,
    is_active            TINYINT(1)    NOT NULL DEFAULT 1,
    must_change_password TINYINT(1)    NOT NULL DEFAULT 1,   -- set when an admin picks the password
    failed_logins        SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    locked_until         DATETIME      NULL,
    last_login_at        DATETIME      NULL,
    created_at           DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_app_users_username (username),
    CONSTRAINT chk_app_users_username CHECK (REGEXP_LIKE(username, '^[a-z0-9._-]{3,50}$', 'c'))
);

SELECT role, COUNT(*) AS users, SUM(is_active) AS active
FROM app_users
GROUP BY role;
