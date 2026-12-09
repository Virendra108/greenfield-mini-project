-- 08_sp_run_warehouse_etl.sql
--   sp_run_warehouse_etl()   refreshes the whole warehouse from gf_oltp, in the
--                            order the foreign keys need: dimensions first,
--                            then the fact table. Safe to run as often as
--                            needed: every step only adds or updates what
--                            changed since the last run.
--   sp_reset_warehouse()     empties the warehouse (dim_date and the
--                            "No Project" row are kept).
--
-- When to reset: sp_load_oltp_from_staging() rebuilds OLTP from scratch, so
-- the ids start again from 1 and may now belong to other people/reviews.
-- After such a full reload, reset the warehouse and load it again. Nothing is
-- lost: the SCD2 history is rebuilt from gf_oltp.employee_role_history.
-- (scripts/run_etl.py does this automatically.)
--
-- Run:  CALL gf_dw.sp_run_warehouse_etl();
--       CALL gf_dw.sp_reset_warehouse();   -- only right after a full OLTP reload

USE gf_dw;

DROP PROCEDURE IF EXISTS sp_run_warehouse_etl;
DROP PROCEDURE IF EXISTS sp_reset_warehouse;

DELIMITER $$

CREATE PROCEDURE sp_reset_warehouse()
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET FOREIGN_KEY_CHECKS = 1;
        RESIGNAL;
    END;

    SET FOREIGN_KEY_CHECKS = 0;
    TRUNCATE TABLE fact_performance_reviews;
    TRUNCATE TABLE dim_employee;
    TRUNCATE TABLE dim_department;
    DELETE FROM dim_project WHERE project_key <> 0;
    SET FOREIGN_KEY_CHECKS = 1;

    SELECT 'warehouse emptied, run sp_run_warehouse_etl() next' AS status;
END$$


CREATE PROCEDURE sp_run_warehouse_etl()
BEGIN
    CALL sp_load_dim_date('2015-01-01', '2030-12-31');
    CALL sp_load_dim_department();
    CALL sp_load_dim_project();
    CALL sp_load_dim_employee(NULL);
    CALL sp_load_fact_performance_reviews();

    SELECT 'dim_date' AS table_name, COUNT(*) AS row_count FROM dim_date
    UNION ALL SELECT 'dim_department', COUNT(*) FROM dim_department
    UNION ALL SELECT 'dim_project', COUNT(*) FROM dim_project
    UNION ALL SELECT 'dim_employee', COUNT(*) FROM dim_employee
    UNION ALL SELECT 'dim_employee (current rows)', SUM(is_current) FROM dim_employee
    UNION ALL SELECT 'fact_performance_reviews', COUNT(*) FROM fact_performance_reviews;
END$$

DELIMITER ;
