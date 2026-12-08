# TradeGuardian

TradeGuardian is a role-controlled workspace for XAUUSD. Its local MT5 Expert Advisor reports Exness MT5 heartbeats and quotes and can execute approved BUY/SELL market jobs on connected Exness demo or real accounts. A separate PAPER / SIMULATED ledger remains available and never creates MT5 orders.

## Requirements

- Node.js 20.9+ and npm
- Python 3.10+
- SQLite (included with Python) for local development, or PostgreSQL 14+

## Environment configuration

Copy `backend/.env.example` to `backend/.env`. The defaults use a local SQLite file. Set these backend variables as needed:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | `sqlite:///./tradeguardian.db` locally, or `postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE` for PostgreSQL |
| `FRONTEND_ORIGIN` | Exact browser origin allowed by CORS and CSRF checks; local default is `http://localhost:3000` |
| `SESSION_COOKIE_SECURE` | `false` for local HTTP only; set `true` behind HTTPS |
| `SESSION_TTL_HOURS` | Maximum login session lifetime (default 12) |
| `INVITATION_TTL_HOURS` | Maximum invitation lifetime (default 72; Manager may request 1–168 hours, capped by this setting) |

Copy `frontend/.env.example` to `frontend/.env.local` if a different API origin is needed, then set `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`). This value is a public URL, never a secret. The backend `.env` must remain private; `.gitignore` excludes it.

For PostgreSQL, create an empty database and supply its connection URL through `DATABASE_URL`. The backend uses the psycopg v3 driver. Database credentials belong only in the backend environment.

## Deploy both services on Vercel

The repository root `vercel.json` defines separate Next.js (`frontend`) and FastAPI (`backend`) services. In Vercel, set the project framework to **Services**. The `/api/*` rewrite sends API traffic to FastAPI and preserves the `/api` prefix; the backend exposes both prefixed routes for Vercel and root routes for local development.

Configure these environment variables for the backend service:

| Variable | Production value |
| --- | --- |
| `DATABASE_URL` | A managed PostgreSQL connection URL; Vercel's local filesystem is ephemeral, so do not use the SQLite default |
| `FRONTEND_ORIGIN` | The exact HTTPS origin assigned to this deployment, without a trailing slash or path |
| `SESSION_COOKIE_SECURE` | `true` |

Run `python -m alembic upgrade head` and `python -m app.bootstrap_manager` from the backend against that same PostgreSQL database before signing in. Keep the database URL private. The frontend automatically uses `/api` on deployed hosts and continues using `http://localhost:8000` for local development; no `NEXT_PUBLIC_API_BASE_URL` override is needed for Vercel.

Vercel can build and serve the web services, but this application's MT5 heartbeat and execution bridge deliberately accept loopback requests only. An MT5 terminal running on your computer cannot connect to the Vercel backend as localhost, so live quotes and broker execution will not work through this deployment as configured. Keep the backend reachable from the MT5 terminal on its local machine or deploy a separately secured bridge that the terminal can reach before relying on live trading.

## Install and initialize the database

