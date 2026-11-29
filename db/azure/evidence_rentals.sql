-- Migration evidence for the report (assignment section 4.6). Read-only: run the same file
-- before and after migration 002 is deployed, against <prefix>-reservations-db.
SET NOCOUNT ON;

PRINT '== applied migrations';
SELECT version, applied_at FROM schema_migrations ORDER BY version;

PRINT '== columns of rentals';
SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'rentals' ORDER BY ORDINAL_POSITION;

PRINT '== rentals: count and total value (must be the same before and after)';
SELECT COUNT(*) AS rentals, SUM(total_price) AS sum_total_price,
       MIN(id) AS first_id, MAX(id) AS last_id
FROM rentals;

PRINT '== first 5 and last 5 rentals';
SELECT * FROM (SELECT TOP 5 * FROM rentals ORDER BY id) AS first_rows
UNION ALL
SELECT * FROM (SELECT TOP 5 * FROM rentals ORDER BY id DESC) AS last_rows
ORDER BY id;
