"""Restock Sub-Agent: FMCG distributor SKU catalog lookup & HITL > ₹2,000 Purchase Order gate."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.db import get_conn, now_ist_iso

HITL_THRESHOLD_INR = 2000.0
_SKU_DRAFTS: dict[str, dict[str, Any]] = {}


SKU_ALIASES = {
    "chai": "SKU-CHAI",
    "chay": "SKU-CHAI",
    "tea": "SKU-CHAI",
    "चाय": "SKU-CHAI",
    "chini": "SKU-CHINI",
    "sugar": "SKU-CHINI",
    "चीनी": "SKU-CHINI",
    "tel": "SKU-OIL",
    "oil": "SKU-OIL",
    "तेल": "SKU-OIL",
    "salt": "SKU-SALT",
    "namak": "SKU-SALT",
    "नमक": "SKU-SALT",
    "atta": "SKU-ATTA",
    "आटा": "SKU-ATTA",
    "parle": "SKU-PARLE-G",
    "पार्ले": "SKU-PARLE-G",
    "maggi": "SKU-MAGGI",
    "मैगी": "SKU-MAGGI",
    "dal": "SKU-DAAL",
    "daal": "SKU-DAAL",
    "दाल": "SKU-DAAL",
    "besan": "SKU-BESAN",
    "बेसन": "SKU-BESAN",
    "surf": "SKU-SURF",
    "सर्फ": "SKU-SURF",
    "lifebuoy": "SKU-LIFEBUOY",
    "soap": "SKU-LIFEBUOY",
    "साबुन": "SKU-LIFEBUOY",
    "colgate": "SKU-COLGATE",
    "कोलगेट": "SKU-COLGATE",
    "ghee": "SKU-GHEE",
    "घी": "SKU-GHEE",
    "rice": "SKU-RICE",
    "chawal": "SKU-RICE",
    "चावल": "SKU-RICE",
    "mirch": "SKU-MIRCHI",
    "mirchi": "SKU-MIRCHI",
    "मिर्च": "SKU-MIRCHI",
}


def _match_sku(conn: Any, sku_query: str) -> Any:
    q = sku_query.strip().lower()
    skus = conn.execute("SELECT * FROM inventory_skus").fetchall()
    for alias, code in SKU_ALIASES.items():
        if alias in q:
            for sku in skus:
                if sku["sku_code"] == code:
                    return sku
    for sku in skus:
        haystack = f"{sku['sku_code']} {sku['name_en']} {sku['name_hi']}".lower()
        if q in haystack or any(token in haystack for token in q.split() if len(token) > 2):
            return sku
    return None


def get_inventory_status(
    sku_query: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Read-only inventory check: return specific SKU stock or all low-stock items without placing any order."""
    with get_conn(db_path) as conn:
        if sku_query and sku_query.strip():
            sku = _match_sku(conn, sku_query)
            if not sku:
                return {"status": "SKU_NOT_FOUND", "message": f"'{sku_query}' inventory mein nahi mila."}
            is_low = int(sku["current_stock"]) <= int(sku["reorder_threshold"])
            return {
                "status": "STOCK_INFO",
                "sku_code": sku["sku_code"],
                "sku_name": sku["name_en"],
                "current_stock": sku["current_stock"],
                "unit": sku["unit"],
                "reorder_threshold": sku["reorder_threshold"],
                "is_low_stock": is_low,
                "unit_cost_inr": sku["unit_cost_inr"],
                "retail_price_inr": sku["retail_price_inr"],
            }

        rows = conn.execute("SELECT * FROM inventory_skus ORDER BY current_stock ASC").fetchall()
        low_items = [
            {
                "sku_name": r["name_en"],
                "current_stock": r["current_stock"],
                "unit": r["unit"],
                "reorder_threshold": r["reorder_threshold"],
            }
            for r in rows
            if int(r["current_stock"]) <= int(r["reorder_threshold"])
        ]
        return {
            "status": "LOW_STOCK_REPORT",
            "low_stock_count": len(low_items),
            "low_stock_items": low_items,
            "total_skus": len(rows),
        }


