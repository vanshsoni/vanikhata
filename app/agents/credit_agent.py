"""Credit Sub-Agent (Grounded RAG): evaluates kirana cashflows against NBFC micro-loan underwriting rules."""

from __future__ import annotations

import json
from typing import Any

from app.db import get_conn, now_ist_iso

NBFC_POLICY_RULES = [
    {
        "id": "Policy §1.1",
        "title": "Minimum Verified Cashflow",
        "rule": "30-day verified kirana cashflow must be >= ₹30,000 for micro-credit eligibility.",
    },
    {
        "id": "Policy §2.1",
        "title": "Tier-A Working Capital Multiplier",
        "rule": "Verified monthly cashflow >= ₹45,000 qualifies for 1.5x working capital limit (up to ₹1,50,000).",
    },
    {
        "id": "Policy §3.2",
        "title": "Udhaar Recovery Discipline",
        "rule": "Customer udhaar recovery ratio >= 75% unlocks preferential 14.0% p.a. interest tier (else 17.5% p.a.).",
    },
    {
        "id": "Policy §4.1",
        "title": "Digital ERP Restock Discipline",
        "rule": "At least 1 verified FMCG Distributor ERP order adds +10 underwriting score points.",
    },
]


def evaluate_nbfc_credit(db_path: str | None = None) -> dict[str, Any]:
    """Compute live NBFC working-capital eligibility strictly from actual DB transactions (no fake baseline)."""
    with get_conn(db_path) as conn:
        ledger_totals = conn.execute(
            """
            SELECT
                COUNT(*) AS tx_count,
                COALESCE(SUM(CASE WHEN entry_type = 'cash' THEN amount_inr ELSE 0 END), 0) AS cash_total,
                COALESCE(SUM(CASE WHEN entry_type = 'payment_received' THEN amount_inr ELSE 0 END), 0) AS recovered_total,
                COALESCE(SUM(CASE WHEN entry_type = 'udhaar' THEN amount_inr ELSE 0 END), 0) AS udhaar_total
            FROM khata_ledger
            """
        ).fetchone()

        queued_orders = conn.execute(
            "SELECT COUNT(*) AS cnt FROM erp_purchase_orders WHERE status = 'QUEUED_TO_ERP'"
        ).fetchone()["cnt"]

        tx_count = int(ledger_totals["tx_count"])
        ts = now_ist_iso()

        if tx_count == 0:
            citations = [
                "Policy §1.1: No verified khata or cashflow transactions recorded yet. Record sales/repayments to unlock NBFC micro-credit."
            ]
            conn.execute(
                """
                UPDATE nbfc_credit_profile
                SET monthly_verified_cashflow_inr = 0.0,
                    udhaar_recovery_rate = 0.0,
                    eligibility_score = 0,
                    max_loan_limit_inr = 0.0,
                    interest_tier = 'Not Eligible Yet',
                    citations_json = ?,
                    updated_at = ?
                WHERE store_id = 'SHARMA-KIRANA-UDR-01'
                """,
                (json.dumps(citations, ensure_ascii=False), ts),
            )
            return {
                "status": "INSUFFICIENT_DATA",
                "store_name": "Sharma Kirana Store, Udaipur",
                "eligibility_score": 0,
                "monthly_verified_cashflow_inr": 0.0,
                "udhaar_recovery_rate_pct": 0.0,
                "max_loan_limit_inr": 0.0,
                "interest_tier": "Not Eligible Yet",
                "citations": citations,
                "message": "Abhi khate mein koi transaction nahi hai. Pehle kuch sales aur udhaar wasooli record karein.",
            }

        cash_total = float(ledger_totals["cash_total"])
        recovered_total = float(ledger_totals["recovered_total"])
        udhaar_total = float(ledger_totals["udhaar_total"])

        monthly_verified_cashflow = round(cash_total + recovered_total, 2)
        if udhaar_total > 0:
            recovery_rate = round(min(1.0, recovered_total / udhaar_total), 2)
        else:
            recovery_rate = 1.0 if monthly_verified_cashflow > 0 else 0.0

        score = 20
        citations: list[str] = []

        if monthly_verified_cashflow >= 30000:
            score += 35
            citations.append(
                f"Policy §1.1: Verified cashflow ₹{monthly_verified_cashflow:,.0f} meets the ₹30,000 minimum threshold."
            )
        else:
            citations.append(
                f"Policy §1.1: Verified cashflow ₹{monthly_verified_cashflow:,.0f} is below ₹30,000 minimum — record more cash/repayments to qualify."
            )

        if monthly_verified_cashflow >= 45000:
            score += 20
            max_limit = min(150000.0, round(monthly_verified_cashflow * 1.5, -2))
            citations.append(
                f"Policy §2.1: Cashflow >= ₹45,000 qualifies for Tier-A 1.5x Working Capital Limit (₹{max_limit:,.0f})."
            )
        elif monthly_verified_cashflow >= 30000:
            score += 10
            max_limit = round(monthly_verified_cashflow * 1.0, -2)
            citations.append(
                f"Policy §2.1: Cashflow ₹{monthly_verified_cashflow:,.0f} qualifies for 1.0x Starter Working Capital Limit (₹{max_limit:,.0f})."
            )
        else:
            max_limit = 0.0

        if recovery_rate >= 0.75:
            score += 15
            interest_tier = "Tier-A (14.0% p.a.)" if max_limit > 0 else "Below Cashflow Threshold"
            citations.append(
                f"Policy §3.2: Udhaar recovery discipline {recovery_rate * 100:.0f}% (>= 75% benchmark) qualifies for 14.0% p.a. preferential rate."
            )
        else:
            interest_tier = "Tier-B (17.5% p.a.)" if max_limit > 0 else "Below Cashflow Threshold"
            citations.append(
                f"Policy §3.2: Udhaar recovery {recovery_rate * 100:.0f}% (< 75% benchmark) maps to 17.5% p.a. standard rate."
            )

        if queued_orders >= 1:
            score = min(98, score + 10)
            citations.append(
                f"Policy §4.1: {queued_orders} verified Distributor ERP order(s) active — +10 underwriting discipline bonus."
            )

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
                monthly_verified_cashflow,
                recovery_rate,
                score,
                max_limit,
                interest_tier,
                json.dumps(citations, ensure_ascii=False),
                ts,
            ),
        )

    return {
        "status": "ELIGIBLE" if max_limit > 0 else "BELOW_THRESHOLD",
        "store_name": "Sharma Kirana Store, Udaipur",
        "eligibility_score": score,
        "monthly_verified_cashflow_inr": monthly_verified_cashflow,
        "udhaar_recovery_rate_pct": round(recovery_rate * 100, 1),
        "max_loan_limit_inr": max_limit,
        "interest_tier": interest_tier,
        "citations": citations,
    }
