# Ruta7: car rental in seven Spanish cities

Ruta7 rents cars in Madrid, Barcelona, Valencia, Sevilla, Málaga, Tenerife and Mallorca,
and moves them between cities by truck or ship. Assignment 1 was a single Flask app with
one SQLite file; Assignment 2 splits it into two services, each with its own container and
its own SQL Server database, deployed to Azure by a GitHub Actions pipeline.

**Live:** https://rblancoieu2024ui.z1.web.core.windows.net/

The first request after a quiet period starts the containers and may find the databases
paused, so it can take up to a minute; the pages show "starting up" and continue by
themselves.

## Architecture

```
 browser ── static UI (ui/, Azure Storage static website)
   │  │
   │  └── HTTPS ──► reservations service ──── reservations database
   │                    │                     (customers, rentals)
   │                    │ HTTP: GET /vehicles/{reg_num}, 2 s timeout
   │                    ▼
   └───── HTTPS ──► vehicles service ──────── vehicles database
                                              (vehicles, transport_queue)
```

| | vehicles | reservations |
|---|---|---|
| Owns | vehicles in each city, the truck/ship transport queue | customers, rentals |
| Folder | `services/vehicles` | `services/reservations` |
| API | `services/vehicles/openapi.yaml` | `services/reservations/openapi.yaml` |
| Calls | nothing | `GET /vehicles/{reg_num}` on vehicles, to check and price a booking |
| Local port (compose) | 8001 | 8002 |
| Azure | Container App `rblanco-ieu2024-vehicles`, database `rblanco-ieu2024-vehicles-db` | Container App `rblanco-ieu2024-reservations`, database `rblanco-ieu2024-reservations-db` |

The two databases share nothing: `rentals.car_reg_num` is a plain value, not a foreign
key, and the booking code asks the vehicles service instead (ADR-6, ADR-7).
`system.yaml` describes the whole system in machine-readable form and CI checks it against
the code.

**When vehicles is down**, booking fails at once with 503 `vehicles_unavailable` and
nothing is saved; customers, their rentals, cancelling and changing dates keep working,
and the enterprise dashboard shows the vehicle numbers as "unavailable". The other way
round, vehicles needs nothing from reservations. See `docs/partial_failure.md`.

### Repository layout

```
services/vehicles/        Flask service: app/, migrations/, seed/, tests/, Dockerfile, openapi.yaml
services/reservations/    Flask service, same layout
ui/                       static pages (HTML, CSS, JS) that call both services from the browser
db/init.sql               creates the two local databases and logins (compose)
db/azure/                 SQL for the initial Azure setup and the migration evidence
docker-compose.yml        the whole system on one machine
.github/workflows/        ci.yml (every pull request) and cd.yml (main only)
system.yaml               the system description; system.schema.json is its schema
tools/                    make_env.py, write_ui_config.py, check_system.py, export_seed.py
docs/                     docker run guide, partial-failure test, tests, migration and pipeline evidence
```

## Running locally with Docker Compose

