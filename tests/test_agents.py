"""Unit tests for VaniKhata sub-agents and telemetry."""

from __future__ import annotations

import pytest

from app.agents.credit_agent import evaluate_nbfc_credit
from app.agents.ledger_agent import (
    correct_last_khata_entry,
    generate_daily_summary,
    get_customer_balance,
    record_khata_entry,
    resolve_hitl_khata,
)
from app.agents.restock_agent import (
    add_inventory_sku,
    calculate_retail_bill,
    check_inventory_and_create_po,
    get_inventory_status,
    resolve_hitl_po,
    update_inventory_stock,
)
from app.db import init_db
from app.telemetry import TurnTelemetry


@pytest.fixture()
def temp_db(tmp_path):
    db_file = str(tmp_path / "test_vanikhata.db")
    init_db(db_path=db_file, force_reset=True)
    return db_file


def test_ledger_record_and_barge_in_correction(temp_db):
    res = record_khata_entry(
        customer_name="Ramesh",
        entry_type="udhaar",
        amount_inr=225,
        items_summary="5 kilo Chini",
        unit_details="5 kilo",
        db_path=temp_db,
    )
    assert res["status"] == "RECORDED"
    assert res["whatsapp_receipt_sent"] is True
    assert res["total_udhaar_balance_inr"] == 225.0

    corr = correct_last_khata_entry(
        new_customer_name="Suresh",
        db_path=temp_db,
    )
    assert corr["status"] == "CORRECTED"
    assert corr["previous_customer"] == "Ramesh"
    assert corr["updated_customer"] == "Suresh"

    ramesh_bal = get_customer_balance("Ramesh", db_path=temp_db)
    suresh_bal = get_customer_balance("Suresh", db_path=temp_db)
    assert ramesh_bal["net_udhaar_inr"] == 0.0
    assert suresh_bal["net_udhaar_inr"] == 225.0


def test_phonetic_customer_ambiguity_prompt(temp_db):
    first = record_khata_entry("Bhavani", "payment_received", 10000, "Advance", db_path=temp_db)
    assert first["status"] == "RECORDED"

    # Similar spelling "Bhawani" should pause and ask instead of creating a duplicate
    ambig = record_khata_entry("Bhawani", "udhaar", 5000, "Kirana items", db_path=temp_db)
    assert ambig["status"] == "AMBIGUOUS_CUSTOMER"
    assert ambig["matched_existing_customer"] == "Bhavani"

    # Using the matched existing customer succeeds and nets to -5000
    confirmed = record_khata_entry("Bhavani", "udhaar", 5000, "Kirana items", confirm_high_value=True, db_path=temp_db)
    assert confirmed["status"] == "RECORDED"
    assert confirmed["total_udhaar_balance_inr"] == -5000.0


def test_khata_high_value_udhaar_hitl_and_multi_item(temp_db):
    pending = record_khata_entry(
        customer_name="Ramesh",
        entry_type="udhaar",
        amount_inr=2500,
        items_summary="2 Parle-G, 5 kilo Chini, 1 Tata Salt",
        db_path=temp_db,
    )
    assert pending["status"] == "PENDING_APPROVAL"
    assert pending["requires_hitl_confirmation"] is True
    assert pending["hitl_type"] == "khata"

    # Duplicate high-value pending call returns the same KH-ID without creating a second pending entry
    dup_pending = record_khata_entry(
        customer_name="Ramesh",
        entry_type="udhaar",
        amount_inr=2500,
        items_summary="2 Parle-G, 5 kilo Chini, 1 Tata Salt",
        db_path=temp_db,
    )
    assert dup_pending["deduplicated"] is True
    assert dup_pending["po_id"] == pending["po_id"]

    committed = resolve_hitl_khata("confirm", hitl_id=pending["po_id"], db_path=temp_db)
    assert committed["status"] == "RECORDED"
    assert committed["items_summary"] == "2 Parle-G, 5 kilo Chini, 1 Tata Salt"
    assert committed["total_udhaar_balance_inr"] == 2500.0


def test_multi_turn_draft_slot_memory(temp_db):
    # Turn 1: name + item, no amount
    t1 = record_khata_entry(
        customer_name="Yash",
        entry_type="udhaar",
        items_summary="1 peti Tata Tea Gold",
        session_id="sess-1",
        db_path=temp_db,
    )
    assert t1["status"] == "NEED_AMOUNT"
    assert t1["draft"]["customer_name"] == "Yash"

    # Turn 2: only amount given; backend merges with draft automatically
    t2 = record_khata_entry(
        amount_inr=1600,
        session_id="sess-1",
        db_path=temp_db,
    )
    assert t2["status"] == "RECORDED"
    assert t2["customer_name"] == "Yash"
    assert t2["items_summary"] == "1 peti Tata Tea Gold"
    assert t2["amount_inr"] == 1600.0


