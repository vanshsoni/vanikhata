"""SQLite persistence layer mirroring Cloud Firestore collections for VaniKhata."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Generator

DEFAULT_DB_PATH = os.getenv("DB_PATH", "vanikhata.db")

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist_iso() -> str:
    """Return current IST timestamp in ISO-8601 format."""
    return datetime.now(IST).isoformat(timespec="seconds")


def today_ist_date() -> str:
    """Return today's date in IST (YYYY-MM-DD)."""
    return datetime.now(IST).strftime("%Y-%m-%d")


SEED_SKUS = [
    ("SKU-PARLE-G", "Parle-G Biscuit", "पारले-जी बिस्कुट", "peti", 2, 5, 300.0, "packet", 10.0, "Mewar FMCG Distributors, Udaipur"),
    ("SKU-CHINI", "Chini (Sugar)", "चीनी", "bori (50kg)", 4, 3, 2150.0, "kg", 46.0, "Rajasthan Agro Wholesale"),
    ("SKU-OIL", "Mustard Oil (Sarson Tel)", "सरसों तेल (15L)", "tin", 2, 4, 2250.0, "litre", 165.0, "Mewar FMCG Distributors, Udaipur"),
    ("SKU-SALT", "Tata Salt", "टाटा नमक (25kg)", "peti", 8, 4, 625.0, "packet", 28.0, "Mewar FMCG Distributors, Udaipur"),
    ("SKU-ATTA", "Aashirvaad Atta", "आशीर्वाद आटा (10kg)", "bag", 6, 5, 420.0, "kg", 45.0, "Rajasthan Agro Wholesale"),
    ("SKU-CHAI", "Tata Tea Gold", "टाटा चाय", "peti", 1, 3, 1450.0, "packet", 140.0, "Mewar FMCG Distributors, Udaipur"),
    ("SKU-MAGGI", "Maggi Noodles (70g)", "मैगी नूडल्स", "peti", 7, 4, 960.0, "packet", 14.0, "Mewar FMCG Distributors, Udaipur"),
    ("SKU-DAAL", "Toor Dal (Arhar)", "अरहर दाल (30kg)", "bori", 5, 3, 3900.0, "kg", 145.0, "Rajasthan Agro Wholesale"),
    ("SKU-BESAN", "Fortune Besan", "बेसन (1kg x 20)", "peti", 2, 4, 1780.0, "kg", 98.0, "Rajasthan Agro Wholesale"),
    ("SKU-SURF", "Surf Excel Easy Wash", "सर्फ एक्सेल", "peti", 9, 4, 1320.0, "kg", 125.0, "Udaipur HUL Stockist"),
    ("SKU-LIFEBUOY", "Lifebuoy Soap (4-Pack)", "लाइफबॉय साबुन", "peti", 6, 3, 1140.0, "pack", 110.0, "Udaipur HUL Stockist"),
    ("SKU-COLGATE", "Colgate Strong Teeth", "कोलगेट टूथपेस्ट", "box", 10, 4, 880.0, "tube", 55.0, "Mewar FMCG Distributors, Udaipur"),
    ("SKU-GHEE", "Amul Pure Ghee (1L)", "अमूल घी", "tin", 3, 4, 610.0, "litre", 650.0, "Saras Dairy & Foods, Udaipur"),
    ("SKU-RICE", "India Gate Basmati Rice", "बासमती चावल (25kg)", "bag", 5, 3, 2450.0, "kg", 115.0, "Rajasthan Agro Wholesale"),
    ("SKU-MIRCHI", "MDH Deggi Mirch", "एमडीएच मिर्च", "box", 8, 3, 740.0, "box", 85.0, "Mewar FMCG Distributors, Udaipur"),
]


def use_firestore(db_path: str | None = None) -> bool:
    """Use Cloud Firestore when USE_FIRESTORE=true and no explicit SQLite db_path is passed."""
    return db_path is None and os.getenv("USE_FIRESTORE", "false").lower() == "true"


def get_db_path(db_path: str | None = None) -> str:
    return db_path or os.getenv("DB_PATH", DEFAULT_DB_PATH)


