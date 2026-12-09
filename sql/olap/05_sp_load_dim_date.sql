-- 05_sp_load_dim_date.sql
-- Stored procedure that fills dim_date with one row per calendar day.
--
-- Uses a recursive CTE to generate the days. Days that already exist are
-- skipped, so the range can be extended later without reloading.
--
-- Run:  CALL gf_dw.sp_load_dim_date('2015-01-01', '2030-12-31');

USE gf_dw;

DROP PROCEDURE IF EXISTS sp_load_dim_date;

DELIMITER $$

CREATE PROCEDURE sp_load_dim_date(IN p_from DATE, IN p_to DATE)
BEGIN
    IF p_from IS NULL OR p_to IS NULL OR p_to < p_from THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'sp_load_dim_date: give a valid date range';
    END IF;

    -- MySQL stops recursive CTEs after 1000 rounds by default; we need one per day
    SET SESSION cte_max_recursion_depth = GREATEST(1000, DATEDIFF(p_to, p_from) + 1);

    INSERT INTO dim_date (
        date_key, full_date, day_of_month, day_name, month_number, month_name,
        quarter_number, half_year, year_number, is_weekend
    )
    WITH RECURSIVE calendar AS (
        SELECT p_from AS cal_date
        UNION ALL
        SELECT cal_date + INTERVAL 1 DAY FROM calendar WHERE cal_date < p_to
    )
    SELECT CAST(DATE_FORMAT(cal_date, '%Y%m%d') AS UNSIGNED),
           cal_date,
           DAY(cal_date),
           DAYNAME(cal_date),
           MONTH(cal_date),
           MONTHNAME(cal_date),
           QUARTER(cal_date),
           IF(MONTH(cal_date) <= 6, 'H1', 'H2'),
           YEAR(cal_date),
           DAYOFWEEK(cal_date) IN (1, 7)          -- 1 = Sunday, 7 = Saturday
    FROM calendar c
    WHERE NOT EXISTS (SELECT 1 FROM dim_date d WHERE d.full_date = c.cal_date);

    SELECT ROW_COUNT() AS days_added, (SELECT COUNT(*) FROM dim_date) AS days_total;
END$$

DELIMITER ;
