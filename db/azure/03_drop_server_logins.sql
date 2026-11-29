-- Azure SQL, run once against master AFTER 02_database_user.sql has created the contained
-- users. Removes the server logins the services used until 29 Nov 2026; nothing uses
-- them any more. Not needed for a new setup (they never exist there). Safe to run again.
IF EXISTS (SELECT 1 FROM sys.sql_logins WHERE name = N'vehicles_app')
    DROP LOGIN vehicles_app;
GO
IF EXISTS (SELECT 1 FROM sys.sql_logins WHERE name = N'reservations_app')
    DROP LOGIN reservations_app;
GO