def _ensure_tables(conn: sqlite3.Connection) -> None:
    """Create tables if missing and seed SKU catalog if empty."""
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS khata_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT NOT NULL,
            entry_type TEXT NOT NULL CHECK(entry_type IN ('udhaar', 'cash', 'payment_received')),
            amount_inr REAL NOT NULL,
            items_summary TEXT NOT NULL,
            unit_details TEXT DEFAULT '',
            is_corrected INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS whatsapp_receipts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ledger_id INTEGER,
            customer_name TEXT NOT NULL,
            phone_masked TEXT NOT NULL,
            message_text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'SENT',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS inventory_skus (
            sku_code TEXT PRIMARY KEY,
            name_en TEXT NOT NULL,
            name_hi TEXT NOT NULL,
            unit TEXT NOT NULL,
            current_stock INTEGER NOT NULL,
            reorder_threshold INTEGER NOT NULL,
            unit_cost_inr REAL NOT NULL,
            retail_unit_label TEXT NOT NULL DEFAULT 'unit',
            retail_price_inr REAL NOT NULL DEFAULT 0.0,
            distributor_name TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS erp_purchase_orders (
            po_id TEXT PRIMARY KEY,
            sku_code TEXT NOT NULL,
            sku_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            total_cost_inr REAL NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('PENDING_APPROVAL', 'QUEUED_TO_ERP', 'CANCELLED')),
            erp_payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL CHECK(role IN ('user', 'agent')),
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS nbfc_credit_profile (
            store_id TEXT PRIMARY KEY,
            store_name TEXT NOT NULL,
            monthly_verified_cashflow_inr REAL NOT NULL,
            udhaar_recovery_rate REAL NOT NULL,
            eligibility_score INTEGER NOT NULL,
            max_loan_limit_inr REAL NOT NULL,
            interest_tier TEXT NOT NULL,
            citations_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )

    count = cur.execute("SELECT COUNT(*) FROM inventory_skus").fetchone()[0]
    if count == 0:
        _seed_data(conn)


@contextmanager
def get_conn(db_path: str | None = None) -> Generator[sqlite3.Connection, None, None]:
    """Yield a SQLite connection with Row factory enabled and schema ensured."""
    conn = sqlite3.connect(get_db_path(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_tables(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: str | None = None, force_reset: bool = False) -> None:
    """Create tables/collections if missing and reset data if force_reset is True."""
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.init_firestore(SEED_SKUS, now_ist_iso(), force_reset=force_reset)
        return

    path = get_db_path(db_path)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        if force_reset:
            conn.executescript(
                """
                DROP TABLE IF EXISTS chat_history;
                DROP TABLE IF EXISTS whatsapp_receipts;
                DROP TABLE IF EXISTS khata_ledger;
                DROP TABLE IF EXISTS erp_purchase_orders;
                DROP TABLE IF EXISTS inventory_skus;
                DROP TABLE IF EXISTS nbfc_credit_profile;
                """
            )
        _ensure_tables(conn)
        conn.commit()
    finally:
        conn.close()


def _seed_data(conn: sqlite3.Connection) -> None:
    """Seed 15 realistic kirana inventory SKUs and initial store credit shell."""
    conn.executemany(
        """
        INSERT INTO inventory_skus (
            sku_code, name_en, name_hi, unit, current_stock, reorder_threshold,
            unit_cost_inr, retail_unit_label, retail_price_inr, distributor_name
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        SEED_SKUS,
    )

    initial_citations = [
        "Waiting for live counter transactions to compute NBFC underwriting score.",
    ]
    conn.execute(
        """
        INSERT INTO nbfc_credit_profile (
            store_id, store_name, monthly_verified_cashflow_inr, udhaar_recovery_rate,
            eligibility_score, max_loan_limit_inr, interest_tier, citations_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "SHARMA-KIRANA-UDR-01",
            "Sharma Kirana Store, Udaipur",
            0.0,
            0.0,
            0,
            0.0,
            "Pending Evaluation",
            json.dumps(initial_citations, ensure_ascii=False),
            now_ist_iso(),
        ),
    )


def save_chat_message(role: str, text: str, db_path: str | None = None) -> None:
    """Persist a user or agent transcript turn to chat_history."""
    clean = text.strip()
    if not clean or role not in ("user", "agent"):
        return
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.save_chat_message(role, clean, now_ist_iso())
        return
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO chat_history (role, text, created_at) VALUES (?, ?, ?)",
            (role, clean, now_ist_iso()),
        )


def list_ledger_rows(db_path: str | None = None) -> list[dict[str, Any]]:
    if use_firestore(db_path):
        from app import firestore_store

        return firestore_store.list_all_ledger()
    with get_conn(db_path) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM khata_ledger ORDER BY id DESC").fetchall()]


def insert_ledger_row(entry: dict[str, Any], db_path: str | None = None) -> int:
    if use_firestore(db_path):
        from app import firestore_store

        return firestore_store.insert_ledger_entry(entry)
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO khata_ledger (customer_name, entry_type, amount_inr, items_summary, unit_details, is_corrected, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry["customer_name"],
                entry["entry_type"],
                entry["amount_inr"],
                entry["items_summary"],
                entry.get("unit_details", ""),
                entry.get("is_corrected", 0),
                entry["created_at"],
            ),
        )
        return int(cur.lastrowid)


def update_ledger_row(ledger_id: int, fields: dict[str, Any], db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.update_ledger_entry(ledger_id, fields)
        return
    with get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE khata_ledger
            SET customer_name = ?, entry_type = ?, amount_inr = ?, items_summary = ?, is_corrected = ?
            WHERE id = ?
            """,
            (
                fields["customer_name"],
                fields["entry_type"],
                fields["amount_inr"],
                fields["items_summary"],
                fields.get("is_corrected", 1),
                ledger_id,
            ),
        )


def insert_receipt_row(receipt: dict[str, Any], db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.insert_whatsapp_receipt(receipt)
        return
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO whatsapp_receipts (ledger_id, customer_name, phone_masked, message_text, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                receipt["ledger_id"],
                receipt["customer_name"],
                receipt["phone_masked"],
                receipt["message_text"],
                receipt.get("status", "SENT"),
                receipt["created_at"],
            ),
        )


def list_sku_rows(db_path: str | None = None) -> list[dict[str, Any]]:
    if use_firestore(db_path):
        from app import firestore_store

        return firestore_store.list_all_skus()
    with get_conn(db_path) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM inventory_skus ORDER BY current_stock ASC").fetchall()]


def set_sku_stock(sku_code: str, new_stock: int, db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.update_sku_stock(sku_code, new_stock)
        return
    with get_conn(db_path) as conn:
        conn.execute("UPDATE inventory_skus SET current_stock = ? WHERE sku_code = ?", (new_stock, sku_code))


def upsert_sku_row(sku: dict[str, Any], db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.upsert_sku(sku)
        return
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO inventory_skus (
                sku_code, name_en, name_hi, unit, current_stock, reorder_threshold,
                unit_cost_inr, retail_unit_label, retail_price_inr, distributor_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sku["sku_code"],
                sku["name_en"],
                sku["name_hi"],
                sku["unit"],
                sku["current_stock"],
                sku["reorder_threshold"],
                sku["unit_cost_inr"],
                sku["retail_unit_label"],
                sku["retail_price_inr"],
                sku["distributor_name"],
            ),
        )


def list_po_rows(db_path: str | None = None) -> list[dict[str, Any]]:
    if use_firestore(db_path):
        from app import firestore_store

        return firestore_store.list_all_pos()
    with get_conn(db_path) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM erp_purchase_orders ORDER BY created_at DESC").fetchall()]


def insert_po_row(po: dict[str, Any], db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.insert_po(po)
        return
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO erp_purchase_orders (po_id, sku_code, sku_name, quantity, total_cost_inr, status, erp_payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                po["po_id"],
                po["sku_code"],
                po["sku_name"],
                po["quantity"],
                po["total_cost_inr"],
                po["status"],
                po["erp_payload_json"],
                po["created_at"],
                po["updated_at"],
            ),
        )


def update_po_row(po_id: str, status: str, payload_json: str, updated_at: str, db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.update_po(po_id, {"status": status, "erp_payload_json": payload_json, "updated_at": updated_at})
        return
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE erp_purchase_orders SET status = ?, erp_payload_json = ?, updated_at = ? WHERE po_id = ?",
            (status, payload_json, updated_at, po_id),
        )


def save_credit_profile(fields: dict[str, Any], db_path: str | None = None) -> None:
    if use_firestore(db_path):
        from app import firestore_store

        firestore_store.update_credit_profile(fields)
        return
    with get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE nbfc_credit_profile
            SET monthly_verified_cashflow_inr = ?,
                udhaar_recovery_rate = ?,
                eligibility_score = ?,
                max_loan_limit_inr = ?,
                interest_tier = ?,
                citations_json = ?,
                updated_at = ?
            WHERE store_id = 'SHARMA-KIRANA-UDR-01'
            """,
            (
                fields["monthly_verified_cashflow_inr"],
                fields["udhaar_recovery_rate"],
                fields["eligibility_score"],
                fields["max_loan_limit_inr"],
                fields["interest_tier"],
                fields["citations_json"],
                fields["updated_at"],
            ),
        )


def fetch_full_state(db_path: str | None = None) -> dict[str, Any]:
    """Return a complete snapshot of all collections for the Control Tower UI."""
    if use_firestore(db_path):
        from concurrent.futures import ThreadPoolExecutor
        from app import firestore_store

        with ThreadPoolExecutor(max_workers=6) as pool:
            f_ledger = pool.submit(firestore_store.list_all_ledger)
            f_receipts = pool.submit(firestore_store.list_all_receipts)
            f_skus = pool.submit(firestore_store.list_all_skus)
            f_pos = pool.submit(firestore_store.list_all_pos)
            f_credit = pool.submit(firestore_store.get_credit_profile)
            f_chat = pool.submit(firestore_store.list_chat_history)

            ledger = f_ledger.result()[:50]
            receipts = f_receipts.result()[:30]
            skus = f_skus.result()
            pos = f_pos.result()
            credit = f_credit.result()
            chat_rows = f_chat.result()

        for po in pos:
            po["erp_payload"] = json.loads(po["erp_payload_json"])
        if credit and credit.get("citations_json"):
            credit["citations"] = json.loads(credit["citations_json"])

        bal_map: dict[str, float] = {}
        for r in ledger:
            name = r["customer_name"]
            amt = float(r["amount_inr"])
            if r["entry_type"] == "udhaar":
                bal_map[name] = bal_map.get(name, 0.0) + amt
            elif r["entry_type"] == "payment_received":
                bal_map[name] = bal_map.get(name, 0.0) - amt
        customer_balances = sorted(
            [{"customer_name": k, "net_udhaar": round(v, 2)} for k, v in bal_map.items()],
            key=lambda x: x["net_udhaar"],
            reverse=True,
        )
        return {
            "store_name": "Sharma Kirana Store, Udaipur",
            "khata_ledger": ledger,
            "customer_balances": customer_balances,
            "whatsapp_receipts": receipts,
            "inventory_skus": skus,
            "erp_purchase_orders": pos,
            "nbfc_credit_profile": credit,
            "chat_history": chat_rows,
        }
    with get_conn(db_path) as conn:
        ledger = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM khata_ledger ORDER BY id DESC LIMIT 50"
            ).fetchall()
        ]
        receipts = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM whatsapp_receipts ORDER BY id DESC LIMIT 30"
            ).fetchall()
        ]
        skus = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM inventory_skus ORDER BY current_stock ASC"
            ).fetchall()
        ]
        pos = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM erp_purchase_orders ORDER BY created_at DESC"
            ).fetchall()
        ]
        for po in pos:
            po["erp_payload"] = json.loads(po["erp_payload_json"])

        credit_row = conn.execute(
            "SELECT * FROM nbfc_credit_profile WHERE store_id = 'SHARMA-KIRANA-UDR-01'"
        ).fetchone()
        credit = dict(credit_row) if credit_row else {}
        if credit:
            credit["citations"] = json.loads(credit["citations_json"])

        # Compute customer net udhaar balances
        balance_rows = conn.execute(
            """
            SELECT customer_name,
                   SUM(CASE WHEN entry_type = 'udhaar' THEN amount_inr
                            WHEN entry_type = 'payment_received' THEN -amount_inr
                            ELSE 0 END) AS net_udhaar
            FROM khata_ledger
            GROUP BY customer_name
            ORDER BY net_udhaar DESC
            """
        ).fetchall()
        customer_balances = [
            {"customer_name": r["customer_name"], "net_udhaar": round(r["net_udhaar"] or 0.0, 2)}
            for r in balance_rows
        ]

        chat_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, role, text, created_at FROM chat_history ORDER BY id ASC LIMIT 100"
            ).fetchall()
        ]

        return {
            "store_name": "Sharma Kirana Store, Udaipur",
            "khata_ledger": ledger,
            "customer_balances": customer_balances,
            "whatsapp_receipts": receipts,
            "inventory_skus": skus,
            "erp_purchase_orders": pos,
            "nbfc_credit_profile": credit,
            "chat_history": chat_rows,
        }
