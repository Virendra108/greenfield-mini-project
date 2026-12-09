-- 00_setup_database.sql
-- Creates the three schemas and the application user.
-- Run once, as root, in MySQL Workbench. Safe to run again.
--
-- Before running: replace change_me with the password the team agreed on.
-- Put the same password in your local .env (DB_PASSWORD). Never commit it.

CREATE DATABASE IF NOT EXISTS gf_staging
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;   -- raw CSV copies

CREATE DATABASE IF NOT EXISTS gf_oltp
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;   -- normalized app database

CREATE DATABASE IF NOT EXISTS gf_dw
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;   -- star schema for reporting

-- one login for the Python scripts and the Streamlit app
CREATE USER IF NOT EXISTS 'greenfield_app'@'localhost' IDENTIFIED BY 'change_me';

-- ALL on the three schemas covers tables, stored procedures and EXECUTE,
-- but nothing outside them
GRANT ALL PRIVILEGES ON gf_staging.* TO 'greenfield_app'@'localhost';
GRANT ALL PRIVILEGES ON gf_oltp.*    TO 'greenfield_app'@'localhost';
GRANT ALL PRIVILEGES ON gf_dw.*      TO 'greenfield_app'@'localhost';

FLUSH PRIVILEGES;

SHOW DATABASES LIKE 'gf\_%';
