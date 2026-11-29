# Initial Azure setup (done once, by hand)

Everything the pipeline cannot create for itself: the resource group, the identity it
signs in with, the SQL server, the two databases and their logins, the Container Apps
environment and the UI storage account. After this, every deployment is done by the CD
workflow; nothing is changed in the portal.

The Container Apps themselves are **not** created here: the first CD run creates them.

Commands are for PowerShell with the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli)
and Docker Desktop running. Run them from the repository root.

## 0. Names

Fill in your IE username (the part of your email before `@`, dots replaced by hyphens) and
one of the regions your Azure for Students subscription allows (the Blackboard setup guide
shows how to list them). Everything else follows from these two.

```powershell
$PREFIX   = "<ie-username-with-hyphens>"          # e.g. jsmith-ieu2023
$LOCATION = "<allowed-region>"                     # e.g. swedencentral
$REPO     = "RdrgBlnc/devops-assignment-2"

$RG       = "rg-$PREFIX"
$IDENTITY = "$PREFIX-github"
$ENVNAME  = "$PREFIX-env"
$SQL      = "$PREFIX-sql"
$STORAGE  = ($PREFIX -replace "-", "") + "ui"
```

Passwords are generated, kept only in this PowerShell window, and stored in GitHub as
secrets in step 7. Keep the SQL admin password in a password manager; it is not used by the
system.

```powershell
function New-Password { -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 24 | ForEach-Object { [char]$_ }) + "Aa1" }
$SQL_ADMIN_PASSWORD     = New-Password
$VEHICLES_DB_PASSWORD   = New-Password
$RESERVATIONS_DB_PASSWORD = New-Password
```

## 1. Sign in and register the providers

```powershell
az login
az account show --query "{subscription:name, id:id, tenant:tenantId}" -o table
foreach ($p in "Microsoft.App", "Microsoft.OperationalInsights", "Microsoft.Sql", "Microsoft.Storage", "Microsoft.ManagedIdentity") {
  az provider register --namespace $p --wait
}
```

## 2. Resource group

```powershell
az group create --name $RG --location $LOCATION
```

## 3. Identity for the pipeline (OpenID Connect, no password)

A user-assigned managed identity that GitHub Actions signs in as. It trusts only runs on
`main` of this repository, and is Contributor on this resource group only.

```powershell
az identity create --name $IDENTITY --resource-group $RG --location $LOCATION
$CLIENT_ID = az identity show -n $IDENTITY -g $RG --query clientId -o tsv
$PRINCIPAL = az identity show -n $IDENTITY -g $RG --query principalId -o tsv
$RG_ID     = az group show -n $RG --query id -o tsv

# GitHub now puts the owner's and the repository's numeric ids in the token subject,
# e.g. repo:RdrgBlnc@234140453/devops-assignment-2@1459963846:ref:refs/heads/main.
# Copy the exact subject from the error of the first CD run if it differs.
$SUBJECT = "repo:RdrgBlnc@234140453/devops-assignment-2@1459963846:ref:refs/heads/main"

az identity federated-credential create --name github-main `
  --identity-name $IDENTITY --resource-group $RG `
  --issuer "https://token.actions.githubusercontent.com" `
  --subject $SUBJECT `
  --audiences "api://AzureADTokenExchange"

az role assignment create --assignee-object-id $PRINCIPAL --assignee-principal-type ServicePrincipal `
  --role Contributor --scope $RG_ID
```

## 4. SQL server and the two serverless databases (free offer)

```powershell
az sql server create --name $SQL --resource-group $RG --location $LOCATION `
  --admin-user ruta7admin --admin-password $SQL_ADMIN_PASSWORD

# "Allow Azure services" (the Container Apps reach the server this way)
az sql server firewall-rule create --server $SQL --resource-group $RG `
  --name AllowAzureServices --start-ip-address 0.0.0.0 --end-ip-address 0.0.0.0

