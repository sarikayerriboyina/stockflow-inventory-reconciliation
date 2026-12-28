# StockFlow — Multi-Location Inventory Reconciliation & Exception Management

**Python · Flask · SQLAlchemy · SQLite · PostgreSQL configuration · Role-based access control · Operational analytics · Automated reporting**

## Overview

StockFlow is an independent portfolio implementation inspired by an inventory reconciliation workflow I developed at The Salad Kitchen, London. The original workflow used AppSheet and Google-based storage for manual order entry, physical stock verification, automated variance identification and scheduled kitchen notifications. This enhanced version uses a Python web application, relational database, role-based access and cloud-ready deployment configuration. It contains no original employer source code, database schema or confidential records.

**Business impact of the original project:** approximately five hours per week saved in manual reconciliation and communication (self-reported). This is an outcome from the original workflow, not a measured result of the fictional demo.

## Application screenshots

Actual interface captures from the locally running demonstration with fictional data.

### Admin dashboard — multi-store reconciliation

![Admin overview showing verification metrics, open discrepancies and location performance](screenshots/admin-overview.png)

### Store portal — delivered stock verification

![Store portal with ordered and delivered quantities, variance notes and batch verification](screenshots/store-verification.png)

### Kitchen portal — preparation and dispatch

![Kitchen preparation matrix with store-specific shortages and total quantities to prepare](screenshots/kitchen-preparation.png)

### Historical reporting — administrator access

![Date-filtered historical report showing stock accuracy and discrepancies across five stores](screenshots/historical-admin-report.png)

## Business problem

Stores and a central kitchen need a reliable way to compare ordered stock with physically received stock. Manual follow-up can miss issues, duplicate messages, create excessive noise or delay replacement stock. The key requirement was a shared, fixed one-hour checking window in the morning: **07:00–08:00 Europe/London**, with an automated daily exception digest at 08:00.

## Workflow

```mermaid
flowchart TD
  A[Store submits order] --> B[Ordered stock reference]
  B --> C[Copy to delivered stock, unverified]
  C --> D[07:00–08:00 physical stock check]
  D --> E{Actual equals order?}
  E -->|Yes| F[Confirmed match]
  E -->|No| G[Record variance and note]
  D -->|Not checked| H[Unverified follow-up]
  F --> I[08:00 locked reporting snapshot]
  G --> I
  H --> I
  I --> J[Kitchen email digest / outbox]
  J --> K[Review missing or extra stock]
  K --> L[Record corrective action and resolution]
```

### Business rules
- The demo assumes orders for a business date are entered before 07:00. The original order-entry cutoff was not specified; the exact 07:00–08:00 verification window and 08:00 kitchen report are confirmed.
- The original ordered quantity stays unchanged. A delivered record initially copies the order but is explicitly unverified.
- Physical checks can be submitted and corrected from 07:00 inclusive to 08:00 exclusive, in London local time. Actual quantities must be non-negative and support up to three decimal places.
- Nonzero confirmed variances require a note. Shortage = delivered minus ordered is negative; overdelivery is positive. A zero order is flagged for manual percentage interpretation rather than division by zero.
- The 08:00 report includes verified shortages and excesses plus unverified records, which require contact rather than assumed missing stock.
- The report is an immutable snapshot of the recorded verification state. One report per business date is enforced by a database unique constraint. Kitchen resolution begins after the report and does not rewrite it.
- The optional email dispatcher claims a report before attempting SMTP delivery. Ambiguous delivery outcomes are flagged for manual review, not automatically sent again.

## Run locally (Windows / VS Code)

1. Clone this repository or extract the release ZIP and open its project folder in VS Code.
2. Open a terminal in that folder. Run:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

3. Visit **http://127.0.0.1:5000** in your browser. No cloud account, API key or real email address is required.
4. The app starts in demo mode with 50 fictional stock records across five stores (10 per store) on 28 December 2026. Its demo clock initially shows 07:30 London time.
5. To add 30 previous days of fictional history, stop the server (Ctrl+C), then run:

```powershell
.\.venv\Scripts\python.exe seed_history.py
.\.venv\Scripts\python.exe app.py
```

A fresh database gets 1,500 additional stock lines and 30 historical reports (28 November–27 December 2026). Repeat runs skip dates with existing records or reports. User accounts and the current demo day remain unchanged; no emails are sent.

On macOS/Linux, use `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`, and `.venv/bin/python app.py`.

### Suggested recruiter demonstration

1. Sign in as **kitchen** or **store manager** and open **Ordered stock** to explain the original reference quantities. The delivered quantity is copied automatically but does not count as verified.
2. Sign in as a store manager, open **Delivered stock** and select your assigned store. At 07:30, review all ten quantities, correct any discrepancies, provide a note for each variance, confirm the physical check and submit the whole store once.
3. Sign out and sign in as **kitchen**, then open **Discrepancies** and expand an affected store. Stores with no confirmed variance do not appear. Unchecked lines are in a separate verification follow-up section.
4. Set the demo clock to 08:00. The scheduled report appears in **Kitchen email**. Verification becomes read-only and unverified stock is distinguished from confirmed shortages.
5. Record a kitchen resolution on a verified discrepancy. Sign out and sign in as **admin** to inspect the audit trail and historical business reports; the email snapshot remains unchanged.

