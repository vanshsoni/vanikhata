"""Ledger Sub-Agent: digital udhaar/cash khata, barge-in corrections, WhatsApp receipts, and daily summary."""

from __future__ import annotations

import difflib
import re
import uuid
from typing import Any

from app.db import get_conn, now_ist_iso, today_ist_date

KHATA_HITL_THRESHOLD_INR = 2000.0
_PENDING_KHATA_HITL: dict[str, dict[str, Any]] = {}
_SESSION_DRAFTS: dict[str, dict[str, Any]] = {}

CUSTOMER_PHONES = {
    "ramesh": "+91 98290-XX412",
    "suresh": "+91 94140-XX218",
    "meena devi": "+91 97845-XX903",
    "mahesh": "+91 94141-XX809",
}


def _masked_phone(customer_name: str) -> str:
    return CUSTOMER_PHONES.get(customer_name.strip().lower(), "+91 98291-XX000")


def _compute_customer_udhaar(conn: Any, customer_name: str) -> float:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(
            CASE WHEN entry_type = 'udhaar' THEN amount_inr
                 WHEN entry_type = 'payment_received' THEN -amount_inr
                 ELSE 0 END
        ), 0.0) AS bal
        FROM khata_ledger
        WHERE LOWER(customer_name) = LOWER(?)
        """,
        (customer_name.strip(),),
    ).fetchone()
    return round(float(row["bal"]), 2) if row else 0.0


def _phonetic_key(name: str) -> str:
    """Normalize common Hindi/English phonetic spelling variations (v/w, ee/i, oo/u, etc.)."""
    s = re.sub(r"\b(ji|bhai|saheb|sahab)\b", "", name.strip().lower())
    s = re.sub(r"[^a-z0-9]", "", s)
    s = s.replace("w", "v").replace("ee", "i").replace("oo", "u").replace("ph", "f").replace("bh", "b")
    return s


def _find_similar_customer(conn: Any, candidate: str) -> tuple[str | None, bool]:
    """Return (matched_name, is_exact). Checks exact match first, then phonetic/fuzzy similarity."""
    rows = conn.execute("SELECT DISTINCT customer_name FROM khata_ledger").fetchall()
    existing = [r["customer_name"] for r in rows]
    cand_lower = candidate.strip().lower()
    for name in existing:
        if name.strip().lower() == cand_lower:
            return name, True

    cand_key = _phonetic_key(candidate)
    best_name = None
    best_score = 0.0
    for name in existing:
        ex_key = _phonetic_key(name)
        if cand_key and cand_key == ex_key:
            return name, False
        score = difflib.SequenceMatcher(None, cand_key, ex_key).ratio()
        if score >= 0.80 and score > best_score:
            best_score = score
            best_name = name
    return best_name, False


def record_khata_entry(
    customer_name: str | None = None,
    entry_type: str | None = None,
    amount_inr: float | None = None,
    items_summary: str | None = None,
    unit_details: str = "",
    confirm_new_customer: bool = False,
    confirm_high_value: bool = False,
    session_id: str = "default",
    db_path: str | None = None,
) -> dict[str, Any]:
    """Record a udhaar, cash, or payment_received entry with multi-turn draft slot memory."""
    draft = dict(_SESSION_DRAFTS.get(session_id, {}))

    if customer_name and customer_name.strip():
        draft["customer_name"] = customer_name.strip().title()
    if entry_type and entry_type.strip().lower() in ("udhaar", "cash", "payment_received"):
        draft["entry_type"] = entry_type.strip().lower()
    if amount_inr is not None and float(amount_inr) > 0:
        draft["amount_inr"] = round(float(amount_inr), 2)
    if items_summary and items_summary.strip():
        draft["items_summary"] = items_summary.strip()
    if unit_details and unit_details.strip():
        draft["unit_details"] = unit_details.strip()

    if not draft.get("customer_name"):
        _SESSION_DRAFTS[session_id] = draft
        return {
            "status": "NEED_CUSTOMER",
            "draft": draft,
            "message": "Customer name missing. Ask the shopkeeper: 'Kiska khata mein likhna hai?'",
        }

    if not draft.get("amount_inr") or float(draft["amount_inr"]) <= 0:
        _SESSION_DRAFTS[session_id] = draft
        item_label = draft.get("items_summary") or "samaan"
        return {
            "status": "NEED_AMOUNT",
            "draft": draft,
            "message": (
                f"Draft saved for {draft['customer_name']} ({item_label}). "
                f"Ask ONLY for the amount: '{draft['customer_name']} ke {item_label} ka kitna rupaya likhna hai?'"
            ),
        }

    clean_name = draft["customer_name"]
    normalized_type = draft.get("entry_type", "udhaar")
    amount = float(draft["amount_inr"])
    final_items = draft.get("items_summary") or ("Payment received" if normalized_type == "payment_received" else "Kirana items")
    final_units = draft.get("unit_details", "")
    ts = now_ist_iso()

    with get_conn(db_path) as conn:
        matched_name, is_exact = _find_similar_customer(conn, clean_name)
        if matched_name and not is_exact and not confirm_new_customer:
            _SESSION_DRAFTS[session_id] = draft
            return {
                "status": "AMBIGUOUS_CUSTOMER",
                "spoken_name": clean_name,
                "matched_existing_customer": matched_name,
                "message": (
                    f"Existing customer '{matched_name}' already exists (sounds like '{clean_name}'). "
                    f"Ask the shopkeeper: 'Kya ye existing {matched_name} ke khate mein likhoon ya naya customer {clean_name} banau?'"
                ),
            }
        if matched_name and is_exact:
            clean_name = matched_name

        # Clear draft now that all slots are resolved
        _SESSION_DRAFTS.pop(session_id, None)

        # Deduplicate rapid identical tool calls (within 10 seconds)
        recent_dup = conn.execute(
            """
            SELECT * FROM khata_ledger
            WHERE LOWER(customer_name) = LOWER(?) AND entry_type = ? AND amount_inr = ?
            ORDER BY id DESC LIMIT 1
            """,
            (clean_name, normalized_type, amount),
        ).fetchone()
        if recent_dup:
            from datetime import datetime
            try:
                prev_dt = datetime.fromisoformat(recent_dup["created_at"])
                curr_dt = datetime.fromisoformat(ts)
                if (curr_dt - prev_dt).total_seconds() <= 10.0:
                    bal = _compute_customer_udhaar(conn, clean_name)
                    return {
                        "status": "RECORDED",
                        "deduplicated": True,
                        "ledger_id": recent_dup["id"],
                        "customer_name": recent_dup["customer_name"],
                        "entry_type": recent_dup["entry_type"],
                        "amount_inr": recent_dup["amount_inr"],
                        "items_summary": recent_dup["items_summary"],
                        "total_udhaar_balance_inr": bal,
                        "whatsapp_receipt_sent": True,
                    }
            except Exception:
                pass

        if normalized_type == "udhaar" and amount > KHATA_HITL_THRESHOLD_INR and not confirm_high_value:
            for existing_id, pending in _PENDING_KHATA_HITL.items():
                if (
                    pending["customer_name"].lower() == clean_name.lower()
                    and pending["entry_type"] == normalized_type
                    and float(pending["amount_inr"]) == amount
                ):
                    return {
                        "status": "PENDING_APPROVAL",
                        "deduplicated": True,
                        "hitl_type": "khata",
                        "po_id": existing_id,
                        "customer_name": clean_name,
                        "amount_inr": amount,
                        "items_summary": pending["items_summary"],
                        "requires_hitl_confirmation": True,
                        "hitl_prompt_hi": (
                            f"₹{amount:,.0f} ka {clean_name} ka udhaar ({pending['items_summary']}) "
                            f"already approval ke liye ready hai — confirm karein?"
                        ),
                    }
            hitl_id = f"KH-{uuid.uuid4().hex[:6].upper()}"
            _PENDING_KHATA_HITL[hitl_id] = {
                "customer_name": clean_name,
                "entry_type": normalized_type,
                "amount_inr": amount,
                "items_summary": final_items,
                "unit_details": final_units,
                "db_path": db_path,
            }
            return {
                "status": "PENDING_APPROVAL",
                "hitl_type": "khata",
                "po_id": hitl_id,
                "customer_name": clean_name,
                "amount_inr": amount,
                "items_summary": final_items,
                "requires_hitl_confirmation": True,
                "hitl_prompt_hi": (
                    f"₹{amount:,.0f} ka {clean_name} ka udhaar ({final_items}) "
                    f"₹2,000 se zyada hai — confirm karein?"
                ),
            }

        cur = conn.execute(
            """
            INSERT INTO khata_ledger (customer_name, entry_type, amount_inr, items_summary, unit_details, is_corrected, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (clean_name, normalized_type, amount, final_items, final_units, ts),
        )
        ledger_id = cur.lastrowid
        new_balance = _compute_customer_udhaar(conn, clean_name)

        if normalized_type == "udhaar":
            wa_msg = (
                f"नमस्ते {clean_name} जी, Sharma Kirana Store (Udaipur) में ₹{amount:,.0f} उधार "
                f"({final_items}) दर्ज किया गया। कुल बाकी: ₹{new_balance:,.0f}।"
            )
        elif normalized_type == "payment_received":
            wa_msg = (
                f"नमस्ते {clean_name} जी, Sharma Kirana Store में ₹{amount:,.0f} जमा प्राप्त हुए। "
                f"शेष उधार: ₹{new_balance:,.0f}। धन्यवाद!"
            )
        else:
            wa_msg = (
                f"नमस्ते {clean_name} जी, Sharma Kirana Store में ₹{amount:,.0f} नकद खरीद "
                f"({final_items}) की रसीद। धन्यवाद!"
            )

        conn.execute(
            """
            INSERT INTO whatsapp_receipts (ledger_id, customer_name, phone_masked, message_text, status, created_at)
            VALUES (?, ?, ?, ?, 'SENT', ?)
            """,
            (ledger_id, clean_name, _masked_phone(clean_name), wa_msg, ts),
        )

    return {
        "status": "RECORDED",
        "ledger_id": ledger_id,
        "customer_name": clean_name,
        "entry_type": normalized_type,
        "amount_inr": amount,
        "items_summary": final_items,
        "total_udhaar_balance_inr": new_balance,
        "whatsapp_receipt_sent": True,
        "whatsapp_message": wa_msg,
    }