foreach ($svc in "vehicles", "reservations") {
  az sql db create --server $SQL --resource-group $RG --name "$PREFIX-$svc-db" `
    --edition GeneralPurpose --family Gen5 --compute-model Serverless `
    --capacity 1 --min-capacity 0.5 --backup-storage-redundancy Local `
    --use-free-limit true --free-limit-exhaustion-behavior AutoPause
}

az sql db list --server $SQL --resource-group $RG `
  --query "[?name!='master'].{name:name, sku:currentSku.name, free:useFreeLimit, pause:autoPauseDelay}" -o table
```

**Expect:** both databases listed with `free` = `True`. If `--use-free-limit` is rejected,
update the CLI (`az upgrade`) and check `az sql db create --help`.

## 5. One contained user per service database

Each service connects as a contained user: it exists only inside its own database, so it
cannot reach the other service's database or the server, and it has only the roles the
service needs (`db_ddladmin` for the migrations, `db_datareader`, `db_datawriter`). The
script is `db/azure/02_database_user.sql`. Your own IP is allowed only for this step.

```powershell
$MY_IP = (Invoke-RestMethod https://api.ipify.org)
az sql server firewall-rule create --server $SQL --resource-group $RG `
  --name setup-temporary --start-ip-address $MY_IP --end-ip-address $MY_IP

# sqlcmd from the SQL Server image, so nothing needs installing
$SQLCMD = @("run", "--rm", "-v", "${PWD}/db/azure:/scripts:ro",
            "mcr.microsoft.com/mssql/server:2022-latest", "/opt/mssql-tools18/bin/sqlcmd",
            "-S", "$SQL.database.windows.net", "-l", "60", "-b")
$ADMIN  = @("-U", "ruta7admin", "-P", $SQL_ADMIN_PASSWORD)

docker @SQLCMD @ADMIN -d "$PREFIX-vehicles-db" -i /scripts/02_database_user.sql `
  -v DB_USER=vehicles_app "DB_PASSWORD=$VEHICLES_DB_PASSWORD"
docker @SQLCMD @ADMIN -d "$PREFIX-reservations-db" -i /scripts/02_database_user.sql `
  -v DB_USER=reservations_app "DB_PASSWORD=$RESERVATIONS_DB_PASSWORD"

# check: each user opens its own database and is refused on the other one
docker @SQLCMD -U vehicles_app -P $VEHICLES_DB_PASSWORD -d "$PREFIX-vehicles-db" -Q "SELECT DB_NAME()"
docker @SQLCMD -U reservations_app -P $RESERVATIONS_DB_PASSWORD -d "$PREFIX-reservations-db" -Q "SELECT DB_NAME()"
docker @SQLCMD -U vehicles_app -P $VEHICLES_DB_PASSWORD -d "$PREFIX-reservations-db" -Q "SELECT DB_NAME()"

az sql server firewall-rule delete --server $SQL --resource-group $RG --name setup-temporary
```

**Expect:** the first two checks print their own database's name; the third fails with
`Login failed for user 'vehicles_app'` (the user does not exist in that database). The
first connection can take up to a minute while the database resumes.

**Changed on 29 Nov 2026.** Until then each service used a server login mapped to a
database user with `db_owner`. The switch to contained users was done by running
`02_database_user.sql` as above (it drops the old login-mapped user first), then
`03_drop_server_logins.sql` against `master`, then updating the two `DATABASE_URL`
secrets (step 7) and redeploying. No table or row was touched.

## 6. Container Apps environment and UI storage

The environment also creates a Log Analytics workspace in the resource group for the
container logs (pay per use, free up to 5 GB a month).

```powershell
az containerapp env create --name $ENVNAME --resource-group $RG --location $LOCATION

az storage account create --name $STORAGE --resource-group $RG --location $LOCATION `
  --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2
az storage blob service-properties update --account-name $STORAGE --auth-mode key `
  --static-website --index-document index.html --404-document index.html
az storage account show --name $STORAGE --resource-group $RG --query primaryEndpoints.web -o tsv
```

**Expect:** the last command prints the public URL of the system,
`https://<storage>.z<N>.web.core.windows.net/`. Write it down: it goes in the README,
`system.yaml` and the report.

## 7. GitHub secrets

The workflow reads these; nobody else can. `gh secret set` asks for nothing and reads the
value from the pipe, so the values do not end up in a file. (Or add them by hand in GitHub:
Settings → Secrets and variables → Actions.)

```powershell
$TENANT_ID = az account show --query tenantId -o tsv
$SUB_ID    = az account show --query id -o tsv
$HOST_NAME = "$SQL.database.windows.net"

$CLIENT_ID | gh secret set AZURE_CLIENT_ID --repo $REPO
$TENANT_ID | gh secret set AZURE_TENANT_ID --repo $REPO
$SUB_ID    | gh secret set AZURE_SUBSCRIPTION_ID --repo $REPO
"mssql+pymssql://vehicles_app:${VEHICLES_DB_PASSWORD}@${HOST_NAME}:1433/$PREFIX-vehicles-db" |
  gh secret set VEHICLES_DATABASE_URL --repo $REPO
"mssql+pymssql://reservations_app:${RESERVATIONS_DB_PASSWORD}@${HOST_NAME}:1433/$PREFIX-reservations-db" |
  gh secret set RESERVATIONS_DATABASE_URL --repo $REPO

gh secret list --repo $REPO
```

**Expect:** five secrets listed. Then close the PowerShell window, so the passwords are
gone from memory.

## 8. First deployment: make the two images public (once)

Merging into `main` runs CI and then CD. If GitHub creates the image packages as private,
Azure cannot pull them (it pulls without signing in), and the CD run stops at "Image can be
pulled without signing in". In that case, once, for each of `ruta7-vehicles` and
`ruta7-reservations`: GitHub → your profile → **Packages** → the package →
**Package settings** → **Change visibility** → **Public**. Then open the failed CD run and
click **Re-run failed jobs**. The images hold no secrets (no `.env`, and `DATABASE_URL` is
only set in Azure). From then on every merge deploys with no manual step.

## What exists after this

| Resource | Name | Cost |
|---|---|---|
| Resource group | `rg-<prefix>` | free |
| Managed identity (pipeline sign-in) | `<prefix>-github` | free |
| SQL logical server | `<prefix>-sql` | free |
| SQL database, serverless, free offer | `<prefix>-vehicles-db`, `<prefix>-reservations-db` | free offer, pauses when idle |
| Container Apps environment | `<prefix>-env` | nothing while no app runs |
| Log Analytics workspace (created with the environment) | `workspace-…` | pay per use, free up to 5 GB/month |
| Storage account, static website | `<prefix without hyphens>ui` | a few cents a month |

The two Container Apps (`<prefix>-vehicles`, `<prefix>-reservations`) are created by the
first CD run.