For another fresh demo run, stop the server, rename the generated local `stockflow_v4.db` to a backup, and restart the app. Do not delete a database containing real records.

## Store-first workflow and analytics

The expanded fictional dataset has ten ordered products at each of the five locations (Harbour, Market, Riverside, Garden and Station). Two additional products are available for testing new orders. The initial dataset contains 45 physically verified lines (90%), including 30 matches, ten shortages and five excesses; five are unverified.

- Location performance shows verified percentage and stacked status breakdowns, with location drill-down.
- Global reconciliation breakdown charts count stock lines, not incompatible units such as kilograms and bottles.
- One store row in ordered and delivered stock views, with dynamic product columns. Scroll horizontally on smaller screens. Empty cells mean no order; copied delivered quantities are visibly unverified.
- Select a store to submit new ordered items in one form (existing orders are immutable). For delivery, verify every existing product in one form, with per-product variance notes and explicit confirmation. A failed validation rolls back the entire submission.
- The discrepancy view groups confirmed variances into one expandable row per affected store. Missing verification is kept separate and never presented as a shortage.
- Search and filter the order, delivery and discrepancy views by store, product/SKU or status. A selected store form always shows every ordered item, irrespective of filters.
- Detailed discrepancy rows flag shortages of at least 20%. The threshold is illustrative, not a claim about the original employer's rule.
- Download a confirmed-discrepancy-only CSV from the immutable 08:00 report snapshot. The email separately lists unchecked stock as follow-up. Notes are protected against spreadsheet formula injection.

The V4 demo uses a new SQLite database filename (`stockflow_v4.db`), leaving the earlier version's database untouched.

## Kitchen preparation report (report-view update)

The Kitchen email screen now opens the 08:00 snapshot as a preparation matrix with one row per missing product and one column per affected store, plus a total in that product's unit. Store-wise dispatch tables include the positive replacement quantity and original notes. Overdeliveries and unverified stock are separate follow-up sections, never part of replacement totals. A per-browser-tab preparation checklist is a convenience only, not shared state or a change to the frozen report. Print/save PDF and confirmed discrepancy CSV are available.

Use the business-date filter to retrieve a saved report and export its date-specific CSV. Past dates with no saved snapshot display an explicit unavailable message; no historical numbers are inferred. The initial demo has one seeded business day (28 December 2026); the optional history script adds 30 prior days. Historical retrieval and role-based isolation are tested. Daily reports are retained in the same database.

The compact 08:00 email contains product-level preparation totals, store-wise dispatch requests and store notes, with excesses and unchecked stock separated; it uses exact decimal arithmetic and never counts unverified stock as a confirmed shortage. The V4 version keeps the approved stock workflow, report layout and original inventory tables. It adds a new user-account table and role-aware navigation, reports and authorisation.

## V4 role-based access control

Sign in at the login screen using one of seven fictional local demo accounts. Passwords are hashed using Werkzeug scrypt; session cookies carry a signed user ID and account version, not a password or role. Each request retrieves the current account and enforces the permission server-side. Mutations require CSRF protection; logout clears the session. Disabled accounts and password resets invalidate earlier sessions. A store account is restricted to its assigned store both when reading data and when posting row IDs or batch forms.

| Role | Allowed screens | Allowed changes |
| --- | --- | --- |
| Store manager | Own ordered stock, delivered stock, own date-filtered report | Own orders before 07:00; verify own deliveries 07:00–08:00 |
| Kitchen | All-store orders with preparation totals, confirmed discrepancies, dated kitchen report | Resolve confirmed discrepancies after report |
| Admin | All-store read-only operational views, analytics, date-filtered business reports, audit trail, accounts | Create accounts, enable/disable accounts, reset passwords |

The demo clock is local to the browser session and is preserved when signing out and into another account. The report and inventory database are shared; an already generated daily report remains locked for all users even if a demo clock is moved backwards. Live mode uses the actual London clock and has no simulated clock control.

### Local fictional demo accounts

| Username | Password | Workspace |
| --- | --- | --- |
| harbour | HarbourDemo!2026 | Harbour store |
| market | MarketDemo!2026 | Market store |
| riverside | RiversideDemo!2026 | Riverside store |
| garden | GardenDemo!2026 | Garden store |
| station | StationDemo!2026 | Station store |
| kitchen | KitchenDemo!2026 | Central kitchen |
| admin | AdminDemo!2026 | Administration |

Demo credentials are intentionally public for a **fictional local portfolio walkthrough**. They are not seeded in non-demo mode; a non-demo app refuses a database containing seeded demo accounts.