def add_inventory_sku(
    name: str | None = None,
    current_stock: int | None = None,
    unit: str | None = None,
    wholesale_price_inr: float | None = None,
    retail_price_inr: float | None = None,
    retail_unit_label: str | None = None,
    distributor_name: str | None = None,
    session_id: str = "default",
    db_path: str | None = None,
) -> dict[str, Any]:
    """Add a new SKU to store inventory, using multi-turn draft memory for missing wholesale/retail prices."""
    draft = dict(_SKU_DRAFTS.get(session_id, {}))
    if name and name.strip():
        draft["name"] = name.strip().title()
    if current_stock is not None and int(current_stock) >= 0:
        draft["current_stock"] = int(current_stock)
    if unit and unit.strip():
        draft["unit"] = unit.strip().lower()
    if wholesale_price_inr is not None and float(wholesale_price_inr) > 0:
        draft["wholesale_price_inr"] = round(float(wholesale_price_inr), 2)
    if retail_price_inr is not None and float(retail_price_inr) > 0:
        draft["retail_price_inr"] = round(float(retail_price_inr), 2)
    if retail_unit_label and retail_unit_label.strip():
        draft["retail_unit_label"] = retail_unit_label.strip().lower()
    if distributor_name and distributor_name.strip():
        draft["distributor_name"] = distributor_name.strip()

    if not draft.get("name"):
        _SKU_DRAFTS[session_id] = draft
        return {"status": "NEED_NAME", "message": "Naye item ka naam batayein."}

    missing = []
    if not draft.get("wholesale_price_inr"):
        missing.append("wholesale price")
    if not draft.get("retail_price_inr"):
        missing.append("retail price")
    if missing:
        _SKU_DRAFTS[session_id] = draft
        return {
            "status": "NEED_PRICES",
            "draft": draft,
            "message": f"{draft['name']} ke liye {' aur '.join(missing)} batayein.",
        }

    _SKU_DRAFTS.pop(session_id, None)
    clean_name = draft["name"]
    slug = "".join(ch for ch in clean_name.upper() if ch.isalnum() or ch == " ").strip().replace(" ", "-")[:14]
    sku_code = f"SKU-{slug}"
    stock = draft.get("current_stock", 10)
    stock_unit = draft.get("unit", "peti")
    wholesale = float(draft["wholesale_price_inr"])
    retail = float(draft["retail_price_inr"])
    retail_unit = draft.get("retail_unit_label", "unit")
    distributor = draft.get("distributor_name", "Mewar FMCG Distributors, Udaipur")

    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO inventory_skus (
                sku_code, name_en, name_hi, unit, current_stock, reorder_threshold,
                unit_cost_inr, retail_unit_label, retail_price_inr, distributor_name
            ) VALUES (?, ?, ?, ?, ?, 4, ?, ?, ?, ?)
            """,
            (sku_code, clean_name, clean_name, stock_unit, stock, wholesale, retail_unit, retail, distributor),
        )

    return {
        "status": "SKU_ADDED",
        "sku_code": sku_code,
        "sku_name": clean_name,
        "current_stock": stock,
        "unit": stock_unit,
        "wholesale_price_inr": wholesale,
        "retail_price_inr": retail,
        "retail_unit_label": retail_unit,
    }


def update_inventory_stock(
    sku_query: str,
    new_stock: int,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Update current stock count for an SKU when the shopkeeper reports actual shelf stock."""
    qty = max(0, int(new_stock))
    with get_conn(db_path) as conn:
        sku = _match_sku(conn, sku_query)
        if not sku:
            available = [r["name_en"] for r in conn.execute("SELECT name_en FROM inventory_skus").fetchall()]
            return {
                "status": "SKU_NOT_FOUND",
                "message": f"'{sku_query}' catalog mein nahi mila. Available SKUs: {', '.join(available)}",
            }
        conn.execute(
            "UPDATE inventory_skus SET current_stock = ? WHERE sku_code = ?",
            (qty, sku["sku_code"]),
        )
    return {
        "status": "STOCK_UPDATED",
        "sku_code": sku["sku_code"],
        "sku_name": sku["name_en"],
        "unit": sku["unit"],
        "previous_stock": sku["current_stock"],
        "current_stock": qty,
    }


