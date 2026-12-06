"""Cloud Firestore persistence backend for VaniKhata."""

from __future__ import annotations

import json
import os
from typing import Any

from google.cloud import firestore

_CLIENT: firestore.Client | None = None


def get_firestore_client() -> firestore.Client:
    global _CLIENT
    if _CLIENT is None:
        project = os.getenv("GOOGLE_CLOUD_PROJECT") or None
        _CLIENT = firestore.Client(project=project)
    return _CLIENT


def _next_seq_id(db: firestore.Client, counter_name: str) -> int:
    ref = db.collection("_counters").document(counter_name)
    snap = ref.get()
    val = int(snap.to_dict().get("seq", 0)) + 1 if snap.exists else 1
    ref.set({"seq": val})
    return val


def _clear_collection(db: firestore.Client, name: str) -> None:
    docs = list(db.collection(name).stream())
    if not docs:
        return
    batch = db.batch()
    for i, doc in enumerate(docs, start=1):
        batch.delete(doc.reference)
        if i % 400 == 0:
            batch.commit()
            batch = db.batch()
    batch.commit()


def init_firestore(seed_skus: list[tuple[Any, ...]], now_iso: str, force_reset: bool = False) -> None:
    db = get_firestore_client()
    if force_reset:
        from concurrent.futures import ThreadPoolExecutor

        cols = ("khata_ledger", "whatsapp_receipts", "erp_purchase_orders", "inventory_skus", "nbfc_credit_profile", "chat_history", "_counters")
        with ThreadPoolExecutor(max_workers=7) as pool:
            list(pool.map(lambda c: _clear_collection(db, c), cols))

    existing_skus = list(db.collection("inventory_skus").limit(1).stream())
    if not existing_skus:
        batch = db.batch()
        for row in seed_skus:
            sku_code, name_en, name_hi, unit, current_stock, reorder_threshold, unit_cost_inr, retail_unit_label, retail_price_inr, distributor_name = row
            ref = db.collection("inventory_skus").document(sku_code)
            batch.set(
                ref,
                {
                    "sku_code": sku_code,
                    "name_en": name_en,
                    "name_hi": name_hi,
                    "unit": unit,
                    "current_stock": current_stock,
                    "reorder_threshold": reorder_threshold,
                    "unit_cost_inr": unit_cost_inr,
                    "retail_unit_label": retail_unit_label,
                    "retail_price_inr": retail_price_inr,
                    "distributor_name": distributor_name,
                },
            )
        batch.commit()

        db.collection("nbfc_credit_profile").document("SHARMA-KIRANA-UDR-01").set(
            {
                "store_id": "SHARMA-KIRANA-UDR-01",
                "store_name": "Sharma Kirana Store, Udaipur",
                "monthly_verified_cashflow_inr": 0.0,
                "udhaar_recovery_rate": 0.0,
                "eligibility_score": 0,
                "max_loan_limit_inr": 0.0,
                "interest_tier": "Pending Evaluation",
                "citations_json": json.dumps(
                    ["Waiting for live counter transactions to compute NBFC underwriting score."],
                    ensure_ascii=False,
                ),
                "updated_at": now_iso,
            }
        )


def list_all_ledger() -> list[dict[str, Any]]:
    db = get_firestore_client()
    rows = [d.to_dict() for d in db.collection("khata_ledger").stream()]
    rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
    return rows


def insert_ledger_entry(entry: dict[str, Any]) -> int:
    db = get_firestore_client()
    new_id = _next_seq_id(db, "khata_ledger")
    doc = {**entry, "id": new_id}
    db.collection("khata_ledger").document(str(new_id)).set(doc)
    return new_id


def update_ledger_entry(ledger_id: int, fields: dict[str, Any]) -> None:
    db = get_firestore_client()
    db.collection("khata_ledger").document(str(ledger_id)).update(fields)


def insert_whatsapp_receipt(receipt: dict[str, Any]) -> None:
    db = get_firestore_client()
    new_id = _next_seq_id(db, "whatsapp_receipts")
    db.collection("whatsapp_receipts").document(str(new_id)).set({**receipt, "id": new_id})


def list_all_receipts() -> list[dict[str, Any]]:
    db = get_firestore_client()
    rows = [d.to_dict() for d in db.collection("whatsapp_receipts").stream()]
    rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
    return rows


def list_all_skus() -> list[dict[str, Any]]:
    db = get_firestore_client()
    rows = [d.to_dict() for d in db.collection("inventory_skus").stream()]
    rows.sort(key=lambda r: int(r.get("current_stock", 0)))
    return rows


def update_sku_stock(sku_code: str, new_stock: int) -> None:
    db = get_firestore_client()
    db.collection("inventory_skus").document(sku_code).update({"current_stock": int(new_stock)})


def upsert_sku(sku: dict[str, Any]) -> None:
    db = get_firestore_client()
    db.collection("inventory_skus").document(sku["sku_code"]).set(sku)


def list_all_pos() -> list[dict[str, Any]]:
    db = get_firestore_client()
    rows = [d.to_dict() for d in db.collection("erp_purchase_orders").stream()]
    rows.sort(key=lambda r: str(r.get("created_at", "")), reverse=True)
    return rows


def insert_po(po: dict[str, Any]) -> None:
    db = get_firestore_client()
    db.collection("erp_purchase_orders").document(po["po_id"]).set(po)


def update_po(po_id: str, fields: dict[str, Any]) -> None:
    db = get_firestore_client()
    db.collection("erp_purchase_orders").document(po_id).update(fields)


def get_credit_profile() -> dict[str, Any]:
    db = get_firestore_client()
    snap = db.collection("nbfc_credit_profile").document("SHARMA-KIRANA-UDR-01").get()
    return snap.to_dict() if snap.exists else {}


def update_credit_profile(fields: dict[str, Any]) -> None:
    db = get_firestore_client()
    db.collection("nbfc_credit_profile").document("SHARMA-KIRANA-UDR-01").set(fields, merge=True)


def save_chat_message(role: str, text: str, created_at: str) -> None:
    db = get_firestore_client()
    new_id = _next_seq_id(db, "chat_history")
    db.collection("chat_history").document(str(new_id)).set(
        {"id": new_id, "role": role, "text": text, "created_at": created_at}
    )


def list_chat_history() -> list[dict[str, Any]]:
    db = get_firestore_client()
    rows = [d.to_dict() for d in db.collection("chat_history").stream()]
    rows.sort(key=lambda r: int(r.get("id", 0)))
    return rows[-100:]
