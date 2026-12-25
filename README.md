# PortfolioPilot

**A household finance assistant for an Israeli family, built on FastAPI, LangGraph and Next.js.**

PortfolioPilot keeps one picture of a household's money: the investment portfolio, pension funds, keren hishtalmut, kupot gemel, insurance policies and the yearly tax chores. It sends a short daily pulse, a weekly brief and a monthly summary to Telegram and email, flags things worth checking (high fees, a fund becoming liquid, a policy ending, a tax refund to claim) and tracks savings goals. Every number is computed in Python; an LLM only writes the words around them.

It started as the CyberPro AI Developer Bootcamp capstone (a multi-agent stock-analysis graph), and that AI report is still in the app.

> **Disclaimer.** An educational, personal project. It is not licensed financial, tax or insurance advice, it is not connected to any bank or broker and it never executes trades. Holdings and savings come in only by hand or from the official export files.

---

## What it does

| Area | Where | What |
|---|---|---|
| Household money | `/` → `/finance` (home) | Pensions, hishtalmut, gemel, managers' insurance and insurance policies imported from the pension clearing house and Har HaBituach files; one total for the household (available today vs locked); fee and coverage flags; tax reminders; savings goals |
| Portfolio | `/portfolio`, `/portfolio/import` | Holdings in USD, TASE (₪) and crypto, buy price and date, CSV / free-text import, "tax if you sold today" estimate, watchlist |
| Digests | Settings → What to send | Daily pulse (Tue–Sat), weekly brief, monthly summary on the 1st; Hebrew or English; Telegram and/or email |
| AI report | `/invest`, `/history`, `/memory` | The original LangGraph report: parallel news/risk/concentration agents, guardrail loop, human-approved long-term memory, report chat, shareable `/r/{id}` link |

## Architecture

Two LangGraph graphs share one FastAPI backend and one Postgres database:

- **`digest_graph`** (`backend/app/graph/digest/`): builds the pulse, brief and monthly summary. It fetches prices, the USD/ILS rate, snapshots and household totals, computes every figure in Python, then makes one small LLM call for the headline and the one-line "why" per mover. A number the model invents gets one retry, then the sentence is dropped.
- **Report graph** (`backend/app/graph/builder.py`): the original multi-agent analysis.

```mermaid
flowchart TD
    START([START]) --> ML["memory_loader<br/><i>semantic recall</i>"]
    ML --> DI["data_ingestion<br/><i>prices + 24h change</i>"]
    DI -->|Send fan-out| SA["sentiment_agent<br/><i>one per holding · Tavily + LLM</i>"]
    DI -->|Send fan-out| RA["risk_agent<br/><i>deterministic composition</i>"]
    DI -->|Send fan-out| MA["macro_context_agent<br/><i>sector concentration</i>"]
    SA --> SY["synthesizer<br/><i>FinalReport</i>"]
    RA --> SY
    MA --> SY
    SY --> GR{"guardrail<br/><i>rules + LLM judge</i>"}
    GR -->|fail · retry &lt; 3| SY
    GR -->|pass| ME["memory_extractor<br/><i>propose insights</i>"]
    ME --> HR["human_review<br/><i>interrupt → approve</i>"]
    HR --> MS["memory_saver<br/><i>persist approved</i>"]
    MS --> END([END])
```

Persistence: SQLAlchemy models (users, portfolios, reports, snapshots, delivery preferences, household finance tables), a LangGraph `PostgresStore` with pgvector for long-term memory, and a `PostgresSaver` checkpointer for the human-review pause. Tables are created with `create_all` plus additive `ADD COLUMN IF NOT EXISTS` statements in `app/db/light_migrations.py` (no Alembic yet).