def check_inventory_and_create_po(
    sku_query: str,
    quantity: int,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Check SKU inventory and create a Purchase Order with mandatory HITL gate if > ₹2,000 or stock is already healthy."""
    qty = max(1, int(quantity))
    with get_conn(db_path) as conn:
        sku = _match_sku(conn, sku_query)
        if not sku:
            available = [r["name_en"] for r in conn.execute("SELECT name_en FROM inventory_skus").fetchall()]
            return {
                "status": "SKU_NOT_FOUND",
                "message": f"'{sku_query}' catalog mein nahi mila. Available SKUs: {', '.join(available)}",
            }

        total_cost = round(float(sku["unit_cost_inr"]) * qty, 2)
        stock_is_healthy = int(sku["current_stock"]) > int(sku["reorder_threshold"])
        requires_hitl = total_cost > HITL_THRESHOLD_INR or stock_is_healthy
        ts = now_ist_iso()

        # Deduplicate: if an identical PENDING_APPROVAL PO exists OR an identical QUEUED_TO_ERP PO was created in the last 15s
        existing_po = conn.execute(
            """
            SELECT * FROM erp_purchase_orders
            WHERE sku_code = ? AND quantity = ? AND status IN ('PENDING_APPROVAL', 'QUEUED_TO_ERP')
            ORDER BY created_at DESC LIMIT 1
            """,
            (sku["sku_code"], qty),
        ).fetchone()
        if existing_po:
            is_dup = existing_po["status"] == "PENDING_APPROVAL"
            if not is_dup:
                from datetime import datetime
                try:
                    prev_dt = datetime.fromisoformat(existing_po["created_at"])
                    curr_dt = datetime.fromisoformat(ts)
                    is_dup = (curr_dt - prev_dt).total_seconds() <= 15.0
                except Exception:
                    is_dup = False
            if is_dup:
                return {
                    "status": existing_po["status"],
                    "deduplicated": True,
                    "po_id": existing_po["po_id"],
                    "sku_code": sku["sku_code"],
                    "sku_name": sku["name_en"],
                    "unit": sku["unit"],
                    "current_stock": sku["current_stock"],
                    "reorder_threshold": sku["reorder_threshold"],
                    "quantity": qty,
                    "total_cost_inr": total_cost,
                    "requires_hitl_confirmation": existing_po["status"] == "PENDING_APPROVAL",
                    "hitl_prompt_hi": f"₹{total_cost:,.0f} ka {sku['name_en']} ({qty} {sku['unit']}) order already logged hai.",
                    "erp_payload": json.loads(existing_po["erp_payload_json"]),
                }

        status = "PENDING_APPROVAL" if requires_hitl else "QUEUED_TO_ERP"
        po_id = f"PO-{uuid.uuid4().hex[:6].upper()}"

        erp_payload = {
            "erp_system": "Mewar-Distributor-SAP-B1",
            "po_id": po_id,
            "store_id": "SHARMA-KIRANA-UDR-01",
            "distributor": sku["distributor_name"],
            "sku_code": sku["sku_code"],
            "sku_name": sku["name_en"],
            "quantity": qty,
            "unit": sku["unit"],
            "unit_cost_inr": sku["unit_cost_inr"],
            "total_cost_inr": total_cost,
            "approval_mode": "HITL_VOICE_OR_TAP" if requires_hitl else "AUTO_UNDER_LIMIT",
            "status": status,
        }

        conn.execute(
            """
            INSERT INTO erp_purchase_orders (po_id, sku_code, sku_name, quantity, total_cost_inr, status, erp_payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                po_id,
                sku["sku_code"],
                sku["name_en"],
                qty,
                total_cost,
                status,
                json.dumps(erp_payload, ensure_ascii=False),
                ts,
                ts,
            ),
        )

    if stock_is_healthy and total_cost > HITL_THRESHOLD_INR:
        prompt_hi = (
            f"{sku['name_en']} ka stock abhi {sku['current_stock']} {sku['unit']} (healthy) hai. "
            f"Phir bhi {qty} {sku['unit']} (₹{total_cost:,.0f}) ka order confirm karein?"
        )
    elif stock_is_healthy:
        prompt_hi = (
            f"{sku['name_en']} ka stock abhi {sku['current_stock']} {sku['unit']} already available hai. "
            f"Phir bhi {qty} {sku['unit']} (₹{total_cost:,.0f}) order karein?"
        )
    elif requires_hitl:
        prompt_hi = f"₹{total_cost:,.0f} ka {sku['name_en']} ({qty} {sku['unit']}) order ready hai — confirm karein?"
    else:
        prompt_hi = f"₹{total_cost:,.0f} ka {sku['name_en']} order seedha Distributor ERP mein queue ho gaya hai."

    return {
        "status": status,
        "po_id": po_id,
        "sku_code": sku["sku_code"],
        "sku_name": sku["name_en"],
        "unit": sku["unit"],
        "current_stock": sku["current_stock"],
        "reorder_threshold": sku["reorder_threshold"],
        "quantity": qty,
        "total_cost_inr": total_cost,
        "requires_hitl_confirmation": requires_hitl,
        "hitl_prompt_hi": prompt_hi,
        "erp_payload": erp_payload,
    }