Needs Docker Desktop and [uv](https://docs.astral.sh/uv/). On an Apple Silicon Mac, turn on
"Use Rosetta for x86_64/amd64 emulation" in Docker Desktop (the SQL Server image is Intel
only).

```
uv run tools/make_env.py          # once: writes .env with random local passwords (git-ignored)
docker compose up --build
```

| | |
|---|---|
| UI | http://localhost:8080 |
| vehicles | http://localhost:8001/health |
| reservations | http://localhost:8002/health |

Compose starts SQL Server, runs `db/init.sql` once it is healthy (the two databases and
one login per service), then both services, which apply their migrations and load the
sample data into empty tables on start-up, and nginx for the UI. The data survives
`docker compose down`; `docker compose down -v` deletes it.

## Running a single service

With Docker, a service starts with only what it needs (SQL Server and the database
set-up), not the other service:

```
docker compose up --build vehicles        # or: reservations
```

Reservations alone runs normally except for booking, which answers 503
`vehicles_unavailable`: that is the designed partial failure.

Without Docker for the service itself (PowerShell, from the service folder, with the
compose database running; the password is in `.env`):

```
docker compose up -d sql db-init
cd services/vehicles
uv pip install -r requirements-dev.txt
$env:DATABASE_URL = "mssql+pymssql://vehicles_app:<VEHICLES_DB_PASSWORD>@localhost:1433/vehicles"
$env:PORT = "8001"
uv run python main.py
```

`docs/docker_run.md` shows how to build and run each image with plain `docker run`.

### Configuration

Everything is configured through environment variables (`system.yaml` lists them, and CI
checks that list against `app/config.py`):

| Variable | Default | Service | Purpose |
|---|---|---|---|
| `PORT` | `8000` | both | Port the service listens on |
| `DATABASE_URL` | none (secret) | both | `mssql+pymssql://user:password@host:1433/database`; the service does not start without it |
| `CORS_ORIGIN` | `http://localhost:8080` | both | The UI's address, the only browser origin allowed (`*` is refused) |
| `GIT_SHA` | `dev` | both | Commit of the running image, shown by `/health` |
| `DB_RETRY_TOTAL_S` | `90` | both | How long start-up keeps retrying a database that is resuming |
| `DB_REQUEST_WAIT_S` | `20` | both | How long a request waits for the database before answering 503 |
| `VEHICLES_URL` | `http://vehicles:8000` | reservations | Base URL of the vehicles service |
| `VEHICLES_TIMEOUT_S` | `2` | reservations | Timeout for calls to vehicles |

The UI reads the two service addresses from `ui/js/config.js` (localhost in the
repository; the deployment writes the Azure addresses with `tools/write_ui_config.py`).

## Tests and coverage

Install the test tools once (repo root), then run each service's suite from its folder:

```
uv pip install -r services/vehicles/requirements-dev.txt -r services/reservations/requirements-dev.txt
cd services/vehicles          # or services/reservations
uv run pytest --cov --cov-report=term-missing
```

The run fails below **70%** coverage of the service's `app/` (`.coveragerc`). The
database tests (`test_repository.py`) run against a real SQL Server and are skipped unless
`TEST_SQLSERVER_URL` is set; with the compose database running (PowerShell, password from
`.env`):

```
docker compose up -d sql
$env:TEST_SQLSERVER_URL = "mssql+pymssql://sa:<SA_PASSWORD>@localhost:1433/master"
uv run pytest --cov --cov-report=term-missing
```

The cross-service test (`services/reservations/tests/test_vehicles_integration.py`) books
through the real HTTP client against a stand-in vehicles service started by the test,
including a timeout, a 500, a broken answer and vehicles not running.
`docs/testing.md` lists what every test file covers and the measured coverage
(about 98% per service with the database tests).

## Migrations

Each service has numbered, forward-only migrations in `migrations/NNN_name.sql`. On start-up
the service applies the ones not yet recorded in its `schema_migrations` table, each in one
transaction, under a lock so two starts can never run them together. An applied migration
that was edited afterwards stops the start-up (its checksum no longer matches). Then the
sample data in `seed/` is loaded, only into empty tables.

| Service | Migration | What it does |
|---|---|---|
| vehicles | `001_init.sql` | `vehicles`, `transport_queue`, `service_health` |
| reservations | `001_init.sql` | `customers`, `rentals`, `service_health` |
| reservations | `002_rentals_daily_rate.sql` | adds `rentals.daily_rate` to the populated table, fills it for every existing row, then makes it `NOT NULL` |

Evidence of 002 on Azure (data before and after, the deployment run): `docs/evidence/`.

## Deployment

Changes reach `main` only through pull requests.

- **CI** (`.github/workflows/ci.yml`, every pull request and every push to `main`): for
  each service, flake8, then all tests against a SQL Server container with the 70% coverage
  gate (the suites also validate the OpenAPI documents); `system.yaml` against its schema
  and the code; the UI scripts; and both Docker images are built. CI never touches Azure.
- **CD** (`.github/workflows/cd.yml`) runs only when CI has passed for a push to `main`,
  and deploys exactly that commit:
  1. builds both images and pushes them to `ghcr.io/rdrgblnc/ruta7-<service>`, tagged with
     the commit SHA;
  2. signs in to Azure as the managed identity `rblanco-ieu2024-github` through OpenID
     Connect (no Azure password is stored);
  3. creates or updates the two Container Apps: that image, 0 to 1 replica, `DATABASE_URL`
     as a Container Apps secret read through `secretref`, the UI's address as
     `CORS_ORIGIN`, and the vehicles address as `VEHICLES_URL` for reservations;
  4. writes `ui/js/config.js` with the two addresses and uploads `ui/` to the storage
     account's `$web` container;
  5. calls `/health` on both services until each answers 200 with the new commit (up to
     5 minutes each, enough for a cold start and a database resuming) and fails the run
     otherwise; then prints the start-up logs with the migrations applied.

GitHub Actions secrets: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`,
`VEHICLES_DATABASE_URL`, `RESERVATIONS_DATABASE_URL`. No password is in the repository.

## Initial Azure setup (done once, by hand)

Everything the pipeline cannot create for itself: the resource group, the identity it
signs in with, the SQL server, the two databases and their users, the Container Apps
environment and the UI storage account. The two Container Apps are created by the first
CD run. After this setup, nothing is changed by hand: only the pipeline deploys.

Commands are for PowerShell with the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli),
the [GitHub CLI](https://cli.github.com/) and Docker Desktop running, from the repository
root. No password is written anywhere: they are generated in the PowerShell window and
stored only as GitHub secrets.

### 0. Names

The IE username (the part of the email before `@`, dots replaced by hyphens) and one of the
regions the Azure for Students subscription allows (`az policy assignment list`, policy
"Allowed resource deployment regions"). Everything else follows from these two.

```powershell
$PREFIX   = "<IEusername>"                     # IE username, dots as hyphens
$LOCATION = "swedencentral"                       # one of the subscription's allowed regions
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

### 1. Sign in and register the providers

```powershell
az login
az account show --query "{subscription:name, id:id, tenant:tenantId}" -o table
foreach ($p in "Microsoft.App", "Microsoft.OperationalInsights", "Microsoft.Sql", "Microsoft.Storage", "Microsoft.ManagedIdentity") {
  az provider register --namespace $p --wait
}
```

### 2. Resource group

```powershell
az group create --name $RG --location $LOCATION
```

### 3. Identity for the pipeline (OpenID Connect, no password)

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

### 4. SQL server and the two serverless databases (free offer)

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

### 5. One contained user per service database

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

### 6. Container Apps environment and UI storage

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
`https://<storage>.z<N>.web.core.windows.net/`. It is the live URL below and
in `system.yaml`.

### 7. GitHub secrets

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

### 8. First deployment: make the two images public (once)

Merging into `main` runs CI and then CD. If GitHub creates the image packages as private,
Azure cannot pull them (it pulls without signing in), and the CD run stops at "Image can be
pulled without signing in". In that case, once, for each of `ruta7-vehicles` and
`ruta7-reservations`: GitHub → your profile → **Packages** → the package →
**Package settings** → **Change visibility** → **Public**. Then open the failed CD run and
click **Re-run failed jobs**. The images hold no secrets (no `.env`, and `DATABASE_URL` is
only set in Azure). From then on every merge deploys with no manual step.

### What exists after this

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

## Security incident record

**25 Nov 2026:** an early version of `docs/docker_run.md` contained a local placeholder
SQL Server password (for the `sa` login of a throwaway local test container). It was never
used for any Azure or shared resource; the container was deleted, and the next change made
the guide read the password from a shell variable. Nothing needed rotating. The passwords
of the deployed system were generated later and exist only as GitHub secrets.

## Changes since Assignment 1

Fixes for the Assignment 1 feedback, besides the split itself:

- Every input is validated in the services (`build_vehicle`, `build_rental`, the routes),
  so the UI can no longer send values the domain rules reject; errors answer 400 with a
  message that the UI shows (the old flashed messages were never displayed).
- Saving a rental goes through `ReservationRepository.insert_rental`; the old
  `Rental.save` called a vehicle method. `Transport.depart` reports each move through a
  callback instead of calling a `Vehicle.update` that did not exist.
- The database schema is created by versioned migrations at start-up instead of relying
  on a committed database file.
- The tests were rewritten: the database tests run against SQL Server, the rental tests
  need no patching, and the transport tests use the real `Vehicle` class.
- This README, `ADR.md` and the diagrams were brought in line with the code.

## More detail

- `ADR.md`: the architecture decisions (entries 6-10 cover this assignment).
- `AI_USAGE.md`: what AI assistance was used for, file by file.
- `docs/`: running each image with `docker run`, the partial-failure test, tests and
  coverage, and the evidence for the report.
