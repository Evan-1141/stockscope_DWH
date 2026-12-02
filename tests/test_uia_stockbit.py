"""Offline contract tests for the Streamlit-facing Stockbit UIA service."""

import json
from pathlib import Path

from src.uia_stockbit import extract_broker_summary_rows


FIXTURE = Path(__file__).parent / "fixtures" / "uia_broker_summary_observed.json"


def observed_nodes():
    return {node["id"]: node for node in json.loads(FIXTURE.read_text(encoding="utf-8"))["nodes"]}


def test_service_extracts_paired_broker_summary_row_only_from_verified_table():
    result = extract_broker_summary_rows(observed_nodes())
    assert result["error"] is None
    assert result["container_id"] == "panel"
    assert result["table_id"] == "broker-table"
    assert result["rows"][0]["buy"]["broker_code"] == "BK"
    assert result["rows"][0]["sell"]["broker_code"] == "AK"


def test_service_rejects_structure_when_required_header_is_absent():
    nodes = observed_nodes()
    del nodes["bavg"]
    result = extract_broker_summary_rows(nodes)
    assert result["rows"] == []
    assert "Header Broker Summary" in result["error"]


def test_service_preserves_displayed_dash_as_unavailable():
    result = extract_broker_summary_rows(observed_nodes())
    buy_only = result["rows"][1]
    assert buy_only["sell"]["broker_code"] is None
    assert buy_only["sell"]["field_status"]["broker_code"] == "displayed_dash"
