"""FastAPI server and Gemini Multimodal Live API WebSocket bridge for VaniKhata."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel

from app.agents.credit_agent import evaluate_nbfc_credit
from app.agents.ledger_agent import (
    correct_last_khata_entry,
    generate_daily_summary,
    get_customer_balance,
    record_khata_entry,
    resolve_hitl_khata,
)
from app.agents.prompts import SYSTEM_INSTRUCTION
from app.agents.restock_agent import (
    add_inventory_sku,
    calculate_retail_bill,
    check_inventory_and_create_po,
    get_inventory_status,
    resolve_hitl_po,
    update_inventory_stock,
)
from app.db import fetch_full_state, init_db, save_chat_message
from app.telemetry import TurnTelemetry

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("vanikhata")

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="VaniKhata (वाणी-खाता)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class HitlDecisionRequest(BaseModel):
    decision: str


class HitlBatchItem(BaseModel):
    po_id: str
    decision: str


class HitlBatchRequest(BaseModel):
    items: list[HitlBatchItem]


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/state")
async def get_state() -> JSONResponse:
    state = fetch_full_state()
    state["daily_summary"] = generate_daily_summary()
    return JSONResponse(state)


@app.post("/api/hitl/{po_id}")
async def hitl_action(po_id: str, body: HitlDecisionRequest) -> JSONResponse:
    if po_id.upper().startswith("KH-"):
        result = resolve_hitl_khata(decision=body.decision, hitl_id=po_id)
    else:
        result = resolve_hitl_po(decision=body.decision, po_id=po_id)
    label = result.get("sku_name") or result.get("customer_name") or po_id
    amt = result.get("total_cost_inr") or result.get("amount_inr") or 0
    action_word = "Confirmed" if result.get("status") in ("QUEUED_TO_ERP", "RECORDED") else "Cancelled"
    audit_text = f"✓ Manual HITL {action_word} by User: {label} (₹{amt:,.0f})"
    save_chat_message("agent", audit_text)
    state = fetch_full_state()
    state["daily_summary"] = generate_daily_summary()
    return JSONResponse({"result": result, "audit_text": audit_text, "state": state})


@app.post("/api/hitl-batch")
async def hitl_batch_action(body: HitlBatchRequest) -> JSONResponse:
    results = []
    confirmed_labels = []
    cancelled_labels = []
    for item in body.items:
        if item.po_id.upper().startswith("KH-"):
            res = resolve_hitl_khata(decision=item.decision, hitl_id=item.po_id)
        else:
            res = resolve_hitl_po(decision=item.decision, po_id=item.po_id)
        results.append(res)
        label = res.get("sku_name") or res.get("customer_name") or item.po_id
        amt = res.get("total_cost_inr") or res.get("amount_inr") or 0
        if res.get("status") in ("QUEUED_TO_ERP", "RECORDED"):
            confirmed_labels.append(f"{label} (₹{amt:,.0f})")
        elif res.get("status") == "CANCELLED":
            cancelled_labels.append(f"{label} (₹{amt:,.0f})")

    parts = []
    if confirmed_labels:
        parts.append(f"✓ Confirmed by User: {', '.join(confirmed_labels)}")
    if cancelled_labels:
        parts.append(f"✕ Cancelled by User: {', '.join(cancelled_labels)}")
    audit_text = " | ".join(parts) if parts else "Manual HITL resolved by User"
    save_chat_message("agent", audit_text)

    state = fetch_full_state()
    state["daily_summary"] = generate_daily_summary()
    return JSONResponse({"results": results, "audit_text": audit_text, "state": state})


@app.post("/api/reset-demo")
async def reset_demo() -> JSONResponse:
    init_db(force_reset=True)
    state = fetch_full_state()
    state["daily_summary"] = generate_daily_summary()
    return JSONResponse({"status": "RESET_OK", "state": state})


def _build_tool_declarations() -> list[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="record_khata_entry",
            description="Record a customer udhaar (credit), cash sale, or payment_received in the kirana khata ledger and send a WhatsApp receipt.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "customer_name": types.Schema(type=types.Type.STRING, description="Customer name, e.g., Ramesh, Suresh, Yash"),
                    "entry_type": types.Schema(type=types.Type.STRING, description="One of: udhaar, cash, payment_received"),
                    "amount_inr": types.Schema(type=types.Type.NUMBER, description="Amount in Indian Rupees (omit if not yet stated)"),
                    "items_summary": types.Schema(type=types.Type.STRING, description="Items purchased or payment note, e.g., '1 peti Tata Tea Gold'"),
                    "unit_details": types.Schema(type=types.Type.STRING, description="Optional unit breakdown, e.g., '5 kilo' or '1 pao'"),
                    "confirm_new_customer": types.Schema(type=types.Type.BOOLEAN, description="Set true only if user explicitly confirms creating a new customer when a similar spelling exists"),
                },
                required=[],
            ),
        ),
        types.FunctionDeclaration(
            name="correct_last_khata_entry",
            description="Correct the most recent ledger entry when the shopkeeper interrupts or corrects a name, amount, or item.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "new_customer_name": types.Schema(type=types.Type.STRING, description="Corrected customer name"),
                    "new_amount_inr": types.Schema(type=types.Type.NUMBER, description="Corrected amount in INR"),
                    "new_items_summary": types.Schema(type=types.Type.STRING, description="Corrected items summary"),
                    "new_entry_type": types.Schema(type=types.Type.STRING, description="Corrected entry type: udhaar, cash, or payment_received"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_customer_balance",
            description="Get the current net udhaar balance owed by a customer.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "customer_name": types.Schema(type=types.Type.STRING, description="Customer name"),
                },
                required=["customer_name"],
            ),
        ),
        types.FunctionDeclaration(
            name="generate_daily_summary",
            description="Generate today's kirana shop daily summary card for WhatsApp.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="calculate_retail_bill",
            description="Calculate how much to charge a customer for kirana items using retail prices and Indian units (kilo, pao, packet, peti).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "items_text": types.Schema(
                        type=types.Type.STRING,
                        description="Comma-separated items with quantities and units, e.g. '2 kilo Chini, 3 kilo Chai Patti, 1 pao Toor Dal'",
                    ),
                },
                required=["items_text"],
            ),
        ),
        types.FunctionDeclaration(
            name="get_inventory_status",
            description="Read-only check of current store inventory: pass sku_query to check a specific item (e.g., 'Fortune Besan'), or omit sku_query to list all low-stock items. NEVER places an order.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "sku_query": types.Schema(type=types.Type.STRING, description="Optional product name; omit to list all low-stock items"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="add_inventory_sku",
            description="Add a brand-new item to the store inventory. Can be called across multiple turns if wholesale or retail price is still missing.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="New product name, e.g., 'Britannia Marie'"),
                    "current_stock": types.Schema(type=types.Type.INTEGER, description="Initial stock quantity"),
                    "unit": types.Schema(type=types.Type.STRING, description="Wholesale unit, e.g., 'peti', 'box', 'bag'"),
                    "wholesale_price_inr": types.Schema(type=types.Type.NUMBER, description="Wholesale cost per unit in INR"),
                    "retail_price_inr": types.Schema(type=types.Type.NUMBER, description="Retail selling price per packet/kg in INR"),
                    "retail_unit_label": types.Schema(type=types.Type.STRING, description="Retail unit, e.g., 'packet', 'kg', 'litre'"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="update_inventory_stock",
            description="Update the current stock count of an FMCG SKU when the shopkeeper states how much stock is currently available.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "sku_query": types.Schema(type=types.Type.STRING, description="Product name in English or Hindi, e.g., 'Parle-G', 'Chini'"),
                    "new_stock": types.Schema(type=types.Type.INTEGER, description="Current available stock quantity"),
                },
                required=["sku_query", "new_stock"],
            ),
        ),
        types.FunctionDeclaration(
            name="check_inventory_and_create_po",
            description="ONLY call when the shopkeeper explicitly asks to ORDER or RESTOCK inventory from a distributor. Orders > ₹2,000 or healthy-stock orders pause in PENDING_APPROVAL for manual screen confirmation.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "sku_query": types.Schema(type=types.Type.STRING, description="Product name in English or Hindi, e.g., 'Parle-G', 'Chini', 'Sarson Tel'"),
                    "quantity": types.Schema(type=types.Type.INTEGER, description="Number of units/petis/boris to order"),
                },
                required=["sku_query", "quantity"],
            ),
        ),
        types.FunctionDeclaration(
            name="evaluate_nbfc_credit",
            description="Evaluate Sharma Kirana Store's verified cashflows against NBFC micro-loan underwriting policy with citations.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
    ]


def _execute_tool(name: str, args: dict[str, Any], session_id: str = "default") -> dict[str, Any]:
    if name == "record_khata_entry":
        raw_amt = args.get("amount_inr")
        return record_khata_entry(
            customer_name=args.get("customer_name"),
            entry_type=args.get("entry_type"),
            amount_inr=float(raw_amt) if raw_amt is not None else None,
            items_summary=args.get("items_summary"),
            unit_details=args.get("unit_details", ""),
            confirm_new_customer=bool(args.get("confirm_new_customer", False)),
            session_id=session_id,
        )
    if name == "resolve_hitl_khata":
        return resolve_hitl_khata(
            decision=args.get("decision", "cancel"),
            hitl_id=args.get("hitl_id"),
        )
    if name == "correct_last_khata_entry":
        return correct_last_khata_entry(
            new_customer_name=args.get("new_customer_name"),
            new_amount_inr=args.get("new_amount_inr"),
            new_items_summary=args.get("new_items_summary"),
            new_entry_type=args.get("new_entry_type"),
        )
    if name == "get_customer_balance":
        return get_customer_balance(customer_name=args.get("customer_name", ""))
    if name == "generate_daily_summary":
        return generate_daily_summary()
    if name == "get_inventory_status":
        return get_inventory_status(sku_query=args.get("sku_query"))
    if name == "calculate_retail_bill":
        return calculate_retail_bill(items=args.get("items_text") or args.get("items", []))
    if name == "add_inventory_sku":
        raw_w = args.get("wholesale_price_inr")
        raw_r = args.get("retail_price_inr")
        raw_s = args.get("current_stock")
        return add_inventory_sku(
            name=args.get("name"),
            current_stock=int(raw_s) if raw_s is not None else None,
            unit=args.get("unit"),
            wholesale_price_inr=float(raw_w) if raw_w is not None else None,
            retail_price_inr=float(raw_r) if raw_r is not None else None,
            retail_unit_label=args.get("retail_unit_label"),
            session_id=session_id,
        )
    if name == "update_inventory_stock":
        return update_inventory_stock(
            sku_query=args.get("sku_query", ""),
            new_stock=int(args.get("new_stock", 0)),
        )
    if name == "check_inventory_and_create_po":
        return check_inventory_and_create_po(
            sku_query=args.get("sku_query", ""),
            quantity=int(args.get("quantity", 1)),
        )
    if name == "resolve_hitl_po":
        return resolve_hitl_po(
            decision=args.get("decision", "cancel"),
            po_id=args.get("po_id"),
        )
    if name == "evaluate_nbfc_credit":
        return evaluate_nbfc_credit()
    return {"error": f"Unknown tool: {name}"}


def _create_genai_client() -> tuple[genai.Client, str]:
    use_vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
    if use_vertex:
        project = os.getenv("GOOGLE_CLOUD_PROJECT", "")
        location = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
        model = os.getenv("GEMINI_LIVE_MODEL", "gemini-live-2.5-flash-native-audio")
        client = genai.Client(vertexai=True, project=project, location=location)
        return client, model

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Add it to your .env file.")
    model = os.getenv("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-preview-12-2025")
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1alpha"})
    return client, model


@app.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket) -> None:
    await websocket.accept()
    telemetry = TurnTelemetry()

    try:
        client, model = _create_genai_client()
    except RuntimeError as exc:
        await websocket.send_json({"type": "error", "message": str(exc)})
        await websocket.close()
        return

    session_id = str(id(websocket))
    recent_state = fetch_full_state()
    recent_chat = recent_state.get("chat_history", [])[-8:]
    history_context = ""
    if recent_chat:
        lines = [f"{m['role'].upper()}: {m['text']}" for m in recent_chat]
        history_context = "\n\nRECENT SESSION CONTEXT:\n" + "\n".join(lines)

    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Puck")
            )
        ),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                silence_duration_ms=600,
                prefix_padding_ms=200,
            )
        ),
        system_instruction=types.Content(parts=[types.Part.from_text(text=SYSTEM_INSTRUCTION + history_context)]),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=_build_tool_declarations())],
    )

    try:
        async with client.aio.live.connect(model=model, config=config) as session:
            await websocket.send_json({"type": "connected", "model": model})
            tx_buffers = {"user": "", "agent": ""}
            recent_tool_calls: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
            turn_state = {"seq": 0}
            hitl_created_at_turn: dict[str, int] = {}

            def flush_tx(role: str) -> None:
                if tx_buffers[role].strip():
                    save_chat_message(role, tx_buffers[role])
                    tx_buffers[role] = ""

            async def upstream_loop() -> None:
                while True:
                    msg = await websocket.receive()
                    if msg["type"] == "websocket.disconnect":
                        break

                    if "bytes" in msg and msg["bytes"] is not None:
                        await session.send_realtime_input(
                            media=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000")
                        )
                    elif "text" in msg and msg["text"] is not None:
                        payload = json.loads(msg["text"])
                        msg_type = payload.get("type")
                        if msg_type == "end_of_speech":
                            telemetry.mark_user_turn_end()
                        elif msg_type == "text":
                            telemetry.mark_user_turn_end()
                            txt = payload.get("text", "")
                            turn_state["seq"] += 1
                            save_chat_message("user", txt)
                            await session.send_realtime_input(text=txt)
                        elif msg_type == "hitl_resolved":
                            decision = payload.get("decision", "confirm")
                            po_id = payload.get("po_id", "")
                            await session.send_realtime_input(
                                text=f"[System Note: Shopkeeper tapped '{decision}' on screen for Purchase Order {po_id}. Acknowledge briefly in Hinglish.]"
                            )

            async def downstream_loop() -> None:
                while True:
                    async for response in session.receive():
                        server_content = getattr(response, "server_content", None)
                        if server_content:
                            if getattr(server_content, "interrupted", False):
                                logger.info("Barge-in / interrupted signal received")
                                flush_tx("agent")
                                await websocket.send_json({"type": "interrupted"})

                            in_tx = getattr(server_content, "input_transcription", None)
                            if in_tx and getattr(in_tx, "text", None):
                                if not tx_buffers["user"]:
                                    turn_state["seq"] += 1
                                telemetry.mark_user_turn_end()
                                tx_buffers["user"] += in_tx.text
                                await websocket.send_json(
                                    {"type": "transcript", "role": "user", "text": in_tx.text}
                                )
                                await websocket.send_json({"type": "thinking"})

                            out_tx = getattr(server_content, "output_transcription", None)
                            if out_tx and getattr(out_tx, "text", None):
                                flush_tx("user")
                                tx_buffers["agent"] += out_tx.text
                                await websocket.send_json(
                                    {"type": "transcript", "role": "agent", "text": out_tx.text}
                                )

                            model_turn = getattr(server_content, "model_turn", None)
                            if model_turn and getattr(model_turn, "parts", None):
                                for part in model_turn.parts:
                                    inline = getattr(part, "inline_data", None)
                                    if inline and getattr(inline, "data", None):
                                        latency = telemetry.measure_first_response()
                                        if latency is not None:
                                            logger.info("First audio byte sent (%d bytes, %d ms)", len(inline.data), latency)
                                            await websocket.send_json(
                                                {"type": "latency", "latency_ms": latency}
                                            )
                                        await websocket.send_bytes(inline.data)

                            if getattr(server_content, "turn_complete", False):
                                flush_tx("user")
                                flush_tx("agent")
                                usage = getattr(response, "usage_metadata", None)
                                snap = telemetry.record_usage(usage)
                                await websocket.send_json({"type": "telemetry", "telemetry": snap})

                        tool_call = getattr(response, "tool_call", None)
                        if tool_call and getattr(tool_call, "function_calls", None):
                            flush_tx("user")
                            latency = telemetry.measure_first_response()
                            if latency is not None:
                                await websocket.send_json({"type": "latency", "latency_ms": latency})

                            fn_responses: list[types.FunctionResponse] = []
                            hitl_items: list[dict[str, Any]] = []
                            for fc in tool_call.function_calls:
                                fn_name = fc.name
                                fn_args = dict(fc.args) if fc.args else {}
                                cache_key = (fn_name, json.dumps(fn_args, sort_keys=True, ensure_ascii=False))
                                now_mono = time.monotonic()
                                cached = recent_tool_calls.get(cache_key)

                                if cached and (now_mono - cached[0]) <= 12.0:
                                    logger.info("Skipping duplicate tool call within 12s: %s(%s)", fn_name, fn_args)
                                    result = cached[1]
                                    is_dup_call = True
                                elif fn_name in ("resolve_hitl_po", "resolve_hitl_khata") and hitl_created_at_turn.get("latest", -1) >= turn_state["seq"]:
                                    logger.info("Blocked same-turn auto-confirm for %s", fn_name)
                                    result = {
                                        "status": "AWAITING_USER_CONFIRMATION",
                                        "message": "Do NOT confirm yet. Wait for the shopkeeper to speak 'confirm' or tap the button on screen.",
                                    }
                                    is_dup_call = True
                                else:
                                    logger.info("Tool call: %s(%s)", fn_name, fn_args)
                                    result = _execute_tool(fn_name, fn_args, session_id=session_id)
                                    recent_tool_calls[cache_key] = (now_mono, result)
                                    is_dup_call = False
                                    if result.get("requires_hitl_confirmation"):
                                        hitl_created_at_turn["latest"] = turn_state["seq"]

                                fn_responses.append(
                                    types.FunctionResponse(
                                        id=fc.id,
                                        name=fn_name,
                                        response={"result": result},
                                    )
                                )

                                if not is_dup_call:
                                    if result.get("requires_hitl_confirmation"):
                                        hitl_items.append(result)
                                    if fn_name in ("resolve_hitl_po", "resolve_hitl_khata"):
                                        await websocket.send_json({"type": "hitl_closed", "po_id": result.get("po_id")})
                                    if fn_name == "generate_daily_summary":
                                        await websocket.send_json({"type": "daily_summary", "summary": result})

                            if hitl_items:
                                await websocket.send_json(
                                    {"type": "hitl_prompt", "po": hitl_items[0], "items": hitl_items}
                                )

                            await session.send_tool_response(function_responses=fn_responses)

                            state = fetch_full_state()
                            state["daily_summary"] = generate_daily_summary()
                            snap = telemetry.record_usage(None)
                            await websocket.send_json(
                                {
                                    "type": "state_update",
                                    "state": state,
                                    "telemetry": snap,
                                }
                            )

            upstream_task = asyncio.create_task(upstream_loop())
            downstream_task = asyncio.create_task(downstream_loop())
            done, pending = await asyncio.wait(
                [upstream_task, downstream_task],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()

    except WebSocketDisconnect:
        logger.info("Client disconnected from /ws/voice")
    except Exception as exc:
        logger.exception("Live API session error")
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            pass
