# TradeGuardian demo risk validation

This guide covers automated risk validation and safe manual observation of the Exness MT5 monitor and PAPER / SIMULATED workflow. The EA can execute orders; keep the Manager emergency execution stop ON throughout these risk checks. Use an Exness demo account for the separate controlled order test documented in [mt5-demo-execution.md](mt5-demo-execution.md). Do not run real-account orders as a risk check.

## Safety boundaries

- Use an already logged-in Exness demo terminal for these checks.
- Do not open a position, pending order, or test trade to exercise a risk rule.
- Do not change account balance or equity to simulate a loss.
- Automated backend tests use an in-memory SQLite database and synthetic heartbeat values. They do not use the configured application database or connect to MT5.
- Keep the emergency execution stop ON. An accepted API execution job must not be sent to MT5 during this risk-only validation.
- The PAPER API changes only virtual database rows. PAPER actions do not call MT5 order-placement, modification, or close functions.
- Do not set Manager limits to values intended to cause a real account loss. Use the automated fixtures for threshold scenarios.

## Start the local application

From the repository root, in PowerShell:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

In a second terminal:

```powershell
cd frontend
npm run dev
```

The backend must bind to `127.0.0.1`. In MT5, allow WebRequest to exactly `http://127.0.0.1:8000`. Copy the current EA into that terminal's `MQL5\Experts` directory, compile it in MetaEditor, and attach it to a chart. Leave the Manager emergency execution stop ON for this guide.

## Verify the Manager and Trader screens

1. Sign in as Manager and open `http://localhost:3000/workspace`.
2. Confirm the account shows an Exness server, DEMO mode, a recent heartbeat, and risk data. P/L and open positions should show `Unavailable` until a complete fresh EA heartbeat arrives.
3. Confirm the daily P/L is shown in the account currency and is labeled with its trading-day basis. The Manager screen should show the open-position count.
4. Sign in as Trader and open `http://localhost:3000/trade`. Confirm a fresh quote is visible only while the heartbeat and quote are fresh.
5. Use the **PAPER** controls only if you want to exercise the virtual ledger. Verify no real MT5 order is created. Do not use the actual **BUY** or **SELL** controls in this guide.
6. Sign back in as Manager and set trading permission OFF, save, then return to Trader. The buttons should be disabled with a reason. Turning this setting OFF does not interact with MT5.

To observe connection timeout safely, remove the monitoring EA from its chart and wait more than 30 seconds. The dashboard should mark the terminal disconnected and hide account values. Reattach the monitor afterward. This action does not open or close a position.

## Risk-rule validation map

| Rule | Automated coverage | Safe manual verification |
| --- | --- | --- |
| Trading permission OFF | Intent rejected and audited | Turn permission OFF in Manager settings; confirm Trader buttons are disabled |
| Daily loss limit at or beyond threshold | Synthetic component P/L reaches the limit; permission switches OFF and close commands are queued for account positions | Do not create a loss or test automatic closes on a live account. Confirm the Manager warning only; use automated tests for the breach flow |
| Maximum open positions | Synthetic open-position count at the configured maximum rejects an intent | Observe the account count. Do not create positions to reach the cap |
| MT5 disconnected/stale | Missing and older-than-timeout heartbeat rejects intents | Detach the monitor EA and wait more than 30 seconds; reconnect it afterward |
| Quote stale | Older-than-15-second quote rejects intents and is hidden | If the market has no fresh tick, confirm Trader shows STALE/UNAVAILABLE. Do not change quote data manually |
| Missing/stale risk telemetry | Missing realized P/L, floating P/L, open-position count, or trading day blocks intents | Confirm the Manager screen labels risk values unavailable if the EA cannot report them |
| Manager settings incomplete | Missing required settings blocks intents | Verify the Manager form displays unconfigured values; do not edit the database |
| Unauthorized lot size | A Trader-supplied lot different from Manager's saved lot is rejected and audited | UI has no lot-size input; this rule is API-tested only |
| Symbol other than XAUUSD | Rejected and audited by the API | UI does not permit changing the symbol; API-tested only |
| Duplicate intent | Same idempotency key returns the existing intent; no second intent is stored | Do not double-click to simulate a retry; UI clicks use separate keys. Automated test replays the same key |
| Unauthorized access | Unauthenticated requests get 401; Manager requests to Trader endpoints get 403; Trader requests to Manager-only data get 403 | Sign in under each role and confirm `/trade`/`/workspace` route handling. Backend tests verify API status codes |
| Trading-day boundary | Automated test records a breach immediately before the boundary and confirms a fresh zero-P/L report on the next day does not carry the previous daily total forward | Confirm the EA's reported broker trading day in its chart comment. Do not alter MT5's clock or create trades |
| Overnight floating P/L | Synthetic floating loss contributes to the total and can reach the threshold even with zero realized P/L | Do not create an overnight position for testing. Automated test covers the conservative calculation |
| Risk-breach audit | Database test checks one breach event, observed P/L/threshold, current shutoff, and the future-action plan | No risk-event viewer is included in the UI; use the automated test only |

## P/L definition and limitations

The EA uses `HistorySelect` from 00:00 MT5 broker server time and reports realized trade P/L/cost components separately from current open-position floating P/L. The backend sums the two components in account currency. The floating component covers all currently open positions, including positions opened before the current trading day. This is conservative: it includes the entire current floating P/L of an overnight position and may trip the daily threshold earlier than a strict change-since-midnight equity calculation. Deposits, withdrawals, credits, and bonuses are excluded.

The EA reports the broker server trading day when available and labels UTC as its fallback. Missing components, stale heartbeat/quote, or invalid trading-day telemetry block new intents. Broker-reported telemetry is not independently authenticated by this local development test. Automated tests verify backend decisions and P/L aggregation; they cannot emulate the MetaTrader server's history database. Manual verification of the EA's actual day boundary uses the chart-reported day and existing account history only—do not place a trade to generate test history.

## Run automated checks

From `backend/`:

```powershell
python -m pytest
```

From `frontend/`:

```powershell
npm run lint
npm run build
```

Compile `mt5/TradeGuardianConnectionEA.mq5` in MetaEditor with F7. Compilation verifies the EA source but does not connect to an account. No test in this guide requires an order, a balance change, or a real-money account.
