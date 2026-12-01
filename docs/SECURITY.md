# Security

How the Southbank Homewares margin platform protects client data. All data in this repo
is synthetic, but it is handled as if it were the client's real data.

## Data classification

| Class | Data | Where it lives | Rule |
|---|---|---|---|
| **Confidential** | Employee names (`full_name`), pay rates (`hourly_rate`), payroll lines, per-shift wage and super cost, per-employee timesheets | `raw.employees`, `raw.payroll_lines`, `raw.deputy_timesheets`; marts `dim_employee`, `fct_labour_shifts`, `rpt_reconciliation_payroll` | Finance only. Names never leave staging: no mart has `full_name`. Masked in `raw.employees`. |
| **Internal** | Sales, refunds, channel fees, COGS, the client's Xero P&L, margin by location | Other `raw.*` tables; marts `fct_sales`, `fct_channel_fees`, `rpt_pnl_lines`, `rpt_reconciliation_xero` | Visible only for the locations a user is allowed to see. Finance sees all. |
| **Reference** | Calendar, product list, chart of accounts, locations | `dim_date`, `dim_product`, `dim_account`, `dim_location` | Readable by any dashboard user. `dim_location` is still filtered by location. |

Labour cost **by location** (accounts 477/478 in `rpt_pnl_lines`) is Internal: managers see
their own location's total, not individual pay.

**Real client data is never committed.** The CSVs in `data/` are synthetic and are in git
only so the project runs end to end. With a real client, `data/` would be gitignored and
the exports would stay in the client's storage.

## Access matrix

| Who | How they connect | Location marts | Finance-only marts | Reference marts | `raw` / staging | Unmasked names and rates |
|---|---|---|---|---|---|---|
| **Finance** (`founder`) | Dashboard, role `finance` | All locations | Yes | Yes | No | No |
| **Location manager** (`ops.melbourne`, `ops.brisbane`) | Dashboard, role `manager` | Own location only | No | Yes | No | No |
| **Dashboard with no session context** | `dashboard_app` | No rows | No rows | Yes | No | No |
| **dbt build / Entra admin** (`dbo`, db_owner) | Azure CLI login, `ActiveDirectoryDefault` | All (exempt from RLS) | All | All | Yes | Yes (db_owner can always unmask) |
| **CI pipeline** (`id-southbank-ci`, role `southbank_etl`) | GitHub Actions, OIDC federated credential (`.github/workflows/nightly.yml`) | All (exempt from RLS) | All | All | Yes: load and build only, no db_owner | `hourly_rate` only (dbt casts it). Names stay masked. |

"Location marts" are `dim_location`, `fct_sales`, `fct_channel_fees`, `rpt_pnl_lines` and
`rpt_reconciliation_xero`. "Finance-only marts" are `dim_employee`, `fct_labour_shifts` and
`rpt_reconciliation_payroll`.

### How it is enforced (Azure SQL)

Each layer works on its own, so one mistake does not expose data.

1. **Schemas.** Only the 11 marts live in `analytics`. Staging and intermediate views,
   seeds and snapshots are in `analytics_staging`, `analytics_intermediate`,
   `analytics_seeds` and `analytics_snapshots` (`dbt_project.yml`). This matters because a
   view in `analytics` that reads `raw` would expose raw data to anyone allowed to read
   `analytics`: ownership chaining skips the permission check on `raw`, even an explicit
   DENY.
2. **Role `dashboard_reader`.** `SELECT` on schema `analytics` only, with an explicit
   `DENY SELECT` on `raw`. The dashboard runs as `dashboard_app`, a member of this role
   (`security/azure_security.sql`).
3. **Row-level security.** Filter predicates on every mart with a `location` column, and
   finance-only predicates on the three pay-data marts:
   - Rows are filtered by `SESSION_CONTEXT(N'role')` and
     `SESSION_CONTEXT(N'allowed_locations')`, a comma-separated list.
   - If neither key is set, no rows are returned.
   - The dashboard sets both keys with `@read_only = 1` after switching to `dashboard_app`
     with `EXECUTE AS ... WITH NO REVERT` (`dashboard/azure_warehouse.py`). Neither the
     identity nor the context can be changed later in the session.
   - Connection pooling is off, so an impersonated session is never reused by anyone else.
4. **dbt rebuilds every table on every run, and the policy goes with it:**
   - A marts pre-hook drops the table's policy.
   - A post-hook recreates it on the new table (`macros/row_level_security.sql`).
   - Both hooks run in the same transaction as dbt's table swap, so readers never see a
     rebuilt table without its policy.
   - Any new mart with a `location` column gets a policy automatically.
