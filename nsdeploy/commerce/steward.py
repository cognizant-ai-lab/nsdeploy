"""Butterpink's private nsFlow commerce tool and process-local chat authority."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
import time
import urllib.error
from dataclasses import dataclass
from datetime import date
from datetime import timedelta
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set

from neuro_san.interfaces.coded_tool import CodedTool

from nsdeploy.commerce.service import API
from nsdeploy.commerce.service import KEY_HEADER
from nsdeploy.commerce.service import STEWARD
from nsdeploy.commerce.service import credential_path
from nsdeploy.commerce.service import origin
from nsdeploy.commerce.service import post_json

HANDLE: str = "nsdeploy_butterpink_commerce_binding"
# Keys neuro-san puts into every coded-tool call. They are framework plumbing rather
# than arguments the model supplied, and the set grows with the framework:
# "activation_capsule" arrived in neuro-san 0.7.23. Each one has to be dropped before
# the argument check below, which refuses any key the operation does not name.
FRAMEWORK_ARGS: Set[str] = {"origin", "origin_str", "progress_reporter", "reservationist",
                            "activation_capsule"}
TURN: str = "nsdeploy_butterpink_commerce_turn"
_bindings: Dict[str, Dict[str, Any]] = {}
_lock: threading.RLock = threading.RLock()


@dataclass
class PrivateTurn:
    """Created by private middleware, never accepted from JSON/model arguments."""
    nonce: str
    confirmed_offer: str | None = None
    result: dict | None = None


def binding_for(sly_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Return the live private binding for a chat, pruning expired bindings.

    :param sly_data: The chat's private sly_data.
    :return: The binding, or None when the chat has no live binding.
    """
    handle: str
    now: float
    handle_key: Optional[str]
    binding: Optional[Dict[str, Any]]
    with _lock:
        for handle in list(_bindings):
            now = time.monotonic()
            if _bindings[handle]["local_until"] <= now:
                del _bindings[handle]
        handle_key = sly_data.get(HANDLE)
        binding = _bindings.get(handle_key)
        return binding


