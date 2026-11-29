-- reservations service: keep the daily rate each rental was booked at.
--
-- Until now only total_price was stored, and changing a rental's end date worked the
-- rate out again from total_price / days. The rate agreed at booking now has its own
-- column, so a later change of dates uses exactly that rate.
--
-- The table already holds rentals: the column is added as NULL, filled in for every
-- existing row from its own total_price and dates (the same rate the code used to work
-- out), and only then made NOT NULL. No row is dropped or recreated.

ALTER TABLE rentals ADD daily_rate DECIMAL(10,2) NULL;
GO

-- end_date > start_date is guaranteed by ck_rentals_dates, so there is no division by 0
UPDATE rentals
SET daily_rate = ROUND(total_price / DATEDIFF(day, start_date, end_date), 2)
WHERE daily_rate IS NULL;
GO

ALTER TABLE rentals ALTER COLUMN daily_rate DECIMAL(10,2) NOT NULL;
GO

ALTER TABLE rentals ADD CONSTRAINT ck_rentals_daily_rate CHECK (daily_rate > 0);
GO
