-- Azure SQL, run once in EACH service database (Azure SQL has no USE, so this file is run
-- twice, connected to each database, with LOGIN set to that service's login).
-- db_owner on this database only: the service creates its own tables (migrations).
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'$(LOGIN)')
    CREATE USER [$(LOGIN)] FOR LOGIN [$(LOGIN)];
GO
ALTER ROLE db_owner ADD MEMBER [$(LOGIN)];
GO
