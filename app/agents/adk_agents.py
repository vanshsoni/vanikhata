"""Google ADK multi-agent hierarchy (Root Dispatcher + Ledger, Restock, Credit sub-agents)."""

from __future__ import annotations

import inspect
import os
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.tools import FunctionTool

from app.agents.credit_agent import evaluate_nbfc_credit
from app.agents.ledger_agent import (
    correct_last_khata_entry,
    generate_daily_summary,
    get_customer_balance,
    record_khata_entry,
)
from app.agents.prompts import SYSTEM_INSTRUCTION
from app.agents.restock_agent import (
    add_inventory_sku,
    calculate_retail_bill,
    check_inventory_and_create_po,
    get_inventory_status,
    update_inventory_stock,
)

ADK_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-2.5-flash")

ledger_agent = LlmAgent(
    name="ledger_sub_agent",
    model=ADK_MODEL,
    description="Manages digital udhaar/cash khata entries, barge-in corrections, customer balances, and daily summaries.",
    tools=[
        FunctionTool(record_khata_entry),
        FunctionTool(correct_last_khata_entry),
        FunctionTool(get_customer_balance),
        FunctionTool(generate_daily_summary),
    ],
)

restock_agent = LlmAgent(
    name="restock_sub_agent",
    model=ADK_MODEL,
    description="Manages 15-SKU store inventory, retail bill calculation, and HITL-gated FMCG distributor Purchase Orders.",
    tools=[
        FunctionTool(get_inventory_status),
        FunctionTool(add_inventory_sku),
        FunctionTool(update_inventory_stock),
        FunctionTool(check_inventory_and_create_po),
        FunctionTool(calculate_retail_bill),
    ],
)

credit_agent = LlmAgent(
    name="credit_sub_agent",
    model=ADK_MODEL,
    description="Evaluates verified kirana cashflows against NBFC micro-loan underwriting rules with policy citations.",
    tools=[
        FunctionTool(evaluate_nbfc_credit),
    ],
)

root_dispatcher_agent = LlmAgent(
    name="vanikhata_root_dispatcher",
    model=ADK_MODEL,
    description="Root voice counter dispatcher routing kirana intents to Ledger, Restock, and Credit sub-agents.",
    instruction=SYSTEM_INSTRUCTION,
    sub_agents=[ledger_agent, restock_agent, credit_agent],
)


def _build_adk_tool_map() -> dict[str, Any]:
    mapping: dict[str, Any] = {}
    for sub in root_dispatcher_agent.sub_agents:
        for tool in sub.tools:
            fn = getattr(tool, "func", None)
            if fn is not None:
                mapping[fn.__name__] = fn
    return mapping


ADK_TOOL_MAP = _build_adk_tool_map()


def dispatch_adk_tool(name: str, args: dict[str, Any], session_id: str = "default") -> dict[str, Any]:
    """Execute a tool registered on the ADK sub-agent hierarchy in-process (zero extra latency)."""
    fn = ADK_TOOL_MAP.get(name)
    if fn is None:
        return {"error": f"Unknown ADK tool: {name}"}

    call_args = dict(args or {})
    if name == "calculate_retail_bill" and "items_text" in call_args:
        call_args["items"] = call_args.pop("items_text")

    sig = inspect.signature(fn)
    filtered = {k: v for k, v in call_args.items() if k in sig.parameters}
    if "session_id" in sig.parameters:
        filtered["session_id"] = session_id
    return fn(**filtered)
