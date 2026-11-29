# Pipeline evidence

## A failed run that was fixed

| | |
|---|---|
| Workflow | CD (`.github/workflows/cd.yml`), first deployment after merging PR #13 |
| Failed run | https://github.com/RdrgBlnc/devops-assignment-2/actions/runs/46253806092 (job "Deploy to Azure", step "Sign in to Azure (OpenID Connect)") |
| Error | `AADSTS700213: No matching federated identity record found for presented assertion subject 'repo:RdrgBlnc@234140453/devops-assignment-2@1459963846:ref:refs/heads/main'` |
| Cause | The managed identity `rblanco-ieu2024-github` trusted the subject `repo:RdrgBlnc/devops-assignment-2:ref:refs/heads/main`. GitHub's OIDC token now names the owner and the repository with their numeric ids, so Azure found no matching federated credential and refused the sign-in. Nothing was deployed. |
| Fix | Updated the federated credential's subject to the exact one in the token (`az identity federated-credential update ... --subject "repo:RdrgBlnc@234140453/devops-assignment-2@1459963846:ref:refs/heads/main"`), still limited to runs on `main` of this repository, and corrected step 3 of the setup guide, now in the README (PR #14). |
| Fixed run | Same run, re-run of the failed jobs: https://github.com/RdrgBlnc/devops-assignment-2/actions/runs/46253806092/attempts/4 |

## Successful deployments on main

| Commit | What it deployed | Run |
|---|---|--|
| PR #13 merge | first deployment: both Container Apps created, migration `001_init.sql`, seed loaded, UI uploaded | https://github.com/RdrgBlnc/devops-assignment-2/actions/runs/46253806092/attempts/4 |
| migration 002 PR merge | migration `002_rentals_daily_rate.sql` on the populated `rentals` table | https://github.com/RdrgBlnc/devops-assignment-2/actions/runs/46259521394 |

## CI on pull requests

Every pull request into `main` runs the CI workflow (lint, tests against a SQL Server
container with the 70% coverage gate per service, UI script checks, image builds) before
it can be merged; CD runs only after CI has passed on the merged commit.
