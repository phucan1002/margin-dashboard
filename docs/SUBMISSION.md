# Submission – Fulfilment Engineer

Draft. Every number below comes from this repository (README, `docs/DECISIONS.md`,
`docs/reconciliation_issues.md`, `docs/SECURITY.md`, the git log and the GitHub Actions runs).

## 1. Project description (~150 words)

**Purpose.** Margin by fulfilment location after COGS, channel fees and labour, for a
fictional brand (synthetic data), tested against the client's Xero P&L.

**What the AI agent did.** Wrote the models, tests, dashboard, Azure port and CI. I wrote
the `CLAUDE.md` rules, ran a checkpoint after each step and reviewed each model before
committing.

**What I corrected.** I built this while learning, with a second AI assistant reviewing my
work; the checkpoints that caught these errors were mine to run and act on.
1. Date format auto-detected silently → explicit `DD.MM.YYYY` parsing.
2. Money as `DOUBLE` (`81579.77999999827`) → `DECIMAL`.
3. Table clipped at 900px; screenshot check missed it twice → real-viewport check.
4. Pooling would have reused an impersonated session → pooling off.
5. CI dry run skipped dbt's metadata queries; first run failed → grant.

**What I would do differently.** Agree rounding conventions before building, and test as the
real CI identity from day one.

## 2. CV bullet points

- Portfolio project (synthetic data, planted issues): built a dbt margin model over 5 source systems (Shopify, Stripe, Amazon settlement, Deputy,
  payroll) that reconciles all 78 month × location × account P&L lines to Xero (76 matched,
  2 explained) and 130 employee × pay-run lines to payroll, enforced by 156 dbt tests that
  block a release.
- Traced a planted $1,850 Xero difference to a miscoding in the fictional client's books (equal and opposite
  across two accounts, matched to Amazon settlement and Stripe totals) and recorded it as an
  approved exception instead of forcing the model to match.
- Ran the same dbt project on DuckDB and Azure SQL with identical results (156/156 tests on
  both, 18 P&L rows and 11 mart row counts compared), secured with row-level security, data
  masking and 47 automated security checks, rebuilt nightly by GitHub Actions with OIDC and no
  stored secrets.

## 3. Brief requirements → proof

| Brief requirement | Proof in this repo |
|---|---|
| **Must have:** Clear spoken and written English | Written: `README.md`, `docs/DECISIONS.md`, `docs/reconciliation_issues.md`, `docs/SECURITY.md` |
| **Must have:** Hands-on building with Claude Code or a comparable AI coding agent | `CLAUDE.md` (rules given to the agent); `docs/DECISIONS.md` (17 corrections: what the agent did, what was wrong, what I changed); git log, Lesson 1 to Lesson 10 |
| **Must have:** SQL, Git and code review | SQL: `models/` (e.g. `rpt_reconciliation_xero.sql`: full outer join to Xero, left join to approved exceptions); Git: history plus a gitleaks pre-commit hook (`.pre-commit-config.yaml`); review: DECISIONS #3 (found by reading the compiled SQL), #10 (found by reading the `mssql_python` source), #16 (hook tested on a clean commit) |
| **Must have:** Experience checking data | `docs/data_profile.md`; DECISIONS "Lesson 1" findings (97 duplicate order lines, UTC timestamps, Stripe amounts in cents); `docs/reconciliation_issues.md` #1, the $1,850 investigation; 156 dbt tests |
| **Must have:** A careful, serious attitude to sensitive data | `docs/SECURITY.md` (data classification, access matrix, leak response); payroll marts finance-only and employee names masked (`security/azure_security.sql`); `scripts/check_security.py` (47 checks); gitleaks in pre-commit and CI (`.github/workflows/secret-scan.yml`) |
| **Must have:** Attention to detail | `docs/reconciliation_issues.md` #1: the Xero difference was flagged with evidence and left in the books, not forced to match (CLAUDE.md rule); DECISIONS #9 (a check that missed a clipped table twice) and #17 (a dry run that did not test what CI really does); `docs/SECURITY.md` "Known gaps" |
| **Must have:** Eager to learn and grow | Git log: Lesson 1 (data profiling) to Lesson 9 (CI with OIDC) and this submission, Lesson 10 |
| **Must have:** Proactive and communicative | `docs/reconciliation_issues.md`: each difference raised with evidence and a decision asked for (#2 decided 2026-12-01); `docs/SECURITY.md` "Known gaps" and "Changes to make in the Azure portal" |
| **Strong plus:** Experience with dbt, data modelling or cloud data warehouses | `models/` staging → intermediate → star schema → reporting; SCD2 employee dimension (`snapshots/snap_employees.sql`); same project on DuckDB and Azure SQL, 156/156 on both |
| **Strong plus:** Exposure to Microsoft Azure or any cloud platform | Azure SQL target in `profiles.yml`; Entra sign-in, no passwords; `security/azure_security.sql`; managed identity with OIDC in `.github/workflows/nightly.yml` |
| **Strong plus:** Any experience in data engineering or information security | Data engineering: `scripts/load_to_azure.py`, `scripts/compare_targets.py`, nightly run [46456846419](https://github.com/phucan1002/margin-dashboard/actions/runs/46456846419) (load, build, compare, security checks). Security: row-level security, masking, least-privilege CI role, secret scanning (`docs/SECURITY.md`) |

**Gaps:** TypeScript (none in this repo). Working directly with a founder or in a small team
(no evidence in this repo). Spoken English (shown in the video, not in the repo).
