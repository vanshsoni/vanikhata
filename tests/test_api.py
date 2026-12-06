"""Integration tests for VaniKhata FastAPI endpoints."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.agents.restock_agent import check_inventory_and_create_po
from app.db import init_db
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = str(tmp_path / "api_test.db")
    monkeypatch.setenv("USE_FIRESTORE", "false")
    monkeypatch.setenv("DB_PATH", db_file)
    init_db(db_path=db_file, force_reset=True)
    with TestClient(app) as c:
        yield c, db_file


def test_index_and_state_endpoints(client):
    c, _ = client
    res = c.get("/")
    assert res.status_code == 200
    assert "VaniKhata" in res.text

    state_res = c.get("/api/state")
    assert state_res.status_code == 200
    data = state_res.json()
    assert data["store_name"] == "Sharma Kirana Store, Udaipur"
    assert len(data["inventory_skus"]) == 15
    assert isinstance(data["khata_ledger"], list)


def test_hitl_endpoint_and_reset(client):
    c, db_file = client
    po = check_inventory_and_create_po("Parle-G", 10, db_path=db_file)
    assert po["status"] == "PENDING_APPROVAL"

    hitl_res = c.post(f"/api/hitl/{po['po_id']}", json={"decision": "confirm"})
    assert hitl_res.status_code == 200
    assert hitl_res.json()["result"]["status"] == "QUEUED_TO_ERP"

    # Batch HITL test: confirm 1, cancel 1
    po1 = check_inventory_and_create_po("Fortune Besan", 2, db_path=db_file)
    po2 = check_inventory_and_create_po("Mustard Oil", 5, db_path=db_file)
    batch_res = c.post(
        "/api/hitl-batch",
        json={
            "items": [
                {"po_id": po1["po_id"], "decision": "confirm"},
                {"po_id": po2["po_id"], "decision": "cancel"},
            ]
        },
    )
    assert batch_res.status_code == 200
    statuses = {r["po_id"]: r["status"] for r in batch_res.json()["results"]}
    assert statuses[po1["po_id"]] == "QUEUED_TO_ERP"
    assert statuses[po2["po_id"]] == "CANCELLED"

    reset_res = c.post("/api/reset-demo")
    assert reset_res.status_code == 200
    assert reset_res.json()["status"] == "RESET_OK"
