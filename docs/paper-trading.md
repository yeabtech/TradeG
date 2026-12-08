# TradeGuardian paper trading

## What the simulator does

The `/trade` screen provides actual Exness MT5 BUY/SELL actions and PAPER BUY/SELL actions. PAPER actions create virtual XAUUSD positions in PostgreSQL/SQLite. The EA reports fresh Exness quotes and account risk telemetry; it can receive restricted execution jobs for actual orders on a DEMO or REAL Exness account. Closing a paper position changes only a `paper_trades` row. Paper responses and screen sections are labeled `PAPER` or `SIMULATED`.

The paper simulator does not create a broker order, MT5 ticket, or real position. The separate actual demo execution flow and its safety limitations are documented in [mt5-demo-execution.md](mt5-demo-execution.md).

## Entry, mark, and close prices

- A PAPER BUY opens at the fresh MT5 XAUUSD ASK.
- A PAPER SELL opens at the fresh MT5 XAUUSD BID.
- An open BUY is marked and closed at the fresh BID.
- An open SELL is marked and closed at the fresh ASK.
- The lot size always comes from the Manager's saved setting. The Trader request schema rejects an additional lot-size field.
- Closing requires a fresh quote. A stale/disconnected quote never becomes an exit price.

The simulator assumes **100 troy ounces per 1.00 lot** for XAUUSD. This is an explicit paper-calculation assumption and is not read from the broker or asserted to match any particular broker's contract specification. Results are calculated in USD; paper entries are blocked unless the monitored account currency is USD.

Unrealized and realized P/L use:

```text
BUY:  (exit/mark BID - entry ASK) × lot size × 100 oz
SELL: (entry BID - exit/mark ASK) × lot size × 100 oz
```

P/L is rounded to cents. The MT5 BID and ASK naturally include the current quoted spread, so the simulator adds **no extra simulated spread or slippage**. It does not model commissions, swaps, fees, partial fills, execution delay, or broker rejection. A paper close uses the newest quote received by the backend, not a guaranteed executable broker price.

## Risk checks and P/L separation

Each paper entry runs the existing backend risk engine first. It requires a fresh connected demo heartbeat, fresh XAUUSD quote, complete Manager settings, fresh account risk telemetry, trading permission ON, actual account daily loss below its limit, and actual MT5 open positions below the configured cap. The paper simulator then checks the separate virtual daily loss and counts open virtual positions together with the MT5-reported open-position count for the Manager's maximum-position cap.

Daily virtual P/L is calculated independently:

```text
realized PAPER P/L closed on the current MT5 broker trading day
+ current unrealized PAPER P/L for all open virtual positions
```

This includes the full floating P/L of open paper positions carried from a previous day. Reaching the Manager's daily loss amount records a `PAPER_DAILY_LOSS_LIMIT` event and blocks new paper entries for that trading day. It does not add virtual P/L to MT5 account P/L or alter the actual MT5 telemetry. Separately, the existing risk engine continues to enforce the actual account's daily loss rule.

Missing or stale broker quote/risk telemetry blocks paper entry. Current virtual P/L is shown as unavailable when the quote is stale. Existing open paper positions remain stored and can be marked again when fresh quotes resume.

## Access and idempotency

All paper routes require an authenticated TRADER session. Manager and unauthenticated requests are rejected by backend role dependencies. Entries require CSRF protection and an `Idempotency-Key` UUID. Retrying the same key and direction returns the existing virtual trade rather than creating another position; reusing the key with different request data is rejected. Traders cannot submit a lot size or a symbol other than XAUUSD.

Routes:

| Route | Purpose |
| --- | --- |
| `GET /trader/paper` | Read open virtual positions, recent closed history, daily virtual P/L, and entry availability |
| `POST /trader/paper` | Open a virtual XAUUSD BUY or SELL |
| `POST /trader/paper/{virtual_trade_id}/close` | Close the caller's virtual position in the database |

## Local setup and manual checks

Apply migrations, then run the backend and frontend using the commands in the repository README. Keep the backend bound to `127.0.0.1` and attach the compiled EA to the already logged-in Exness MT5 terminal as documented in [mt5-demo-execution.md](mt5-demo-execution.md). Keep the emergency execution stop ON when using only the paper simulator.

1. Log in as Manager and configure the fixed lot, daily loss limit, maximum open positions, and trading permission.
2. Log in as Trader and confirm `/trade` separates DEMO order buttons from the PAPER TRADING / SIMULATED section and shows fresh BID/ASK prices.
3. Use **PAPER BUY** and confirm a virtual position is stored at ASK with the Manager's lot. Use **PAPER SELL** to create a separate virtual position at BID. Do not use DEMO BUY/SELL for paper tests.
4. Wait for a new MT5 quote and confirm virtual unrealized P/L updates using BID for BUY and ASK for SELL.
5. Close a virtual position and confirm its status, exit price/time, and realized virtual P/L appear in history. Confirm the real MT5 position count and account P/L are separate and unchanged by this database action.
6. Use automated tests for maximum position and daily virtual loss boundaries. Do not change the MT5 account balance or create broker positions to simulate risk limits.

Paper results are illustrative only. They do not predict actual broker fills, costs, or profits and are not proof that a real trade could be entered or closed at the displayed price.
