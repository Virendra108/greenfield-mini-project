-- 07_sp_load_fact_reviews.sql
-- Stored procedure that loads fact_performance_reviews from gf_oltp.
--
-- Only reviews that are not in the fact table yet are inserted (matched on
-- review_id), so it can run after every new review without duplicates.
--
-- The reviews still missing from the fact table are found once, up front,
-- and kept in a temporary table. That anti-join is the expensive part
-- (210k reviews), so it must not be repeated for every batch: the app calls
-- this procedure after each saved review and needs it to be quick.
--
-- The rows are loaded in batches, one review year at a time. Each batch is
-- its own INSERT (and commit), which keeps transactions and lock time small
-- and shows progress per year. If a batch fails, the years before it stay
-- loaded and the next run simply continues with what is missing.
--
-- The key part is the point-in-time join: a review is linked to the
-- dim_employee version that was valid ON THE REVIEW DATE, not today's
-- version. A 2022 review of someone who moved from Sales to R&D in 2024
-- therefore still counts for Sales. The department comes from that same
-- version. ROW_NUMBER keeps exactly one match even if versions ever overlap.
--
-- Run:  CALL gf_dw.sp_load_fact_performance_reviews();

USE gf_dw;

DROP PROCEDURE IF EXISTS sp_load_fact_performance_reviews;

DELIMITER $$

CREATE PROCEDURE sp_load_fact_performance_reviews()
BEGIN
    DECLARE v_year      INT;
    DECLARE v_last_year INT;
    DECLARE v_batch_rows INT;
    DECLARE v_batches    INT DEFAULT 0;
    DECLARE v_added      INT DEFAULT 0;
    DECLARE v_pending    INT DEFAULT 0;

    -- one row per batch, returned at the end as a small progress report
    DROP TEMPORARY TABLE IF EXISTS tmp_fact_batches;
    CREATE TEMPORARY TABLE tmp_fact_batches (
        batch_no      INT AUTO_INCREMENT PRIMARY KEY,
        review_year   INT NOT NULL,
        reviews_added INT NOT NULL
    );

    -- reviews not in the fact table yet. LEFT JOIN ... IS NULL is used instead
    -- of NOT EXISTS: MySQL turns NOT EXISTS here into a copy of all fact
    -- review_ids first, which is several times slower.
    DROP TEMPORARY TABLE IF EXISTS tmp_pending_reviews;
    CREATE TEMPORARY TABLE tmp_pending_reviews (
        review_id    INT NOT NULL PRIMARY KEY,
        review_year  INT NOT NULL,
        KEY ix_pending_year (review_year)
    );
    INSERT INTO tmp_pending_reviews (review_id, review_year)
    SELECT r.review_id, YEAR(r.review_date)
    FROM gf_oltp.performance_reviews r
    LEFT JOIN fact_performance_reviews f ON f.review_id = r.review_id
    WHERE f.review_id IS NULL;

    -- which years have something to load? (both NULL if nothing is new)
    SELECT MIN(review_year), MAX(review_year), COUNT(*)
      INTO v_year, v_last_year, v_pending
    FROM tmp_pending_reviews;

    WHILE v_year <= v_last_year DO
        INSERT INTO fact_performance_reviews (
            review_id, employee_key, department_key, project_key, review_date_key, review_cycle,
            performance_rating, review_score, job_satisfaction, environment_satisfaction,
            salary_hike_pct, monthly_income_at_review
        )
        WITH new_reviews AS (
            SELECT r.*
            FROM tmp_pending_reviews p
            JOIN gf_oltp.performance_reviews r ON r.review_id = p.review_id
            WHERE p.review_year = v_year
        ),
        version_at_review AS (
            SELECT n.review_id, n.project_id, n.review_date, n.review_cycle, n.performance_rating,
                   n.review_score, n.job_satisfaction, n.environment_satisfaction, n.salary_hike_pct,
                   e.employee_key, e.department_name, e.monthly_income,
                   ROW_NUMBER() OVER (PARTITION BY n.review_id ORDER BY e.start_date DESC) AS pick
            FROM new_reviews n
            JOIN dim_employee e
              ON e.employee_id = n.employee_id
             AND n.review_date BETWEEN e.start_date AND e.end_date
        )
        SELECT v.review_id,
               v.employee_key,
               dep.department_key,
               COALESCE(p.project_key, 0),        -- 0 = "No Project"
               dt.date_key,
               v.review_cycle,
               v.performance_rating,
               v.review_score,
               v.job_satisfaction,
               v.environment_satisfaction,
               v.salary_hike_pct,
               v.monthly_income
        FROM version_at_review v
        JOIN dim_department dep ON dep.department_name = v.department_name
        JOIN dim_date dt        ON dt.full_date = v.review_date
        LEFT JOIN dim_project p ON p.project_id = v.project_id
        WHERE v.pick = 1;

        SET v_batch_rows = ROW_COUNT();
        INSERT INTO tmp_fact_batches (review_year, reviews_added) VALUES (v_year, v_batch_rows);
        SET v_batches = v_batches + 1;
        SET v_added   = v_added + v_batch_rows;
        SET v_year    = v_year + 1;
    END WHILE;

    SELECT batch_no, review_year, reviews_added FROM tmp_fact_batches ORDER BY batch_no;

    -- anything left over means a missing dimension row (date outside dim_date,
    -- employee not loaded yet, ...) and is worth looking into
    SELECT v_batches           AS batches,
           v_added             AS reviews_added,
           v_pending - v_added AS reviews_not_loaded;

    DROP TEMPORARY TABLE IF EXISTS tmp_fact_batches;
    DROP TEMPORARY TABLE IF EXISTS tmp_pending_reviews;
END$$

DELIMITER ;