5. **Dynamic data masking** on `raw.employees`: `full_name` shows as `partial(1,"XXXX",0)`,
   e.g. "AXXXX", and `hourly_rate` as `default()`, i.e. `xxxx` (the raw columns are text).
6. **The dashboard filters as well**, as a second line of defence. Every query filters
   `location IN (?, ?, ?)` with parameters, and the page refuses to render if any row is
   outside the user's locations. Its query cache is keyed by role and locations.

**Proof:** `python scripts/check_security.py` checks the following, and exits 1 if
anything fails (47 checks, passing after two consecutive `dbt build --target azure` runs):
- all 8 policies exist;
- Melbourne context sees only Melbourne rows and no pay data;
- no context sees 0 rows;
- finance sees all rows;
- `dashboard_reader` is denied on `raw` and staging;
- the session context cannot be changed;
- masking works, tested as `mask_probe`: a permanent user without login, created by
  `security/azure_security.sql`, with `SELECT` on `raw.employees` and no `UNMASK`.

On DuckDB (local development) there is no database-level security: the warehouse is a
local file, and only the dashboard filter applies.

## Secrets

**There are no secrets in the code, config or git history.**

- **Azure SQL:** Microsoft Entra ID only. dbt (`profiles.yml`, target `azure`) and the scripts
  use `ActiveDirectoryDefault`, which picks up the developer's `az login`. There is no user name,
  password or connection secret anywhere.
- **Azure CLI token cache:** `D:\Tools\azure-config` (`AZURE_CONFIG_DIR`), outside the repo.
- **In production,** the dashboard would sign in as its own managed identity, added to
  `dashboard_reader` (see "Changes to make in the Azure portal").
- **If a secret is ever needed** (an API key, for example): use an environment variable or
  `.env`, which is gitignored, or Azure Key Vault. Never put it in a file in the repo.

### Secret scanning

- **Before every commit:** gitleaks runs on the staged changes, through the pre-commit
  framework, and a finding blocks the commit. To set it up in a new clone:
  `pip install -r requirements-dev.txt`, then `pre-commit install`. You also need the
  gitleaks binary on PATH (version 8.30.1, the same as CI).
- **In CI:** `.github/workflows/secret-scan.yml` scans the full history on every push and
  pull request, with the pinned gitleaks version and archive checksum.
- **Full-history scan, 2026-11-30:** 12 commits, no leaks. The working tree was also clean.
- `core.safecrlf` is set to `false` in this clone's local git config, because git's
  line-ending warnings made gitleaks report `stderr is not empty` and possibly stop scanning
  early.

## Network access to Azure SQL

### Decision: firewall rules for the developer's ISP address ranges (2026-11-30)

The Azure SQL server `sql-southbank-phucan` accepts connections only from these address
ranges (server-level firewall rules):

| Range | Why |
|---|---|
| `115.72.0.0` – `115.79.255.255` | Developer's ISP pool |
| `27.74.0.0` – `27.74.255.255` | Developer's ISP pool |

**Why ranges, not single IPs.** The developer's internet connection leaves through a
rotating pool of public IPs, sometimes changing within a minute. `27.74.246.154`,
`115.79.29.30` and `115.73.173.188` were all seen in one session, and one `dbt build` was
rejected from an IP that had not been used a minute earlier. Rules for single IPs kept
breaking work. The alternative, a VPN with a fixed outbound IP, was not set up for this
project.

**Risk (accepted by the project owner).** Anyone on the same ISP in those ranges (many
thousands of other customers) can reach the server's login endpoint. The firewall no
longer limits who can try to sign in. It only limits which networks they can try from.

**Compensating controls**

- **Microsoft Entra ID sign-in only, with MFA.** No identity can connect without an Entra
  account in the tenant, and the tenant's security defaults require MFA. The security
  defaults were kept on even when they blocked the device-code sign-in flow (see
  `docs/DECISIONS.md`, correction 10).
- **SQL authentication (user name and password) is disabled** on the server
  ("Microsoft Entra-only authentication", turned on 2026-11-30), so there is no password
  to guess or leak.
- **No secrets in the repo** (see above).
- **Least privilege in the database.** Readers get only what they need (see the access
  matrix), so a signed-in reader still cannot see other locations' data or raw personal
  data.

**Review.** Narrow the rules again if the project gets a fixed outbound IP (for example a
VPN), or when development on this machine ends.

## Known gaps

- **dbt's temporary tables:**
  - During a build, dbt-sqlserver creates `<table>__dbt_tmp` in `analytics` for a few
    seconds before swapping it in.
  - That temporary table has no RLS policy, and `dashboard_reader` could read it if it
    queried that exact name during that window.
  - **Fix if needed:** build into a schema the reader cannot read, and publish to
    `analytics` afterwards.