From the repository root, open a terminal:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m alembic upgrade head
```

Edit `backend/.env` before running the migration if using PostgreSQL or changing the allowed frontend origin. If PowerShell blocks virtual-environment activation, use `backend\.venv\Scripts\python.exe` in place of `python` for each command.

## Create the initial Manager

After migrations, from `backend/`, run:

```powershell
python -m app.bootstrap_manager
```

The command prompts for the Manager email and password without echoing the password, then asks for confirmation. Passwords must be 12–256 characters and are stored as Argon2 hashes. The command refuses to create another Manager; a database-level unique constraint also prevents multiple Managers, including concurrent bootstrap attempts. There is no public Manager registration route.

## Start the apps

Start the API from `backend/`:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Start the frontend in another terminal from the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and sign in at `/login`. A Manager sees the dashboard at `/workspace`; a Trader sees the quote and test-intent page at `/trade`. The API docs are at http://localhost:8000/docs and the health endpoint remains http://localhost:8000/health.

## Invite a Trader

The Manager dashboard does not include invitation controls. A signed-in Manager creates an invitation using `POST /auth/invitations`; the raw one-time token is returned only in that response and must be shared privately with the intended Trader. The Trader opens `/register-trader`, enters the token, email, and a password of at least 12 characters, then signs in. The database stores only a SHA-256 digest of the invitation token. Invitations expire and cannot be reused.

For local development, this PowerShell example requests the CSRF token, prompts for Manager credentials (password entry is hidden), then creates an invitation. Run it while the API is running; the token is printed once:

```powershell
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$csrf = Invoke-RestMethod http://localhost:8000/auth/csrf -WebSession $session
$headers = @{ Origin = 'http://localhost:3000'; 'X-CSRF-Token' = $csrf.csrf_token }
$email = Read-Host 'Manager email'
$securePassword = Read-Host 'Manager password' -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $loginBody = @{ email = $email; password = $password } | ConvertTo-Json
    Invoke-RestMethod http://localhost:8000/auth/login -Method Post -WebSession $session -Headers $headers -ContentType 'application/json' -Body $loginBody | Out-Null
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    Remove-Variable password, loginBody -ErrorAction SilentlyContinue
}
$invitation = Invoke-RestMethod http://localhost:8000/auth/invitations -Method Post -WebSession $session -Headers $headers -ContentType 'application/json' -Body '{}'
$invitation.invitation_token
$invitation.expires_at
```

Share the printed token privately with the intended Trader. Do not save it in source code or a shared log.

API routes:

| Route | Access | Description |
| --- | --- | --- |
| `GET /auth/csrf` | Public | Issues a CSRF token cookie and returns its value for the request header |
| `POST /auth/login` | Public + CSRF | Verifies credentials and sets an HttpOnly session cookie |
| `POST /auth/logout` | CSRF | Revokes the current session and clears cookies |
| `GET /auth/me` | Authenticated | Returns user ID, email, role, and creation date |
| `POST /auth/invitations` | Manager + CSRF | Creates a one-time Trader invitation |
| `GET /auth/invitations` | Manager | Lists invitation IDs, expiry, and use status (never the token) |
| `POST /auth/register-trader` | Public invitation + CSRF | Registers a Trader only; request role fields are rejected |
| `GET /manager/settings` | Manager | Reads the single account's saved settings |
| `PUT /manager/settings` | Manager + CSRF | Validates and saves lot size, daily loss, maximum positions, and trading permission |
| `GET/PUT /manager/execution-control` | Manager; PUT + CSRF | Reads or changes the emergency stop; ON blocks queued orders and the default is ON |
| `GET /manager/executions` | Manager | Lists recent actual execution outcomes, tickets, rejections, and UNKNOWN states |
| `POST /mt5/heartbeat` | Loopback only | Accepts local Exness MT5 account/quote/risk data; rejects non-Exness servers and unsupported account modes |
| `POST /mt5/execution-jobs/*` | Loopback only | Local EA polling, final risk authorization, and broker-result reporting |
| `GET /manager/mt5-status` | Manager | Reads latest local MT5 status; account values become unavailable after 30 seconds without a heartbeat |
| `GET /trader/market-status` | Trader | Reads the actual latest XAUUSD quote; quote values are hidden if disconnected or older than 15 seconds |
| `POST /trader/intents` | Trader + CSRF + Idempotency-Key | Runs centralized risk checks and atomically creates a durable execution job using Manager's fixed lot size |
| `GET /trader/executions/{id}` | Trader | Reads only the caller's execution state and MT5-confirmed fill details |
| `POST /trader/positions/{ticket}/set-take-profit` | Trader + CSRF | Sets an XAUUSD position take-profit for a requested gross USD profit; USD account required |
| `GET /trader/paper` | Trader | Reads labeled PAPER positions, virtual history, and virtual P/L; stale quotes hide current virtual P/L |
| `POST /trader/paper` | Trader + CSRF + Idempotency-Key | Opens a PAPER / SIMULATED position using the Manager's saved lot size and a fresh MT5 XAUUSD quote; database only |
| `POST /trader/paper/{id}/close` | Trader + CSRF | Closes only the caller's virtual position in the paper database using a fresh quote |

The initial settings record is unconfigured and has trading permission OFF. The separate emergency execution stop is initialized ON and must be turned OFF by the Manager before a job can be claimed. Application validation allows lot sizes from 0.01 to 100.00, maximum daily loss from 0.01 to 1,000,000.00, and 1-100 open positions. These are not broker-validated trading constraints. Balance, equity, daily P/L, and position count come only from fresh valid Exness MT5 heartbeats; risk checks fail closed if required values are missing.

Real and paper trade requests are allowed automatically from 07:30 inclusive to 21:00 exclusive in the `Africa/Addis_Ababa` time zone. Turning Manager trading permission ON also allows trading outside that window, until the next 07:30 when the override automatically expires. Turning it OFF does not interrupt the scheduled window; use the separate emergency execution stop to block trades at any time. The backend checks this rule for every intent and final execution authorization.

Session tokens are random opaque values stored only as hashes in the database, held by the browser in an HttpOnly, SameSite=Strict cookie. Mutating requests require the CSRF cookie/header pair and exact configured Origin. CORS is restricted to `FRONTEND_ORIGIN`. Use HTTPS and `SESSION_COOKIE_SECURE=true` outside local development.

## Local Exness MT5 execution bridge

The EA and execution routes are for local development only. Keep the backend bound to `127.0.0.1:8000`; loopback endpoints reject remote and browser-origin requests. Do not proxy or expose the bridge. Only connected MT5 accounts whose server name begins with `Exness` and whose mode is `DEMO` or `REAL` are eligible. Real accounts can place live orders. The EA never reads or transmits the account password.

1. In MT5, confirm the already logged-in account is an Exness demo or real account on its assigned Exness server. Start the backend and frontend using the commands above.
2. In MT5, press **F4** to open MetaEditor. Copy `mt5/TradeGuardianConnectionEA.mq5` to that terminal's data folder under `MQL5/Experts/`, then open the file in MetaEditor.
3. Press **F7** to compile. In MT5, open Navigator > Expert Advisors and refresh if needed. Attach `TradeGuardianConnectionEA` to a chart. It checks the exact `XAUUSD` symbol itself.
4. In MT5, open Tools > Options > Expert Advisors. Enable **Allow WebRequest for listed URL** and add exactly `http://127.0.0.1:8000`.
5. Attach the compiled EA to XAUUSD. Confirm the chart comment and Manager dashboard show a fresh Exness connection, account mode, quote, and risk telemetry.
6. Configure Manager risk settings, turn Trading ON, and turn the emergency execution stop OFF only when ready.
7. As Trader, click BUY or SELL once and wait for an MT5-confirmed result. Do not retry an UNKNOWN result. See the [complete execution procedure](docs/mt5-demo-execution.md), including the immediate stop instructions.

The EA reports account server, currency, balance, equity, account mode, terminal connection state, exact XAUUSD availability, BID, ASK, and the MT5 quote timestamp over loopback. It reads quotes using MT5's `SymbolInfoTick`; a missing symbol or missing tick is reported as unavailable. Quote age is calculated using MT5's server clock, then normalized against local receipt time so broker timezone offsets do not make valid quotes appear to be in the future. The EA reports realized daily P/L and open floating P/L as separate values; the backend computes the total and also receives open-position count for risk checks. It does not send account login IDs or passwords. The backend checks the reported account mode and an Exness server prefix, but this local development monitor cannot independently authenticate the MT5 account.

The Trader screen is available at `/trade` after Trader login. BUY/SELL creates a durable job after the existing backend risk engine checks connection, quote, account risk telemetry, trading day, Manager settings, permission, and open positions. The local EA revalidates the Exness account, account mode, exact symbol, market quote, broker volume constraints, permissions, and backend authorization before submitting. On REAL accounts, orders can lose real funds. Execution state and MT5 order/deal tickets are persisted. An ambiguous timeout becomes UNKNOWN and is reconciled against MT5 history; it is never blindly retried. Traders can request an MT5 take-profit close, set a dollar-denominated gross profit target on a position, or move a position's stop-loss to its entry price (break-even); these position actions are queued and their outcomes are confirmed by the EA. Dollar targets require a USD account and broker price conversion; commissions and swap can change final net profit.

PAPER BUY/SELL remains separately labeled and database-only. Paper virtual P/L and positions are separate from broker P/L and real MT5 positions; a paper close updates only its virtual database row.

### Risk engine limits and time boundary

The EA reports two components: realized trading-deal profit, swap, commission and fee, plus broker-recorded charges, interest, tax, and correction deals since the current trading-day boundary; and current floating profit and swap across all open account positions. The backend adds these components to calculate risk P/L. Deposits, withdrawals, credits, and bonuses are excluded. Including the full floating P/L of positions opened before today is deliberately conservative and can trigger the limit earlier than a strict day-only equity change. Open-position count covers all positions on the connected account. If history or position data cannot be read, the EA sends missing component data and the API blocks new intents.

The trading day starts at 00:00 in MT5 broker server time when available. The EA labels the reported basis. UTC is the documented fallback if MT5 server time is unavailable; missing/invalid risk telemetry still fails closed. When P/L reaches or exceeds the configured loss amount, the backend turns trading permission OFF and records one `DAILY_LOSS_LIMIT` breach per trading day. It queues close requests for every open position reported by MT5 across the account and retries while a position remains open. Pending orders are not canceled. Accepted, rejected, and duplicate intent attempts are written to `intent_audits`.

## Tests and frontend checks

From `backend/` with the virtual environment active:

```powershell
python -m pytest
```

From `frontend/`:

```powershell
npm run lint
npm run build
```

Tests use an isolated in-memory SQLite database and do not access a broker. The real database schema is managed only through Alembic migrations.

For safe manual validation of each risk rule on the local Exness monitor, see [the risk testing guide](docs/demo-risk-testing.md). It does not require opening a position or sending an order.

The implementation and manual verification gate are documented in [mt5-demo-execution.md](docs/mt5-demo-execution.md). An EA compilation and controlled Exness demo order must be manually verified before claiming end-to-end execution works. Verify the EA on demo before enabling any REAL account.

## Scope and security boundary

Manager-only authorization is enforced in backend dependencies, not by frontend visibility. The Manager role is unique and created only by the bootstrap command. Trader accounts can be created only with a valid invitation and receive the Trader role from the server. API responses omit password hashes and session/invitation hashes. No real credentials should be pasted into source code, frontend variables, logs, or this repository.

PostgreSQL persistence, authentication, Manager settings, and the local Exness XAUUSD execution bridge are included. Real-account execution is supported, but this is not a production broker integration. A loopback-only design is not a security boundary between local processes, and broker fills, prices, risk telemetry, and connectivity cannot be guaranteed.