def start_binding(sly_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Return the chat's private binding, creating one on first use.

    :param sly_data: The chat's private sly_data; receives the binding handle when one is created.
    :return: The binding.
    :raises PermissionError: If the chat's earlier binding has expired or the runtime restarted.
    """
    binding: Optional[Dict[str, Any]] = binding_for(sly_data)
    if binding:
        return binding
    if sly_data.get(HANDLE):
        raise PermissionError("Private booking context expired or the runtime restarted. Start a new private chat.")
    handle: str = secrets.token_urlsafe(32)
    binding = {"session": secrets.token_urlsafe(32), "last_result": None,
               "presented_offer": None, "requested_budget": None,
               "local_until": time.monotonic() + 86400, "lock": threading.RLock()}
    with _lock:
        _bindings[handle] = binding
    sly_data[HANDLE] = handle
    return binding


class ButterpinkCommerceGateway(CodedTool):
    """
    Private nsFlow coded tool that relays the steward's commerce operations to the arbiter.
    """

    # pylint: disable-next=too-many-locals,too-many-branches,too-many-statements  # one linear policy check
    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate a commerce operation against the private turn and relay it to the arbiter.

        :param args: The tool arguments from the model.
        :param sly_data: The chat's private sly_data.
        :return: The arbiter result, or a DENIED/UNAVAILABLE result.
        """
        if not isinstance(args, dict) or not isinstance(sly_data, dict):
            return {"status": "DENIED", "error": "A private steward chat is required."}
        turn: Any = sly_data.get(TURN)
        if not isinstance(turn, PrivateTurn):
            return {"status": "DENIED", "error": "Use the Butterpink private steward in nsFlow."}
        # Framework invocation metadata and optional schema defaults confer no authority.
        args = {key: value for key, value in args.items() if value is not None
                and key not in FRAMEWORK_ARGS}
        operation: Any = args.get("operation")
        fields: Set[str] = {"operation", "arrival", "budget_cents"} if operation == "negotiate" else {"operation"}
        if operation == "approve":
            fields.add("offer_id")
        try:
            if operation not in ("negotiate", "status", "approve", "cancel") or set(args) != fields:
                raise ValueError("Use negotiate with arrival and budget_cents; approve with offer_id; "
                                 "or status/cancel without extra arguments.")
            binding: Dict[str, Any] = start_binding(sly_data)
            if operation == "approve" and (not turn.confirmed_offer
                                           or args["offer_id"] != turn.confirmed_offer
                                           or args["offer_id"] != binding["presented_offer"]):
                raise PermissionError("Present the exact offer first. The user must then reply "
                                      "'Confirm booking' in a later private chat turn.")
            if operation == "approve":
                last_result: Dict[str, Any] = binding["last_result"] or {}
                offers: List[Dict[str, Any]] = last_result.get("offers", [])
                offer: Optional[Dict[str, Any]] = next((item for item in offers
                                                        if item["offer_id"] == args["offer_id"]), None)
                if not offer or offer["total_cents"] > (binding["requested_budget"] or 0):
                    raise PermissionError("This offer exceeds the user's latest stated maximum. "
                                          "Cancel it and negotiate a new mandate.")
            arbiter_url: str = os.environ.get("NSDEPLOY_COMMERCE_ARBITER_URL", "http://127.0.0.1:8105")
            endpoint: str = origin(arbiter_url)
            deny_origins: str = os.environ.get('NSDEPLOY_STEWARD_DENY_ORIGINS', '')
            denied: Set[str] = {item.strip().rstrip('/') for item in deny_origins.split(',')}
            if endpoint in denied:
                raise PermissionError("The arbiter is denied by the private steward's local policy.")
            key_path: Path = credential_path()
            key_text: str = key_path.read_text(encoding="utf-8")
            key: str = key_text.strip()
            payload: Dict[str, Any] = {"session": binding["session"]}
            if operation == "negotiate":
                # An exact type check rejects bool, which isinstance(..., int) would accept.
                # pylint: disable-next=unidiomatic-typecheck
                if not isinstance(args["arrival"], str) or type(args["budget_cents"]) is not int:
                    raise ValueError("Supply the requested arrival date (YYYY-MM-DD) "
                                     "and an integer budget in USD cents.")
                if not binding["requested_budget"] or args["budget_cents"] != binding["requested_budget"]:
                    raise PermissionError("Ask the user to state the maximum as a dollar amount, "
                                          "for example 'under $500'. Never invent or increase their budget.")
                arrival: date = date.fromisoformat(args["arrival"])
                one_day: timedelta = timedelta(days=1)
                departure: date = arrival + one_day
                arrival_text: str = arrival.isoformat()
                departure_text: str = departure.isoformat()
                trip: Dict[str, Any] = {
                    "destination": "Cailville", "arrival": arrival_text,
                    "departure": departure_text,
                    "travelers": 2, "amenities": ["parking", "wifi"]}
                payload.update(budget_cents=args["budget_cents"], trip=trip)
            elif operation == "approve":
                payload["offer_id"] = args["offer_id"]

            # Avoid duplicate calls from parallel tool invocations in one private chat.
            def call() -> Dict[str, Any]:
                with binding["lock"]:
                    return post_json(endpoint + API + operation, payload, {KEY_HEADER: key})
            result: Dict[str, Any] = await asyncio.to_thread(call)
            binding["last_result"] = result
            if result["state"] in ("CANCELLED", "EXPIRED", "NO_AGREEMENT"):
                binding["presented_offer"] = None
        except urllib.error.HTTPError as exc:
            # Error bodies here are generated by our trusted adapter, never request echoes.
            error_body: bytes = b""
            decoded: Any = None
            try:
                error_body = exc.read(8192)
                decoded = json.loads(error_body)
                message: Any = decoded.get("error", "Arbiter refused this action.")
            except (ValueError, OSError):
                message = "Arbiter refused this action. Ask for booking status before retrying."
            finally:
                exc.close()
            result = {"status": "DENIED", "error": message}
        except (ValueError, KeyError, PermissionError) as exc:
            result = {"status": "DENIED", "error": str(exc)}
        except (urllib.error.URLError, TimeoutError, OSError):
            result = {"status": "UNAVAILABLE",
                      "error": "The commerce service or private credential is unavailable. Check booking status "
                               "before retrying; no successful booking is being claimed."}
        turn.result = result
        return result


def add_to_private_network(network: Dict[str, Any]) -> Dict[str, Any]:
    """
    Add the private commerce tool, middleware and instructions to a steward network.

    :param network: The steward network definition; modified in place.
    :return: The modified network.
    """
    front: Dict[str, Any] = network["tools"][0]
    front["allow"] = {"to_upstream": {"sly_data": [HANDLE]}}
    front["middleware"] = [{"class": "nsdeploy.commerce.middleware.ButterpinkCommerceBoundary",
                            "args": {"sly_data": True}}]
    front["tools"].append("butterpink_commerce")
    front["instructions"] += (
        "\nYou represent the Butterpink Family. For booking or negotiating a Seabreeze Inn stay, "
        "use butterpink_commerce directly from this private chat. This is a simulated one-night stay for two adults "
        "with parking, Wi-Fi, one local activity, taxes and fees. Ask for the arrival date and maximum USD budget "
        "if missing. Never silently change the date, duration, travelers or budget; "
        "explain the fixture scope for unsupported requests. "
        "Call negotiate with arrival YYYY-MM-DD and the user's budget_cents; it creates the mandate and engages "
        "the public arbiter and Inn over HTTP. Do not send the private ceiling through public_agent_mcp_gateway. "
        "Present the canonical price, dates, scope and cancellation terms. Ask the user to reply 'Confirm booking'. "
        "Only in a subsequent turn after explicit confirmation, call status to recover the current offer_id, "
        "then call approve with that exact ID. "
        "Use status for follow-ups and cancel when the user declines or wants to change the mandate. "
        "All steps stay here in nsFlow; no checkout website, pairing code, terminal or browser session is needed. "
        "Never invent offers, payment status or receipts. Only a SETTLED tool result is a booking. "
        "For a repeat of an already settled request report the existing receipt; "
        "start a new chat for a separate identical booking."
    )
    network["metadata"]["sample_queries"] = [
        "Book a night at Seabreeze Inn for two adults for no more than $500.",
        "What is the status of my Inn booking?",
    ]
    network["tools"].append({
        "name": "butterpink_commerce",
        "class": "nsdeploy.commerce.steward.ButterpinkCommerceGateway",
        "function": {
            "description": "Negotiate a one-night Seabreeze stay through the arbiter; inspect, cancel, "
                           "or approve an exact offer after a new human confirmation turn.",
            "parameters": {"type": "object", "properties": {
                "operation": {"type": "string", "enum": ["negotiate", "status", "approve", "cancel"]},
                "arrival": {"type": "string", "description": "Requested arrival in YYYY-MM-DD; negotiate only."},
                "budget_cents": {"type": "int", "description": "User's maximum total USD in cents; negotiate only."},
                "offer_id": {"type": "string", "description": "Exact canonical offer ID; approve only."},
            }, "required": ["operation"], "additionalProperties": False}}})
    network["metadata"]["commerce_delegation"] = {"steward": STEWARD, "interface": "private_nsflow_chat",
                                                  "human_confirmation": "subsequent_chat_turn"}
    return network