- **The CI identity can manage RLS policies.** dbt has to drop and recreate each table's
  policy when it rebuilds the table, so `southbank_etl` holds `ALTER ANY SECURITY POLICY`
  and can also drop policies. The identity is limited to GitHub Actions runs on `main`
  of this repository (federated credential subject), and the nightly run's
  `check_security.py` fails if any policy is missing.
- **db_owner is exempt from RLS.** The Entra admin and dbt see every row, by design: dbt
  would otherwise build empty tables. Keep db_owner limited to the admin and the build
  identity.
- **The dashboard's user switch is a demo, not authentication.** In production, the
  dashboard's role and locations must come from the signed-in user (Entra ID), not from a
  dropdown.
- **`EXECUTE AS USER = 'dashboard_app'` is for local demos only.** In production the app
  signs in as its own identity, which belongs to `dashboard_reader` and is not db_owner.

## If client data has leaked

Act in this order. Speed matters more than a perfect write-up.

1. **Contain (first hour).**
   - Revoke the exposure: delete the public link, make the repo private, remove the file.
   - Rotate anything the leaked material could unlock. Credentials: none are stored, but
     revoke Entra sessions or app registrations if they were involved. Firewall rules:
     tighten them.
   - If a database account was involved, disable it.
2. **Tell the client the same day.** Say what leaked, when, how many records, which
   classification, and what has been done. The client owns the data, and only the client
   decides on notifying the people affected.
3. **Assess the notification duty with the client.** Under the Australian Privacy Act's
   Notifiable Data Breaches scheme, a breach likely to cause serious harm to individuals
   (for example employee names with pay rates) must be notified to the OAIC and to the
   affected people. The client decides, with their adviser.
4. **Remove leaked data from git history** if it was committed, for example with
   `git filter-repo`, then force-push. Treat that data as permanently public anyway,
   because clones and caches may already hold it.
5. **Write down** the timeline, the cause and the fix, and add a check that would have
   caught it (a gitleaks rule, a test, or a review step).

## Laptop rules

- **Disk encryption on.**
  - This laptop runs Windows 11 Home, which has "Device encryption" (Settings → Privacy &
    security → Device encryption) rather than full BitLocker management.
  - Turn it on, and back up the recovery key to the Microsoft account.
  - If the hardware does not support it, client data does not go on this laptop.
- **Screen lock:** lock automatically after 5 minutes or less, and lock manually
  (Win+L) when stepping away.
- **Sign in with Windows Hello or a strong password.** No shared Windows accounts.
- **Keep Windows and Microsoft Defender up to date.**
- **Client data stays in its approved locations:**
  - the client's systems;
  - the Azure SQL database;
  - the project's `data/` folder while it is being worked on.

  Not in Downloads, email, chat tools or personal cloud drives. Delete local exports when
  the engagement ends.
- **No client data in AI tools or screenshots** beyond what the engagement allows.
  Synthetic data only in this public portfolio.

## Changes to make in the Azure portal

These are server settings, so the project owner makes them. Nothing here was changed by
scripts.

There is nothing still to do for this project. Production-only steps are listed further
down.

### Already done (2026-11-30)

| Where | State | Why |
|---|---|---|
| Settings → Microsoft Entra ID | **Support only Microsoft Entra authentication for this server** is **on** | Disables SQL user name/password logins. This is the main compensating control for the wide firewall ranges. Afterwards, an Entra sign-in still connected (auth scheme `FEDERATED`) and `scripts/check_security.py` passed. |
| Security → Networking → Connectivity | Minimum TLS version is **1.2** | Rejects old, weak TLS versions |
| Database `southbank` → Security → Transparent data encryption | **On** (Encrypted). The database reports `sys.databases.is_encrypted = 1`. | Encrypts the database files at rest |
| Security → Networking → Firewall rules | The single-IP rules for `27.74.246.154` and `115.79.29.30` have been **removed**. Only the two ISP range rules remain (see "Network access to Azure SQL"). | Fewer rules to review. The ranges cover those IPs. |
| Security → Networking → Exceptions | **Allow Azure services and resources to access this server** is **off** | When on, it lets connections in from any Azure customer's resources, not just yours |

### Production steps (not needed for this portfolio project)

| Where | Change | Why |
|---|---|---|
| Security → Auditing | Turn on auditing to a Log Analytics workspace or a storage account | Gives a record of who signed in and what they queried, which a leak investigation needs. Not enabled here because the storage account or Log Analytics workspace it writes to can cost money. |
| Dashboard hosting (e.g. App Service) → Identity | Give the app a managed identity, then in the database run `CREATE USER [<identity name>] FROM EXTERNAL PROVIDER; ALTER ROLE dashboard_reader ADD MEMBER [<identity name>];` | The app signs in as itself, not as the admin, and without impersonation |