def resolve_hitl_khata(
    decision: str,
    hitl_id: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Confirm or cancel a pending high-value (> ₹2,000) udhaar entry."""
    clean_decision = decision.strip().lower()
    is_confirm = clean_decision in ("confirm", "approved", "approve", "haan", "yes", "ok")

    target_id = hitl_id.strip().upper() if hitl_id else (list(_PENDING_KHATA_HITL.keys())[-1] if _PENDING_KHATA_HITL else None)
    if not target_id or target_id not in _PENDING_KHATA_HITL:
        return {"status": "NOT_FOUND", "message": "Koi pending high-value udhaar entry nahi mili."}

    pending = _PENDING_KHATA_HITL.pop(target_id)
    if not is_confirm:
        return {"status": "CANCELLED", "hitl_id": target_id, "customer_name": pending["customer_name"]}

    return record_khata_entry(
        customer_name=pending["customer_name"],
        entry_type=pending["entry_type"],
        amount_inr=pending["amount_inr"],
        items_summary=pending["items_summary"],
        unit_details=pending["unit_details"],
        confirm_new_customer=True,
        confirm_high_value=True,
        db_path=db_path or pending.get("db_path"),
    )


def correct_last_khata_entry(
    new_customer_name: str | None = None,
    new_amount_inr: float | None = None,
    new_items_summary: str | None = None,
    new_entry_type: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Correct the most recent ledger entry (used when user barges in mid-sentence)."""
    ts = now_ist_iso()
    with get_conn(db_path) as conn:
        last = conn.execute("SELECT * FROM khata_ledger ORDER BY id DESC LIMIT 1").fetchone()
        if not last:
            return {"status": "ERROR", "message": "Koi purani entry nahi mili."}

        old_customer = last["customer_name"]
        updated_customer = new_customer_name.strip().title() if new_customer_name else old_customer
        updated_amount = round(float(new_amount_inr), 2) if new_amount_inr is not None else float(last["amount_inr"])
        updated_items = new_items_summary.strip() if new_items_summary else last["items_summary"]
        updated_type = (
            new_entry_type.strip().lower()
            if new_entry_type and new_entry_type.strip().lower() in ("udhaar", "cash", "payment_received")
            else last["entry_type"]
        )

        conn.execute(
            """
            UPDATE khata_ledger
            SET customer_name = ?, entry_type = ?, amount_inr = ?, items_summary = ?, is_corrected = 1
            WHERE id = ?
            """,
            (updated_customer, updated_type, updated_amount, updated_items, last["id"]),
        )

        new_balance = _compute_customer_udhaar(conn, updated_customer)
        wa_msg = (
            f"सुधार रसीद: नमस्ते {updated_customer} जी, Sharma Kirana Store में ₹{updated_amount:,.0f} "
            f"({updated_items}) {updated_type} अपडेट किया गया। कुल बाकी: ₹{new_balance:,.0f}।"
        )
        conn.execute(
            """
            INSERT INTO whatsapp_receipts (ledger_id, customer_name, phone_masked, message_text, status, created_at)
            VALUES (?, ?, ?, ?, 'SENT', ?)
            """,
            (last["id"], updated_customer, _masked_phone(updated_customer), wa_msg, ts),
        )

    return {
        "status": "CORRECTED",
        "ledger_id": last["id"],
        "previous_customer": old_customer,
        "updated_customer": updated_customer,
        "entry_type": updated_type,
        "amount_inr": updated_amount,
        "items_summary": updated_items,
        "total_udhaar_balance_inr": new_balance,
        "whatsapp_message": wa_msg,
    }


def get_customer_balance(customer_name: str, db_path: str | None = None) -> dict[str, Any]:
    """Fetch current net udhaar balance for a customer."""
    clean_name = customer_name.strip().title()
    with get_conn(db_path) as conn:
        bal = _compute_customer_udhaar(conn, clean_name)
    return {
        "customer_name": clean_name,
        "net_udhaar_inr": bal,
    }


def generate_daily_summary(db_path: str | None = None) -> dict[str, Any]:
    """Aggregate today's kirana hisab and return a shareable WhatsApp summary card."""
    today = today_ist_date()
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT entry_type, amount_inr FROM khata_ledger WHERE created_at LIKE ?",
            (f"{today}%",),
        ).fetchall()

        cash_sales = sum(r["amount_inr"] for r in rows if r["entry_type"] == "cash")
        udhaar_given = sum(r["amount_inr"] for r in rows if r["entry_type"] == "udhaar")
        udhaar_recovered = sum(r["amount_inr"] for r in rows if r["entry_type"] == "payment_received")
        total_tx = len(rows)

        pending_pos = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(total_cost_inr), 0) AS amt FROM erp_purchase_orders WHERE status = 'PENDING_APPROVAL'"
        ).fetchone()
        queued_pos = conn.execute(
            "SELECT COUNT(*) AS cnt FROM erp_purchase_orders WHERE status = 'QUEUED_TO_ERP'"
        ).fetchone()

    whatsapp_text = (
        f"📊 *Sharma Kirana Store, Udaipur — आज का हिसाब ({today})*\n"
        f"• नकद बिक्री (Cash): ₹{cash_sales:,.0f}\n"
        f"• नया उधार दिया: ₹{udhaar_given:,.0f}\n"
        f"• उधार वसूली (Recovered): ₹{udhaar_recovered:,.0f}\n"
        f"• कुल लेन-देन: {total_tx}\n"
        f"• ERP ऑर्डर: {queued_pos['cnt']} Queued | {pending_pos['cnt']} Pending Approval"
    )

    return {
        "date": today,
        "store_name": "Sharma Kirana Store, Udaipur",
        "cash_sales_inr": round(cash_sales, 2),
        "udhaar_given_inr": round(udhaar_given, 2),
        "udhaar_recovered_inr": round(udhaar_recovered, 2),
        "total_transactions": total_tx,
        "pending_erp_approvals": int(pending_pos["cnt"]),
        "queued_erp_orders": int(queued_pos["cnt"]),
        "whatsapp_summary_text": whatsapp_text,
    }
