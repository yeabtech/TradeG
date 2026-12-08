# TradeGuardian architecture

- `frontend/`: Next.js App Router and TypeScript. Trader screen submits actual Exness MT5 orders and keeps PAPER / SIMULATED positions separate. Manager dashboard controls trading permission and the emergency execution stop and displays actual execution outcomes.
- `backend/`: FastAPI with SQLAlchemy and Alembic. Authentication, role/CSRF checks, Manager settings, local MT5 heartbeats, centralized risk decisions, durable actual execution records/state events, and the independent paper-trading ledger.
- `mt5/TradeGuardianConnectionEA.mq5`: local heartbeat and XAUUSD quote monitor plus a restricted execution bridge. It polls approved jobs, revalidates an Exness MT5 demo or real account, symbol, quote, trading permission, and broker volume rules, then uses MQL5 market trade functions and reports broker results.

## Execution path

1. A Trader request to `POST /trader/intents` passes authentication, CSRF, XAUUSD/BUY-or-SELL validation, Manager fixed-lot enforcement, the centralized risk engine, and the emergency stop.
2. The database transaction creates the intent, a unique durable `QUEUED` execution record, and a `QUEUED` state event. A unique per-Trader idempotency key prevents duplicate records.
3. The loopback-only EA polling endpoint claims one queued record and revalidates risk constraints. Immediately before sending, the EA requests a second backend authorization check.
4. The EA rejects unsupported account modes, servers not beginning with `Exness`, stale quotes, unavailable XAUUSD, disabled trading permissions, unsupported market direction, or invalid Manager volume. DEMO and REAL Exness MT5 accounts are supported; REAL orders can lose real funds.
5. Broker-confirmed fills, partial fills, rejections, and definite failures are persisted with return code, reason, volume, price, MT5 tickets, timestamp, and a state-transition event. The Trader sees success only after confirmed fill data is returned.
6. A claim timeout or ambiguous MT5 response becomes `UNKNOWN`. The EA searches MT5 order/deal history for the stable `TG<execution-id>` tag. It never submits that request again automatically. Unknown execution blocks subsequent Trader orders and prevents turning the emergency stop off until reconciled.

The backend kill switch starts in its emergency-stop-on state. Turning it ON rejects queued/unclaimed jobs. Neither the switch nor shutting down the app can cancel an order already sent to MT5 or close an existing broker position.

## Risk and account boundary

MT5 heartbeat and execution-bridge routes require a loopback client and reject browser-origin requests. Run Uvicorn bound to `127.0.0.1`; do not proxy or expose these routes. The EA sends account mode from `ACCOUNT_TRADE_MODE`, and backend eligibility requires a server beginning with `Exness` and a matching DEMO or REAL mode. Contest and unknown modes fail closed. The EA does not read or transmit account passwords.

The existing centralized risk engine remains authoritative for fresh heartbeat and XAUUSD quote, trading permission, daily loss, maximum positions, and required risk telemetry. It runs both at job claim and immediately before EA execution authorization. Real and paper trades are allowed automatically from 07:30–21:00 daily in `Africa/Addis_Ababa` time; Manager permission ON also allows trading outside that window until the next 07:30, when the override expires. The separate emergency stop blocks trading at any time. Account activity outside the app can race the terminal's reported state; the local heartbeat cannot provide independent broker authentication.

Daily P/L is the existing realized trading-day components plus floating P/L across all open account positions. It conservatively includes the floating P/L of positions opened earlier and excludes deposits/withdrawals/credits/bonuses. When the Manager's daily loss limit is reached, the backend disables trading and queues MT5 close commands for every open account position, retrying while a fresh heartbeat still reports a ticket open. Broker or terminal failures can prevent a close from succeeding immediately, so a daily limit is not a guaranteed maximum-loss amount. The EA uses synchronous WebRequest/order functions on its event thread, so slow local requests or broker responses may delay later timer events.

## PAPER separation and verification

PAPER trades remain virtual database rows and use their existing virtual P/L and daily virtual loss rules. They do not create or close MT5 positions and are never included in the actual execution record list.

Automated tests use a synthetic in-memory database and never connect to a broker. The current `.mq5` must be compiled in MetaEditor and a controlled order must be manually confirmed on an Exness demo account before end-to-end execution can be considered verified. Follow [mt5-demo-execution.md](mt5-demo-execution.md) for compile, setup, one-order, stop, and limitation details. Verify on demo before enabling any real account.
