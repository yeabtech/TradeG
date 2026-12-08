# MT5 execution design (superseded)

This preparation-only design has been superseded by the implemented Exness MT5 execution bridge. It is retained as a link for older references; its statements that no execution routes or order functions exist are no longer current.

See [mt5-demo-execution.md](mt5-demo-execution.md) for the current queue, state transitions, emergency stop, MT5 history reconciliation, operational setup, manual test procedure, and limitations. The canonical architecture summary is [architecture.md](architecture.md).

End-to-end execution remains unverified until the current `.mq5` source compiles in MetaEditor and one controlled order is confirmed on an Exness demo account. The bridge now supports Exness REAL accounts as well; live orders can lose real funds.