### Non-demo account provisioning

Use an explicit, separate DATABASE_URL with DEMO_MODE=0, a random APP_SECRET of at least 32 characters, and HTTPS (secure session cookies are required in non-demo mode). Provision the first administrator using `python provision_admin.py` with the same database environment variables. The CLI prompts for a password without echoing it. Store/product master data must be provisioned before adding store accounts. The admin portal can manage individual user accounts. Never reuse a demo database or demo passwords.

## Technical architecture

| Component | Responsibility |
| --- | --- |
| `app.py` | Flask routes, user input validation, CSRF tokens, session authentication, role/object authorisation, demo clock, server-rendered views |
| `accounts.py` / `provision_admin.py` | Role policy, password hashing, fictional accounts and initial administrator provisioning |
| `inventory.py` | SQLAlchemy relational schema, fixed cutoff, quantity validation, reconciliation, immutable digest snapshot, audit history |
| `seed_history.py` | Additive, repeatable fictional historical records and frozen daily reports |
| `scheduler.py` | One-shot scheduled job suitable for external cloud cron; checks London time |
| `dispatcher.py` | Optional SMTP adapter, atomic claim, no blind retry on uncertain delivery |
| `templates/` and `static/` | Responsive web interface |
| `tests/` | Offline unit and web integration tests |
| `wsgi.py` / `Dockerfile` | Cloud deployment entry point and container configuration |

### Database model

- Users: hashed password, role, assigned store, active flag, session version.
- Stores: store identifier and fictional store label.
- Products: SKU, product description and unit.
- Stock: store/product/business date unique key, ordered and delivered quantities, review status, notes, resolution.
- Reports: one daily immutable snapshot per business date, email subject/body and delivery state.
- Audit: timestamped order creation, physical verification, report creation and kitchen resolution.

The interface pivots normalized product rows into store-level tables instead of storing ten product columns in the database. This improves screen efficiency while preserving flexible product-level analysis. Quantities are stored as integer thousandths of a unit to avoid floating-point rounding in reconciliation. SQLAlchemy keeps the application independent of its database connection configuration.

## Cloud deployment configuration (not yet deployed)

Local development defaults to SQLite. A cloud host can configure a managed PostgreSQL database using `DATABASE_URL` (e.g. a PostgreSQL connection string using the psycopg driver). The Dockerfile starts Gunicorn on the platform-provided port. Store app secrets and database credentials in the host's environment variables, not in Git or the code.

### External scheduler

Run `python scheduler.py --once` every minute with the same database and timezone-aware rules. It creates the daily digest only at/after 08:00 London time and only if records exist for the current business date. This avoids reliance on the Flask server being continuously open. The scheduler is a cloud-ready job definition, not a provisioned recurring job.

The app's fictional demo clock generates the preview report locally when advanced to 08:00. Real scheduling uses the actual Europe/London clock instead.

### Optional actual email delivery (disabled by default)

The default is a simulated email outbox; it never sends customer or employer emails. If authorised, configure SMTP_HOST, SMTP_PORT, SMTP_FROM, SMTP_TO and optional SMTP_USER/SMTP_PASSWORD as secrets, set ENABLE_SMTP=1, then schedule `python scheduler.py --once --send`. Enable this only with an authorised recipient and server. Credentials must not be committed. SMTP errors are flagged for review to avoid a duplicate email after uncertain acceptance.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**51 tests passed** using a local SQLite configuration and mocked email transport.

Tests cover initial delivery copy, duplicate orders, fixed cutoff boundaries, missing notes, corrected quantities, shortage/excess, unverified items, report idempotency, audit events, resolution, CSRF protection, web routes and optional email claim/retry behavior, five-store dataset, location/status/SKU filters, analytics updates, new orders, store-level atomic batch submissions, required full-store confirmation, matrix layout, exclusion of clean stores and discrepancy-only CSV export, historical dataset creation, idempotence and date-specific access isolation, and negative access-control cases including direct URLs, cross-store row IDs, account management, password reset/session revocation, logout and CSRF.

## Project background & technical scope

I translated a real operational problem into this independent portfolio implementation, defining the business rules, role permissions, reporting requirements and morning verification workflow. AI-assisted development tools supported implementation and refinement, alongside iterative functional testing and workflow validation.

- All sample stores, inventory items and historical data are fictional; no employer source code or confidential records are included.
- All 51 automated tests passed locally with SQLite and mocked email transport. PostgreSQL configuration, an external scheduled job and optional SMTP delivery are provided; managed PostgreSQL, live SMTP, cloud scheduling and production hosting have not been tested or provisioned.
- Non-demo operation requires a separate database, provisioned accounts, a random application secret and HTTPS. Production deployment would also require additional security and scalability validation, including login protection, migrations, monitoring, backups and secrets management.
- The preparation checklist is a browser-local convenience; the 08:00 report is a frozen snapshot of committed data. A production system should additionally validate concurrent cutoff transactions and late commits.
