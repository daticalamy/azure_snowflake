# LiquibaseSnowflake

Liquibase-managed schema change pipeline for Snowflake, using Azure DevOps for CI/CD and Azure Blob Storage for environment snapshots.

## Build Workflow

The build workflow (`flowfiles/liquibase-build.flowfile.yaml`) automates the promotion of schema changes from a developer's Snowflake sandbox to the shared Test environment.

![Azure DevOps build pipeline for Liquibase Snowflake workflow](liquibase_azure_devops_pipeline.svg)

### How It Works

Developers make schema changes directly in their Snowflake sandbox (`ASDB_SANDBOX`). When they push to any branch, the Azure DevOps pipeline triggers a build that runs the following steps in sequence:

1. **Generate diff changelog** — Liquibase compares the sandbox against the stored Test environment snapshot and automatically produces a changelog capturing the differences.
2. **Validate** — The generated changelog is validated for correctness before anything is applied.
3. **Check status** — Liquibase reports pending changesets. If there are none, the pipeline exits cleanly with no error.
4. **Run policy checks** — Liquibase Checks evaluates the pending changesets against configured quality and compliance policies.
5. **Tag** — The Test environment is tagged with the build number, establishing a rollback point.
6. **Update** — Pending changesets are applied to the Test environment.
7. **Snapshot** — A fresh snapshot of the updated Test environment is captured and written to Azure Blob Storage, replacing the previous reference.
8. **Refresh database objects** — The `db/` folder is regenerated with current DDL for all tracked schemas using Liquibase generate-changelog.

Generated changelogs are committed back to the repository automatically by the pipeline after each successful build.

### Flow Stages

| Stage | Liquibase Command | Description |
|---|---|---|
| PopulateChanges | `diff-changelog` | Compares `ASDB_SANDBOX` to the TEST offline snapshot; writes changelog to `changelogs/diff-changelogs/<build>/` |
| Validate | `validate` | Validates the generated changelog |
| Status | `status` | Lists pending changesets; exits cleanly if the database is already up to date |
| Checks-Changelog | `checks run` | Runs policy checks scoped to pending changesets |
| Tag | `tag` | Tags the Test environment with the build number |
| Update | `update` | Applies pending changesets to Test |
| _(end — always runs)_ | `snapshot` | Captures a new JSON snapshot of Test and saves it to Azure Blob Storage |
| _(end — always runs)_ | `generate-changelog` | Regenerates the `db/` folder with current object DDL |

### Artifacts

Each build archives a ZIP to Azure Artifacts containing:

| Report | Description |
|---|---|
| `drift-report-TEST.html` | Diff between the sandbox and the Test snapshot |
| `checks-report-build-changelog.html` | Policy check results for the changelog |
| `build-report.html` | Summary of changesets applied during the update |

### Configuration

Secrets are stored in Azure Key Vault and surfaced to the pipeline through the `Liquibase_Secure_Variable_Group` variable group. Static variables are in `variables.yml`.

| Variable | Description |
|---|---|
| `Liquibase-Key` | Liquibase Pro license key |
| `Liquibase-Snowflake-Username` | Snowflake service account username |
| `Snowflake-PrivateKey` | RSA private key for Snowflake PKI authentication |
| `Azure-Tenant-ID` | Azure AD tenant for blob storage access |
| `Azure-Client-ID` | Service principal client ID for blob storage access |
| `Azure-Client-Secret` | Service principal secret for blob storage access |

Snapshots are stored in the `snapshots` Azure Blob Storage container under `snowflake/TEST-snapshot.json`.
