def is_exness_server(account_server: str | None) -> bool:
    """Accept Exness MT5 server groups, whose suffix varies by account."""
    return bool(account_server and account_server.strip().lower().startswith("exness"))


def is_valid_exness_account(account_server: str | None, account_mode: str | None, is_demo: bool) -> bool:
    mode_matches = (account_mode == "DEMO" and is_demo) or (account_mode == "REAL" and not is_demo)
    return is_exness_server(account_server) and mode_matches