def test_restock_hitl_gate_over_2000(temp_db):
    # Low-stock SKU <= 2000 auto-queues; rapid duplicate call is deduplicated
    small_po = check_inventory_and_create_po("Parle-G", 5, db_path=temp_db)
    assert small_po["total_cost_inr"] == 1500.0
    assert small_po["requires_hitl_confirmation"] is False
    assert small_po["status"] == "QUEUED_TO_ERP"
    dup_small = check_inventory_and_create_po("Parle-G", 5, db_path=temp_db)
    assert dup_small["deduplicated"] is True
    assert dup_small["po_id"] == small_po["po_id"]

    # Healthy-stock SKU (Tata Salt: 8 > threshold 4) pauses for confirmation even <= 2000
    healthy_po = check_inventory_and_create_po("Tata Salt", 2, db_path=temp_db)
    assert healthy_po["total_cost_inr"] == 1250.0
    assert healthy_po["requires_hitl_confirmation"] is True
    assert healthy_po["status"] == "PENDING_APPROVAL"

    # > 2000 pauses in PENDING_APPROVAL
    big_po = check_inventory_and_create_po("Parle-G", 10, db_path=temp_db)
    assert big_po["total_cost_inr"] == 3000.0
    assert big_po["requires_hitl_confirmation"] is True
    assert big_po["status"] == "PENDING_APPROVAL"

    resolved = resolve_hitl_po(decision="confirm", po_id=big_po["po_id"], db_path=temp_db)
    assert resolved["status"] == "QUEUED_TO_ERP"
    assert resolved["erp_payload"]["status"] == "QUEUED_TO_ERP"

    # Idempotency: cancelling an already-confirmed PO should not overwrite it
    dup = resolve_hitl_po(decision="cancel", po_id=big_po["po_id"], db_path=temp_db)
    assert dup["status"] == "ALREADY_RESOLVED"
    assert dup["current_status"] == "QUEUED_TO_ERP"

    # Update stock tool
    upd = update_inventory_stock("Parle-G", 50, db_path=temp_db)
    assert upd["status"] == "STOCK_UPDATED"
    assert upd["current_stock"] == 50

    # Read-only inventory status checks should NOT create any PO
    low_report = get_inventory_status(db_path=temp_db)
    assert low_report["status"] == "LOW_STOCK_REPORT"
    assert low_report["low_stock_count"] >= 3
    besan_info = get_inventory_status("Fortune Besan", db_path=temp_db)
    assert besan_info["status"] == "STOCK_INFO"
    assert besan_info["is_low_stock"] is True

    # Add new SKU across two turns
    step1 = add_inventory_sku(name="Britannia Marie", current_stock=12, session_id="sku-s1", db_path=temp_db)
    assert step1["status"] == "NEED_PRICES"
    step2 = add_inventory_sku(wholesale_price_inr=420, retail_price_inr=10, retail_unit_label="packet", session_id="sku-s1", db_path=temp_db)
    assert step2["status"] == "SKU_ADDED"
    assert step2["sku_name"] == "Britannia Marie"
    assert step2["wholesale_price_inr"] == 420.0
    assert step2["retail_price_inr"] == 10.0


def test_retail_bill_calculator(temp_db):
    bill = calculate_retail_bill(
        items=[
            {"sku_query": "Chini", "quantity": 2, "unit": "kilo"},
            {"sku_query": "Parle-G", "quantity": 3, "unit": "packet"},
            {"sku_query": "Toor Dal", "quantity": 1, "unit": "pao"},
        ],
        db_path=temp_db,
    )
    assert bill["status"] == "BILL_CALCULATED"
    # 2*46 + 3*10 + 0.25*145 = 92 + 30 + 36.25 = 158.25
    assert bill["total_bill_inr"] == 158.25
    assert len(bill["line_items"]) == 3

    # Also test string input with Hindi/Hinglish aliases like '2 kilo Chini, 3 kilo Chai Patti'
    str_bill = calculate_retail_bill("2 kilo Chini, 3 kilo Chai Patti", db_path=temp_db)
    assert str_bill["status"] == "BILL_CALCULATED"
    assert str_bill["total_bill_inr"] == 512.0  # 2*46 + 3*140


def test_nbfc_credit_and_daily_summary(temp_db):
    # With zero transactions, credit must be 0 / INSUFFICIENT_DATA (no fake baseline)
    empty_credit = evaluate_nbfc_credit(db_path=temp_db)
    assert empty_credit["status"] == "INSUFFICIENT_DATA"
    assert empty_credit["eligibility_score"] == 0
    assert empty_credit["max_loan_limit_inr"] == 0.0

    # With real cash + repayments >= ₹45,000, store qualifies for Tier-A 1.5x limit
    record_khata_entry("Meena Devi", "cash", 30000, "Bulk Grocery", db_path=temp_db)
    record_khata_entry("Ramesh", "payment_received", 20000, "Udhaar recovery", db_path=temp_db)
    credit = evaluate_nbfc_credit(db_path=temp_db)
    assert credit["status"] == "ELIGIBLE"
    assert credit["eligibility_score"] >= 85
    assert credit["max_loan_limit_inr"] == 75000.0
    assert len(credit["citations"]) >= 3

    summary = generate_daily_summary(db_path=temp_db)
    assert "Sharma Kirana Store" in summary["whatsapp_summary_text"]
    assert summary["cash_sales_inr"] == 30000.0


def test_telemetry_cost_under_budget():
    tel = TurnTelemetry()
    tel.mark_user_turn_end()
    lat = tel.measure_first_response()
    assert lat is not None and lat >= 45
    snap = tel.record_usage(None)
    assert snap["under_budget"] is True
    assert snap["cost_inr"] < 0.15


def test_model_armor_passthrough_when_unconfigured(monkeypatch):
    from app.security import screen_user_input

    monkeypatch.delenv("MODEL_ARMOR_TEMPLATE", raising=False)
    res = screen_user_input("Ramesh ke 500 udhaar likho")
    assert res["allowed"] is True
    assert res["mode"] == "passthrough"


def test_adk_multi_agent_hierarchy():
    from app.agents.adk_agents import ADK_TOOL_MAP, root_dispatcher_agent

    assert root_dispatcher_agent.name == "vanikhata_root_dispatcher"
    assert len(root_dispatcher_agent.sub_agents) == 3
    assert "record_khata_entry" in ADK_TOOL_MAP
    assert "check_inventory_and_create_po" in ADK_TOOL_MAP
    assert "evaluate_nbfc_credit" in ADK_TOOL_MAP
