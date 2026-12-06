"""Google Cloud Model Armor inline prompt-injection and safety screening."""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("vanikhata.security")

_ARMOR_CLIENT: Any = None


def _get_armor_client(location: str) -> Any:
    global _ARMOR_CLIENT
    if _ARMOR_CLIENT is None:
        from google.cloud import modelarmor_v1

        _ARMOR_CLIENT = modelarmor_v1.ModelArmorClient(
            transport="rest",
            client_options={"api_endpoint": f"modelarmor.{location}.rep.googleapis.com"},
        )
    return _ARMOR_CLIENT


def screen_user_input(text: str) -> dict[str, Any]:
    """Screen user text/transcript with Google Cloud Model Armor when MODEL_ARMOR_TEMPLATE is configured."""
    template = os.getenv("MODEL_ARMOR_TEMPLATE", "").strip()
    clean = (text or "").strip()
    if not template or not clean:
        return {"allowed": True, "mode": "passthrough"}

    try:
        from google.cloud import modelarmor_v1

        parts = template.split("/")
        location = parts[3] if len(parts) >= 4 and parts[2] == "locations" else os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
        client = _get_armor_client(location)
        req = modelarmor_v1.SanitizeUserPromptRequest(
            name=template,
            user_prompt_data=modelarmor_v1.DataItem(text=clean),
        )
        resp = client.sanitize_user_prompt(request=req)
        match_state = resp.sanitization_result.filter_match_state
        if match_state == modelarmor_v1.FilterMatchState.MATCH_FOUND:
            logger.warning("Model Armor blocked prompt: %s", clean[:120])
            return {
                "allowed": False,
                "mode": "model_armor",
                "reason": "Blocked by Google Cloud Model Armor: potential prompt injection or unsafe input detected.",
            }
        return {"allowed": True, "mode": "model_armor"}
    except Exception as exc:
        logger.warning("Model Armor check skipped due to error: %s", exc)
        return {"allowed": True, "mode": "fallback_error"}
