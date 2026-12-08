from app.main import app
from app.schemas import ExecutionResponse, MT5HeartbeatRequest


def test_local_demo_execution_bridge_routes_exist_but_are_not_general_order_routes():
    paths = app.openapi()["paths"]
    assert "/mt5/execution-jobs/next" in paths
    assert "/mt5/execution-jobs/{execution_id}/authorize" in paths
    assert "/mt5/execution-jobs/{execution_id}/result" in paths
    assert "/trader/executions/{execution_id}" in paths
    assert "/manager/executions" in paths
    assert "/orders" not in paths


def test_execution_response_has_no_account_credentials():
    assert "password" not in ExecutionResponse.model_fields
    assert "account_password" not in MT5HeartbeatRequest.model_fields
