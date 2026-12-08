# Exness MT5 execution

## Safety and scope

TradeGuardian can submit XAUUSD BUY/SELL market orders through the local MT5 terminal when MT5 reports a matching `DEMO` or `REAL` account mode on an Exness server (server name begins with `Exness`). Contest, unknown, mismatched, non-Exness, or stale account reports fail closed. REAL accounts can lose real funds. Use an Exness demo account to compile and validate the EA before enabling a real account. The EA does not read, store, or transmit the MT5 password.

The backend must listen on `127.0.0.1:8000`; the execution-bridge routes reject non-loopback callers and browser-origin requests. Do not bind the backend to a LAN/public interface, proxy these routes, or enable public API access. Localhost is not an authentication boundary between processes running on the same computer; only run trusted software on this development machine.

The Manager's fixed lot size is authoritative. The Trader cannot choose volume, symbol, or order type. Both the backend risk engine and EA validate execution; each job receives a final backend risk check immediately before the EA checks the terminal and sends it. The emergency execution stop starts ON. The regular Trading permission must also be ON.

## Prepare and compile the EA

1. Apply the database migration and start the backend from `backend/`:

   ```powershell
   python -m alembic upgrade head
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

   Keep this localhost bind. The frontend can be started separately with `npm run dev` from `frontend/`.
2. In MT5, sign in to an Exness demo account for initial validation. Confirm its account server begins with `Exness` and the reported mode is `DEMO`.
3. Press **F4** to open MetaEditor. Copy `mt5\TradeGuardianConnectionEA.mq5` to the terminal's data folder at `MQL5\Experts\TradeGuardianConnectionEA.mq5`.
4. Open that EA in MetaEditor and press **F7**. Resolve any compiler errors and verify the Toolbox reports **0 errors**. The pre-existing `.ex5` file is not proof that the current `.mq5` source compiles.
5. In MT5, open **Tools > Options > Expert Advisors**, enable **Allow WebRequest for listed URL**, and add exactly:

   ```text
   http://127.0.0.1:8000
   ```

   Do not add a public address. Keep the EA's `ExecutionPollIntervalMs` at its default 350 ms unless diagnosing a local performance issue. Its HTTP request timeout defaults to 1200 ms.
6. In Navigator > Expert Advisors, refresh if needed. Attach the newly compiled `TradeGuardianConnectionEA` to the exact **XAUUSD** chart. Enable Algo Trading only if required; disable unrelated trading EAs before enabling any terminal-wide trading permission.
7. Check the EA chart comment for `PASS - Exness MT5 account`, successful heartbeat, fresh quote, and an idle execution bridge. The Manager dashboard must show the Exness server, the matching account mode, a connected terminal, and fresh risk telemetry. No order is possible if any of these are unavailable.

The EA performs its own final checks for supported Exness demo/real mode and server, terminal/account trading permission, XAUUSD trade mode, quote age (15 seconds maximum), and broker min/max/step for the Manager-approved volume. Buy/Sell requests use MT5 market-order functions; no arbitrary MT5 command is accepted.

## Make one controlled demo order

1. Confirm the terminal is still logged into the Exness **demo** account, the XAUUSD chart is active, and the Manager dashboard shows fresh account and risk data.
2. As Manager, configure a conservative fixed lot size accepted by the broker, the daily loss limit, and maximum open positions. Turn ordinary **Trading permission ON** and save.
3. In **Execution safety**, confirm **EMERGENCY STOP ON**. Its initial state is ON and it blocks queueing.
4. Turn **EMERGENCY STOP OFF** only when ready to test. Turning it OFF requires a fresh verified Exness connection and no unresolved UNKNOWN execution.
5. As Trader, click **BUY** or **SELL** once. The UI first shows a processing state. It shows an actual success only after the backend receives an MT5-confirmed fill; verify the displayed executed volume, execution price, and order/deal ticket. A REJECTED/FAILED result is not a fill.
6. If the state is **UNKNOWN**, do not click again. The bridge checks MT5 order/deal history for the execution comment; an unresolved outcome blocks later orders and requires Manager review. A missing history match is not automatically treated as proof that no order was sent.
7. Verify the same record in the Manager dashboard under **Recent executions**. PAPER actions remain separately labeled and never submit an MT5 request.

The validation order is an actual demo-account position and may remain open after the test. TradeGuardian queues closes for all open positions if the configured daily loss limit is reached; otherwise, close test positions from the MT5 terminal and verify the ticket/account yourself. Do not switch to a REAL account until demo validation is complete; real orders use real funds.

## Stop execution immediately

1. As Manager, turn **EMERGENCY STOP ON**. This immediately blocks new orders and rejects jobs that are still queued and unclaimed.
2. If an order may already have reached MT5, the stop cannot cancel or undo it. Check the MT5 terminal and the Manager's execution history; treat a timeout as UNKNOWN until reconciled.
3. For an additional local stop, remove the EA from its chart or disable Algo Trading. Shutting down the backend also stops new job delivery, but does not reverse an order MT5 already received.
4. Manually manage any resulting MT5 position in the terminal. Do not assume switching the stop on closes positions.

## Execution states and known limitations

- Each accepted Trader request creates a durable execution record and transition audit in the same transaction as its intent. A per-Trader idempotency key and unique database constraints prevent creating another job for an HTTP retry with the same key.
- The EA claims a queued job once. A lost response or expired claim becomes `UNKNOWN`; it is never blindly requeued. The EA looks for the stable `TG<execution-id>` order/deal comment in MT5 history and reports a matching full or partial fill. If history cannot establish an outcome, it remains UNKNOWN and blocks further orders until reviewed.
- Broker rejections and definite failures are persisted with return code and reason. A partial fill is recorded with its reported volume and price. Fill certainty is limited by the terminal, broker, connectivity, and MT5 history availability.
- The MT5 bridge uses synchronous `WebRequest` calls and market trade functions on the EA event thread. The configured polling interval is short, but a slow terminal/broker or request timeout can delay subsequent EA timer events. A timer interval is not a latency or execution guarantee.
- The backend uses the existing heartbeat for its final risk check. Account activity outside TradeGuardian can race the reported position count or P/L, and the EA cannot prevent manual trades in MT5. Daily loss limits are not guaranteed loss caps.
- The execution result API is loopback-only, but local processes can reach loopback routes. This development bridge does not provide a separate cryptographic credential between the backend and EA. Do not expose it beyond this machine or run untrusted local software.
- A terminal report or database row alone does not demonstrate a broker fill. Verify order/deal tickets and positions in the connected Exness terminal. This feature is not considered end-to-end verified until the current EA source compiles in MetaEditor and one controlled demo order is manually confirmed.
- The EA sends no MT5 passwords, and the backend does not store them. Never place account credentials in source code, environment variables, or logs.