def resolve_hitl_po(
    decision: str,
    po_id: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Approve or cancel a PENDING_APPROVAL purchase order via voice or UI tap."""
    clean_decision = decision.strip().lower()
    is_confirm = clean_decision in ("confirm", "approved", "approve", "haan", "yes", "ok")
    new_status = "QUEUED_TO_ERP" if is_confirm else "CANCELLED"
    ts = now_ist_iso()

    with get_conn(db_path) as conn:
        if po_id:
            row = conn.execute(
                "SELECT * FROM erp_purchase_orders WHERE po_id = ?",
                (po_id.strip().upper(),),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM erp_purchase_orders WHERE status = 'PENDING_APPROVAL' ORDER BY created_at DESC LIMIT 1"
            ).fetchone()

        if not row:
            return {"status": "NOT_FOUND", "message": "Koi pending approval purchase order nahi mila."}

        if row["status"] != "PENDING_APPROVAL":
            return {
                "status": "ALREADY_RESOLVED",
                "po_id": row["po_id"],
                "current_status": row["status"],
                "message": f"Order {row['po_id']} already {row['status']} hai.",
            }

        payload = json.loads(row["erp_payload_json"])
        payload["status"] = new_status
        payload["confirmed_at"] = ts

        conn.execute(
            """
            UPDATE erp_purchase_orders
            SET status = ?, erp_payload_json = ?, updated_at = ?
            WHERE po_id = ?
            """,
            (new_status, json.dumps(payload, ensure_ascii=False), ts, row["po_id"]),
        )

    return {
        "status": new_status,
        "po_id": row["po_id"],
        "sku_name": row["sku_name"],
        "quantity": row["quantity"],
        "total_cost_inr": row["total_cost_inr"],
        "erp_payload": payload,
    }


def _parse_items_text(items_text: str) -> list[dict[str, Any]]:
    """Parse a comma/aur-separated item string like '2 kilo Chini, 3 kilo Chai Patti' into structured items."""
    import re

    parts = re.split(r",|\baur\b|\band\b", items_text, flags=re.IGNORECASE)
    parsed: list[dict[str, Any]] = []
    for part in parts:
        chunk = part.strip()
        if not chunk:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)", chunk)
        qty = float(m.group(1)) if m else 1.0
        unit = ""
        for u in ("peti", "bori", "tin", "pao", "aadha", "kilo", "kg", "litre", "packet", "box", "bag"):
            if u in chunk.lower():
                unit = u
                break
        parsed.append({"sku_query": chunk, "quantity": qty, "unit": unit})
    return parsed


def calculate_retail_bill(
    items: list[dict[str, Any]] | str,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Calculate itemized retail bill for customer purchases using Indian units (kilo, pao, packet, peti)."""
    if isinstance(items, str):
        items = _parse_items_text(items)

    line_items: list[dict[str, Any]] = []
    unmatched: list[str] = []
    total_bill = 0.0

    with get_conn(db_path) as conn:
        for item in items:
            sku_query = str(item.get("sku_query", "")).strip()
            qty = float(item.get("quantity", 1) or 1)
            unit_hint = str(item.get("unit", "")).strip().lower()
            sku = _match_sku(conn, sku_query)
            if not sku:
                unmatched.append(sku_query)
                continue

            # Convert Indian unit hints
            effective_qty = qty
            if "pao" in unit_hint:
                effective_qty = qty * 0.25
            elif "aadha" in unit_hint or "half" in unit_hint:
                effective_qty = qty * 0.5

            if unit_hint in ("peti", "bori", "tin", "wholesale"):
                unit_price = round(float(sku["unit_cost_inr"]) * 1.12, 2)
                unit_label = sku["unit"]
            else:
                unit_price = float(sku["retail_price_inr"] or sku["unit_cost_inr"])
                unit_label = unit_hint or sku["retail_unit_label"]

            line_total = round(effective_qty * unit_price, 2)
            total_bill += line_total
            line_items.append(
                {
                    "sku_name": sku["name_en"],
                    "quantity": qty,
                    "unit": unit_label,
                    "unit_price_inr": unit_price,
                    "line_total_inr": line_total,
                }
            )

    return {
        "status": "BILL_CALCULATED",
        "line_items": line_items,
        "unmatched_items": unmatched,
        "total_bill_inr": round(total_bill, 2),
        "prompt_hint": (
            f"Total bill ₹{round(total_bill, 2):,.0f} hua. Ask the shopkeeper if they want to record it as udhaar or cash."
        ),
    }
