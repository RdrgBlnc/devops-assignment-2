-- Azure SQL, run once against the master database of <prefix>-sql during the initial setup
-- (docs/azure-setup.md). One login per service; the passwords come in as sqlcmd variables
-- and are never written in a file. Safe to run again: an existing login gets the new password.
IF NOT EXISTS (SELECT 1 FROM sys.sql_logins WHERE name = N'vehicles_app')
    CREATE LOGIN vehicles_app WITH PASSWORD = N'$(VEHICLES_DB_PASSWORD)';
ELSE
    ALTER LOGIN vehicles_app WITH PASSWORD = N'$(VEHICLES_DB_PASSWORD)';
GO
IF NOT EXISTS (SELECT 1 FROM sys.sql_logins WHERE name = N'reservations_app')
    CREATE LOGIN reservations_app WITH PASSWORD = N'$(RESERVATIONS_DB_PASSWORD)';
ELSE
    ALTER LOGIN reservations_app WITH PASSWORD = N'$(RESERVATIONS_DB_PASSWORD)';
GO
