-- Azure SQL, run once in EACH service database during the initial setup
-- (README, "Initial Azure setup"), with DB_USER and DB_PASSWORD set to that service's user.
-- A contained user: it exists only inside this database, so it cannot reach the other
-- service's database or the server. Its roles are only what the service needs: create and
-- change its own tables (migrations), read and write rows. Safe to run again.

-- Until 29 Nov 2026 each service used a user mapped to a server login, with db_owner.
-- That user is replaced by the contained user of the same name.
IF EXISTS (SELECT 1 FROM sys.database_principals
           WHERE name = N'$(DB_USER)' AND authentication_type_desc = 'INSTANCE')
    DROP USER [$(DB_USER)];
GO

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'$(DB_USER)')
    CREATE USER [$(DB_USER)] WITH PASSWORD = N'$(DB_PASSWORD)';
ELSE
    ALTER USER [$(DB_USER)] WITH PASSWORD = N'$(DB_PASSWORD)';
GO

ALTER ROLE db_ddladmin ADD MEMBER [$(DB_USER)];
ALTER ROLE db_datareader ADD MEMBER [$(DB_USER)];
ALTER ROLE db_datawriter ADD MEMBER [$(DB_USER)];
GO