Scheduling runs inside the backend process (APScheduler, started in `main.py`'s lifespan): deliveries, threshold alerts, finance reminders and fund returns. Run **one** backend process, or messages go out twice.

## Tech stack

| Layer | Choice |
|---|---|
| Backend | FastAPI, SQLAlchemy, APScheduler |
| AI | LangGraph, LangChain, OpenAI (`gpt-4o-mini` by default), Tavily for news |
| Data | PostgreSQL 16 + pgvector, yfinance, data.gov.il (fund returns) |
| Frontend | Next.js (App Router) + TypeScript + Tailwind, Auth.js v5, Recharts |
| Delivery | Telegram Bot API, Resend (email) |
| Tracing | Langfuse (optional), per-run token and cost log |

## Getting started

### Prerequisites

Docker, plus an OpenAI API key and a Tavily API key. Telegram and Resend keys only if you want messages delivered.

### 1. Env files

```bash
cp backend/.env.example backend/.env       # fill in the keys
```

`frontend/.env.local`:

```dotenv
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
AUTH_SECRET=<openssl rand -base64 32>
```

The backend reads the same `AUTH_SECRET` (compose passes `frontend/.env.local` to it) to verify the API token the frontend mints.

### 2. Run the stack

```bash
docker compose up            # Postgres + backend + frontend, with hot reload
```

Frontend → http://localhost:3000 · Backend → http://localhost:8000 · Postgres → `:5432`. After changing `requirements.txt` or `package.json`, rebuild with `docker compose up --build`. The `portfoliopilot_pg` volume keeps your data across restarts.

### 3. Create a login

There is no sign-up page yet. Create a login from the command line (it asks for the password twice):

```bash
docker compose exec backend python -m app.tools.create_user --id idan --name "Idan" --email you@example.com
```

`--reset-password` sets a new password for an existing login. Emails are stored in lower case.

Then sign in at http://localhost:3000/login, add holdings on `/portfolio` and household files on `/finance`.

### Run without Docker (optional)

`docker compose up -d postgres`, then `uvicorn app.main:app --reload` in `backend/` (Python 3.12, `pip install -r requirements.txt`) and `npm install && npm run dev` in `frontend/`.

### Tests

```bash
cd backend && python -m pytest      # no database or API keys needed beyond placeholder env vars
cd frontend && npx tsc --noEmit && npm run lint && npm run build
```

GitHub Actions (`.github/workflows/ci.yml`) runs both on every pull request and on pushes to `main`.

## Production images

Both Dockerfiles have a `dev` target (used by `docker compose`) and a default `prod` target. On every push to `main`, `.github/workflows/images.yml` builds both and pushes them to GHCR as `ghcr.io/<owner>/portfoliopilot-{backend,frontend}`, tagged with the commit SHA and `latest`. The frontend is built with `NEXT_PUBLIC_API_BASE_URL=/backend`: the browser calls the API on the same origin and the proxy strips `/backend`.

- Backend: uvicorn without reload, non-root, one process (the scheduler and the failed-login limiter live in it), `--proxy-headers` for a proxy in front. With `APP_ENV=production` it hides `/docs` and refuses to start with unsafe settings (short `AUTH_SECRET`, the dev database password, `CORS_ORIGINS=*`, an `http://` app address).
- Frontend: `next build` with `output: "standalone"`, served by `node server.js` as a non-root user. Pass `AUTH_SECRET`, `INTERNAL_API_BASE_URL` and `AUTH_TRUST_HOST=true` at runtime.
- Probes: backend `/api/health` (process up) and `/api/ready` (database answers), frontend `/healthz`.
- Jobs: `python -m app.jobs migrate` sets up the database; `python -m app.jobs list` shows the scheduled jobs, each runnable once (for a Kubernetes CronJob). `SCHEDULER_ENABLED=false` and `MIGRATE_ON_STARTUP=false` turn the in-process versions off.

Deploying to Kubernetes (k3s): see [docs/DEPLOY-K8S.md](docs/DEPLOY-K8S.md) (Hebrew). The secrets to fill in are listed in `deploy/k8s/*.env.example`.

## Tracing (optional)

Every report and digest run logs its token use and estimated cost. With Langfuse keys in `backend/.env` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`), each run is one trace with a span per node and per LLM call, tagged `manual`, `scheduled`, `resume`, `digest_pulse` or `digest_brief`. LangSmith needs only `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`.

## Digests: pulse, brief and monthly summary

A lighter schedule than a full report every day: a short **pulse** after each US trading day and a fuller **brief** once a week. Both run `digest_graph` (`backend/app/graph/digest/`), which computes every number in Python and uses one small LLM call only for the headline and the one-line "why" per mover. On a quiet day (the portfolio moved under 0.5%, no holding moved 2% and no earnings or dividend date is close) the scheduled pulse sends nothing and makes no LLM call.

| | Pulse | Weekly brief |
|---|---|---|
| When | Tue–Sat at your send time (Monday is skipped: nothing traded Sunday) | On the weekday you pick (Sunday by default), instead of that day's pulse |
| Change | Since the last snapshot, split into market move vs money you added or removed | The week, vs the snapshot from about 7 days ago (estimated from prices if there is none) |
| Content | Value in $ and ₪, S&P 500 / TA-125, up to 3 movers (±2%) with a "why" from the news, earnings or ex-dividend dates in the next 2 days | Best and worst holding, up to 3 explained moves, sectors, concentration over your limit, watchlist moves, next week's events, a short summary |
| Language | Your report language (`he` by default) | Same |

**Layout (V35).** Both channels show the value, the change, a few context lines and then named sections (what moved, mix, household money, coming up). In Hebrew the shekel figure leads and the message says how much of the move was the dollar: the shekel change is `(1 + usd%) * (1 + usd/ils%) - 1`, using the USD/ILS move over the same window (`ILS=X`). ETFs and mutual funds (yfinance `quoteType`, or an Israeli fund number such as `5124573.TA`) are treated as baskets: no sector line, no concentration warning, and no best/worst line for a one-fund portfolio. The email subject carries the move and the value.

**All of the household's money (V36).** `/finance` opens with one total: each linked login's portfolio (latest snapshot, converted at the live USD/ILS rate) plus every savings account (the V34 estimate when there is one). It is split into *available today* (the portfolio, study funds past six years, investment provident funds) and *locked* (pension, provident, managers' insurance, younger study funds). A joint portfolio entered by both partners counts once. One point per household per day is kept in `networth_points`, so the page and the Sunday brief show the change over about a month (`GET /api/finance/networth`). No point is stored on a day without a live dollar rate.

**Monthly summary (V37).** On the 1st of each month the pulse/brief schedule sends a monthly summary instead of that day's message: the same layout as the weekly brief over 30 days (portfolio move in shekels and dollars, the dollar's share, best and worst holding, the market), then the household's total money and its change over the month, and the month ahead. `digest_mode = "monthly"` sends only this message. Preview it from Settings, or `python -m app.delivery.digest_cli --kind monthly`.

**Tax if you sold today (V38).** `/portfolio` takes an optional buy date per holding and has an "Estimate the tax" card (`GET /api/portfolio/{user_id}/tax-estimate`); the monthly summary carries the same line. It is a planning estimate under simplified Israeli rules (`app/finance/gains_tax.py`): 25% on the net gain, losses offsetting gains; dollar assets use the dollar gain at today's rate, capped at the shekel gain when the buy date (and so the buy-day rate) is known; shekel assets use the nominal gain, an upper bound because the inflation deduction isn't applied. Surtax is not included.

**Savings goals (V39).** `/finance` has a goals section (`/api/finance/goals`, CRUD). A goal has a target in shekels, an optional date, and the parts of the household's money that count toward it (portfolio, liquid hishtalmut and investment gemel by default). The page and the monthly summary show progress, the monthly deposit needed to reach the target on time at the expected yearly return (4% by default), or the estimated month it will be reached. With a planned monthly deposit and a deposit day, the daily reminder job sends one nudge per month when, a few days after that day, snapshots show less than 90% of the plan went into the portfolio (`app/finance/goals.py`, `goals_store.py`). Deposits are read from portfolio snapshots, so a buy shows only after the next report or digest.

Turn it on in **Settings → What to send → Daily pulse + weekly brief** (the in-process scheduler picks it up; the frequency setting is ignored in this mode). The same panel has preview buttons.

To build one right now from the backend container:

```bash
# print it, send nothing
docker compose exec backend python -m app.delivery.digest_cli --user-id <your-user-id> --kind pulse
docker compose exec backend python -m app.delivery.digest_cli --user-id <your-user-id> --kind brief --facts   # also print the computed numbers
# send it to your Telegram / email (and record a snapshot)
docker compose exec backend python -m app.delivery.digest_cli --user-id <your-user-id> --kind pulse --send
```

Or over HTTP (owner only): `GET /api/digests/{pulse|brief}/preview/{user_id}` and `POST /api/digests/{pulse|brief}/send/{user_id}`.

The writer model defaults to `gpt-4o-mini`; override it with `OPENAI_MODEL_DIGEST` in `backend/.env`. Each run is traced like a report (`digest_pulse` / `digest_brief`) when Langfuse keys are set. If the model mentions a number that isn't in the computed facts, it gets one retry; after that the sentence is dropped and the message goes out with the numbers alone.


## Household finance

`/finance` turns PortfolioPilot into a wrapper for a household's long-term money:
pension funds, keren hishtalmut, kupot gemel, managers' insurance, insurance
policies, and the yearly Israeli tax chores (Form 106, tax refund, tax
coordination, Form 101). One household holds up to 6 members; every row belongs
to one member, so each person's data stays separate, and the dashboard can show
one member or the whole house.

**Privacy.** No bank or provider passwords and no scraping: data comes in only by
uploading the official export files (or our CSV template, or by hand). Files are
parsed in memory and never written to disk; national ID (ת"ז) columns and XML tags
are never read, and account / policy numbers are stored masked (last 4 only).
All numbers (totals, fees, flags, credit points) are computed in plain Python.

### Getting your files

**Pension clearing house (savings):** [swiftness.co.il](https://www.swiftness.co.il)
→ "המסלקה הפנסיונית" → register (desktop computer only; identity is checked with a
credit card that isn't charged, or a temporary password from Israel Post) → request
"all companies" (a one-time request costs ₪14) → the answer arrives within hours
and stays available for 7 business days. Download the Excel file, or the ZIP and
extract the XML from it (the ZIP is password-protected; upload the XML, not the
ZIP). Each person requests their own.

**Har HaBituach (insurance):** [harb.cma.gov.il](https://harb.cma.gov.il) → sign in
with the national identification service (ID, password, SMS) → "ייצוא לאקסל".
Health, life, car, home and travel policies all come in one file.

Then: `/finance` → "ייבוא קובץ" → pick the member → choose the file → check the
preview (untick rows you don't want) → save. Re-importing a newer file updates
the same accounts and keeps the previous balance, so the dashboard shows the
change since the last import.

### What it flags (dashboard)

High management fees (by product type), an account with no deposit for 6 months,
a keren hishtalmut that becomes liquid (6 years), more than one active pension
fund, a policy that ends within 45 days, possible double cover (same branch at two
companies), and data older than 4 months.

### Reminders (Telegram / email, 09:00–21:00 Israel time)

Sent through the channels already set in Settings, once per reminder key:

| When | Reminder |
|---|---|
| Jan–Feb | Fill Form 101 at each employer; includes reservist credit points when combat days were entered for the previous year |
| Apr–Jun | Collect last year's Form 106 from every employer (until marked received) |
| From May | Check a tax refund for last year: generic if nothing was entered, specific when the year shows two employers without coordination, a job change, months without work or reservist days |
| Nov–Dec | Last call for the year that drops out of the 6-year refund window |
| Monthly | Two employers this year and no tax coordination yet |
| 30 days before | A keren hishtalmut becoming liquid; a policy ending |
| Quarterly | Data is older than 4 months: request a fresh clearing-house file |

"לשלוח עכשיו" on the home screen (under "הודעות") sends the open reminders
immediately.

**Nudge engine and money calendar (V42).** Every reminder source (the table
above, the December tax checklist, reserve-duty forms, savings goals, child
savings, forgotten money) goes through one engine (`app/finance/nudges.py`):

- the finance page lists them nearest deadline first; each can be put off for a
  week or a month (then it is sent again) or closed for good, and brought back;
- at most 5 reminders by message in any 7 days (changeable on the page), but a
  deadline within 7 days always goes out, and gets one last call 3 days before;
- the daily pulse names deadlines in the next 3 days, the weekly brief the next
  30 days and the monthly summary the next 45;
- a money calendar (`app/finance/money_calendar.py`) adds the fixed dates of the
  year that apply to the household, each with its official source: what closes on
  Dec 31 (the 6-year tax refund window, the 7-year Bituach Leumi refund window,
  amending the return from 5 years ago, deposits and donations), the bank's yearly
  statement (Feb 28), the child savings yearly report (Mar 1), the pension annual
  report (Mar 31) and quarterly reports, and the reservist household grant
  (by the end of September and of December). Dates were checked on 12/12/2026.

Routes: `GET /api/finance/nudges`, `POST /api/finance/nudges/{snooze,dismiss,restore}`,
`PUT /api/finance/nudges/settings`.

**Missing pension deposits (V43).** The clearing-house XML lists every deposit
since the start of the year (salary month, value date, who paid, amount,
salary). The import keeps those rows per account (`pension_deposits`), and the
finance page's "הפקדות לפנסיה" card and the reminders flag what's worth
checking: a salary month with no deposit between months that had one, a month
with only the employee's part, a month under 70% of usual when the salary
didn't drop with it, deposits that stopped, and an employee share under 7%
that leaves part of the 35% tax credit unused (2026 cap 8,148 ₪ a year). A
salary month is checked only two months later, since the employer has until
the 15th of the next month and the fund needs time to record it. The Excel
export has no per-month rows, so this needs the XML. Route: `GET /api/finance/deposits`.

**Fees beside returns (V44).** For every account with a fund number, the app
reads the fund's newest month from Gemel-Net / Pension-Net / Bituach-Net
(data.gov.il) and every fund in the same group that month
(`FUND_CLASSIFICATION`, `SPECIALIZATION`, `SUB_SPECIALIZATION`): average fees
(`AVG_ANNUAL_MANAGEMENT_FEE`, `AVG_DEPOSIT_FEE`) and trailing yearly returns
(`AVG_ANNUAL_YIELD_TRAILING_3YRS` / `_5YRS`). The "דמי ניהול ותשואה מול קופות
דומות" card sets the account's own fees (the fund's average when the file has
none) beside the group's median, and the 5-year return after fees beside the
median and the rank. It flags fees clearly above the median (with the yearly
₪ cost of the gap) and a return after fees a point a year under the median in
the bottom third. It never names another fund. Refetched about monthly
(`fund_fees` job) or with "רענון נתונים". Check the source from your machine:
`docker compose exec backend python -m app.finance.fund_fees check gemel <fund number>`.
Routes: `GET /api/finance/fees`, `POST /api/finance/fees/refresh`.

**Refunds after a job change or with two employers (V45).** The "החזרים אחרי
החלפת עבודה או שני מעסיקים" card lists, per member, the past years worth
checking. Income tax: the reasons from the tax-year facts (two employers
without coordination, a job change, months without work, reserve credit
points), when the year's 6-year window closes, and a form 135 document list to
tick off. National Insurance, separate and not automatic: any year with two
employers or more, 7 years back. Fill in the monthly salary at the main
employer and from all employers; for 2026 a main salary under 7,703 ₪ or a
total over 51,910 ₪ a month points to over-deduction (Kol Zchut, checked
12/12/2026; other years' lines aren't stored). Reminders: one National
Insurance refund note per year, the last call for the year closing this
December, and this year's National Insurance coordination (tax coordination
doesn't replace it). Information only. Routes: `GET /api/finance/job-refunds`,
`PUT /api/finance/job-refunds/{member_id}/{year}`.

**Money sitting in the current account (V46).** The "כסף שיושב בעו״ש" card
takes the current account balance, rough monthly outgoings, how many months to
keep at hand (3 by default) and the account's own interest, and shows the money
above that buffer with a rough yearly figure in a money-market fund after tax
(Bank of Israel rate minus a 0.16% median fee, taxed at 25% on the whole gain,
the most it can be) beside what the account pays (15% tax on deposit
interest). It never names a fund. A half-yearly reminder goes out when at
least 10,000 ₪ sits idle and the gap is 200 ₪ a year or more, and a quarterly
one when the balance is older than 45 days. After a rate decision set
`BOI_RATE_PCT` (default 3.25, November 2026). Routes: `GET`/`PUT
/api/finance/cash`.

**Reserve-duty benefits outside the IDF grants (V47).** Under the reserve
centre, "מילואים: ארנונה, משכנתא ודירה בהנחה" uses the reserve days already
entered plus two facts (owns a home, registered for arnona) to show: up to 5%
off arnona with an active reservist certificate, up to 25% on 100 m² for
commanders (discretionary, apply to the municipality); the eligibility-loan
top-up of up to 10% (80 days in six years, 60 for fighters; banks may differ);
priority in the discounted-housing lotteries for 60+ order-8 days between
7/10/2023 and 30/4/2026; and, with a child under 14, a spouse-days line to
check with HR (confirmed for 2025 service only). One yearly arnona reminder
until the request is marked. Sources: Kol Zchut, Bizportal (26/11/2026), Makor
Rishon, checked 12/12/2026. Routes: `GET /api/finance/reserve-benefits`,
`PUT /api/finance/reserve-benefits/{member_id}`.

**Bank fee reform (V48).** The "עמלות בנק" card takes the monthly account fee,
the debit card fee and rough actions a month (from the statement) and holds
them against the Bank of Israel reform (circular ח-06-2851): a debit card at
most 7 ₪ a month from 1/10/2026, and from 1/7/2027 one account fee of at most
10 ₪ for up to 100 actions (5 ₪ for 0-2, plus up to 1 ₪ per action above 100).
Before July 2027 it says how much the fee should drop and suggests asking the
bank about a cheaper track; after, it flags a fee above the cap. Half-yearly
reminders, and one in July-August 2027 to check the first statement. A
household with no fees (ONE ZERO lists 0 ₪) gets nothing. Routes: `GET`/`PUT
/api/finance/bank-fees`.

**Home screen (V55).** `/finance` opens on a screen with its own look
(`frontend/src/components/home`); the other tabs keep the shared one. All of the
household's money is drawn as a tank: what is available today is water, what is
locked is ice, and the water line is to scale. The buttons on it move the water
to the months in which a study fund opens, in today's amounts (no growth, no
future deposits). Around it are the open reminders with the dates of the coming
year, the goals with a "what if we put in more" slider that changes nothing until
it is saved, the money by kind, and one list of what is worth checking: the flags
above, the forgotten-money scan and the insurance overlaps, each finding once.
The line at the top records a buy or a sale ("קניתי 3 VOO ב-640") in the
signed-in person's own portfolio. It is read in the browser without a model call,
shows what will change before saving and can be undone; the household total
follows with the next report. No new backend routes.

### Known limits

The real column headers of both exports and the clearing house XML tags were
checked against public samples and fixtures, not against a live file; the
importer is tolerant and always shows a preview, and unknown files can use the
CSV template. Legacy `.xls` (BIFF) must be saved as `.xlsx` or CSV first. Tax
rules (credit-point values, reservist table) are for 2026 and need a yearly
update in `app/finance/logic.py`.

### Between imports: official monthly returns (V34)

A clearing-house file is a snapshot. To see whether a fund moved since then,
each account can be linked to its public fund / track number (מספר קופה),
read from the import when the file has it, set by hand, or found with the
search box on the page. The backend then pulls that track's monthly returns
from the Capital Market Authority's open data on data.gov.il (Gemel-Net,
Pension-Net, Bituach-Net) and rolls the last imported balance forward:

    balance = balance * (1 + monthly_return - balance_fee/12) + deposit * (1 - deposit_fee)

- It is an **estimate**, labelled as such on the page and in the weekly brief,
  and every new import replaces it with the real balance.
- Returns are published about a month late, so the estimate trails by a month,
  and it stops at the first month with no published return.
- For pension funds and managers' insurance it is rougher: the insurance cost
  inside the product is not modelled.
- Only the public fund number is sent to data.gov.il. A scheduler job refreshes
  each linked fund at most once a day; "עדכן תשואות" refreshes now.

Check the data source from your own machine (inside the backend container):

```bash
python -m app.finance.fund_returns discover          # resources found per dataset
python -m app.finance.fund_returns fund gemel 1360   # last 13 months of one fund
python -m app.finance.fund_returns search gemel ילין # find a fund number by name
```

The "2024 to today" resources of all three datasets are built in (each dataset
also has 1999-2022 and 2023 resources). If they move, the catalogue is searched
for the current one; to pin one yourself, set
`PENSIONNET_RESOURCE_ID` / `BITUACHNET_RESOURCE_ID` (or `GEMELNET_RESOURCE_ID`)
in `backend/.env`. `FUND_RETURNS_ENABLED=false` turns the feature off.

## API reference

All routes except `/api/health`, `/api/auth/verify`, `/api/fx/usd-ils`, `/api/ticker/validate` and a shared `/api/reports/{id}` need the bearer token minted by the frontend, and `{user_id}` must be the caller.

| Area | Routes |
|---|---|
| Auth | `POST /api/auth/verify` |
| Portfolio | `POST /api/portfolio` · `GET /api/portfolio/{user_id}` · `POST /api/portfolio/parse` · `GET /api/portfolio/{user_id}/tax-estimate` · `GET`/`PUT /api/watchlist/{user_id}` · `GET /api/ticker/validate` · `GET /api/fx/usd-ils` |
| Household finance | `/api/finance/…`: `household`, `networth`, `goals`, `members` (+ `invite`, `join`, `leave`), `import/preview`, `import/commit`, `accounts`, `policies`, `members/{id}/tax/{year}`, `template/{kind}`, `reminders/send-now`, `accounts/{id}/fund`, `returns/refresh`, `funds/search` |
| AI report | `GET /api/generate-report` (SSE) · `POST /api/resume-graph` (SSE) · `GET /api/reports/history/{user_id}` · `GET /api/reports/series/{user_id}` · `GET /api/reports/{id}` · `POST /api/reports/{id}/share` · `POST /api/reports/{id}/ask` (stream) · `GET`/`DELETE /api/memories/{user_id}` |
| Delivery | `GET`/`PUT /api/delivery-preferences/{user_id}` · `PUT /api/users/{user_id}/language` · `POST /api/telegram/link-code/{user_id}` · `POST /api/telegram/connect/{user_id}` · `GET /api/alerts/preview/{user_id}` · `GET /api/digest/preview/{user_id}` · `GET /api/digests/{kind}/preview/{user_id}` · `POST /api/digests/{kind}/send/{user_id}` · `POST /api/deliveries/run-now/{user_id}` · `POST /api/run-due-deliveries` (needs `X-Cron-Secret`) |

`/api/generate-report` is `GET` because the browser's `EventSource` only supports GET; the token rides as a query parameter.

## Author

Built by **Idan** ([@IdanRodri17](https://github.com/IdanRodri17)), starting as the capstone project for the CyberPro AI Developer Bootcamp at ELAD Software.
