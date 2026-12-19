"""Remote Streamable HTTP MCP Server for AIU Campus Lost & Found Portal.

Security & Architecture:
  - Exposes a single Streamable HTTP MCP endpoint (/mcp) behind an HTTPS reverse proxy.
  - Talks ONLY to the Flask application API (APP_BASE_URL), never directly to PostgreSQL.
  - Enforces Bearer token authentication on every /mcp request (401 on missing/invalid token).
  - Maps each token to a distinct user/role/permission scope (student, staff, readonly).
  - Validates all inputs on the server and logs tool calls without logging secrets.
"""
import contextvars
import hmac
import logging
import os
from typing import Literal, Optional

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("lostfound-mcp")

APP_BASE_URL = os.getenv("APP_BASE_URL", "http://web:8000").rstrip("/")
INTERNAL_API_SECRET = os.getenv("INTERNAL_API_SECRET", "")
if not INTERNAL_API_SECRET:
    log.warning("INTERNAL_API_SECRET is not set: the web API will treat MCP calls as public and reject writes.")

CATEGORIES = (
    "ID card", "Keys", "Electronics", "Charger / cable",
    "Clothing / lab coat", "Bag", "Books / notes", "Other",
)
BUILDINGS = (
    "Main building", "Library", "Engineering", "Cafeteria",
    "Sports hall", "Dorms", "Parking / gates", "Other",
)


def _load_token_map() -> dict[str, dict]:
    """Map configured Bearer tokens to isolated user/role identities."""
    mapping = {}
    specs = [
        ("MCP_STUDENT_TOKEN", "student-user", "student", True),
        ("MCP_STAFF_TOKEN", "staff-security", "staff", True),
        ("MCP_READONLY_TOKEN", "demo-reader", "readonly", False),
    ]
    for env_var, user_id, role, can_write in specs:
        tok = os.getenv(env_var, "").strip()
        if tok:
            mapping[tok] = {"user": user_id, "role": role, "can_write": can_write}
    return mapping


TOKEN_MAP = _load_token_map()
_current_actor: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("actor", default=None)

# Allow external Host headers from Caddy reverse proxy (domain / sslip.io)
mcp = FastMCP(
    "aiu-lost-found",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _actor() -> dict:
    actor = _current_actor.get()
    if not actor:
        raise PermissionError("Authentication required.")
    return actor


def _internal_headers(actor: dict) -> dict[str, str]:
    headers = {
        "X-Actor-User": actor["user"],
        "X-Actor-Role": actor["role"],
    }
    if INTERNAL_API_SECRET:
        headers["X-Internal-Secret"] = INTERNAL_API_SECRET
    return headers


@mcp.tool()
async def search_items(
    query: str = Field(default="", max_length=100, description="Keyword to match in item title or description."),
    category: str = Field(default="", description=f"Optional category filter: {', '.join(CATEGORIES)}."),
    building: str = Field(default="", description=f"Optional building filter: {', '.join(BUILDINGS)}."),
    status: str = Field(default="", description="Optional status filter: lost, found, or claimed."),
) -> dict:
    """[Read] Search lost and found reports on the AIU campus portal.

    Returns matching items. Contact details are redacted unless the caller owns the item or has staff role.
    """
    actor = _actor()
    if category and category not in CATEGORIES:
        return {"error": f"Invalid category. Allowed: {', '.join(CATEGORIES)}"}
    if building and building not in BUILDINGS:
        return {"error": f"Invalid building. Allowed: {', '.join(BUILDINGS)}"}
    if status and status not in ("lost", "found", "claimed"):
        return {"error": "Invalid status. Allowed: lost, found, claimed"}

    params = {k: v.strip() for k, v in {"q": query, "category": category, "building": building, "status": status}.items() if v.strip()}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{APP_BASE_URL}/api/items", params=params, headers=_internal_headers(actor))

    log.info("tool=search_items caller=%s role=%s http=%s", actor["user"], actor["role"], resp.status_code)
    if resp.status_code != 200:
        return {"error": f"Application API returned {resp.status_code}"}
    items = resp.json()
    return {"count": len(items), "items": items}


@mcp.tool()
async def get_item_details(
    item_id: int = Field(..., ge=1, description="Numeric ID of the lost or found item."),
) -> dict:
    """[Read] Fetch full details for a single lost or found item by its ID.

    Contact details are visible only to the item's owner or campus staff.
    """
    actor = _actor()
    if item_id < 1:
        return {"error": "item_id must be a positive integer."}

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{APP_BASE_URL}/api/items/{item_id}", headers=_internal_headers(actor))

    log.info("tool=get_item_details caller=%s role=%s item_id=%s http=%s", actor["user"], actor["role"], item_id, resp.status_code)
    if resp.status_code == 404:
        return {"error": f"Item {item_id} not found."}
    if resp.status_code != 200:
        return {"error": f"Application API returned {resp.status_code}"}
    return resp.json()


@mcp.tool()
async def report_item(
    title: str = Field(..., min_length=3, max_length=120, description="Short item title, e.g. 'Black MacBook Charger'."),
    category: Literal["ID card", "Keys", "Electronics", "Charger / cable", "Clothing / lab coat", "Bag", "Books / notes", "Other"] = Field(..., description="Item category."),
    building: Literal["Main building", "Library", "Engineering", "Cafeteria", "Sports hall", "Dorms", "Parking / gates", "Other"] = Field(..., description="Campus building where item was lost or found."),
    status: Literal["lost", "found"] = Field(..., description="Whether the item is 'lost' or 'found'."),
    contact: str = Field(..., min_length=3, max_length=120, description="Reporter email or phone number."),
    description: str = Field(default="", max_length=1000, description="Optional details (colour, brand, exact location)."),
) -> dict:
    """[Write] Create a new lost or found item report owned by the authenticated caller.

    Requires a write-capable token (student or staff). Rejected for read-only tokens.
    """
    actor = _actor()
    if not actor["can_write"]:
        log.warning("tool=report_item caller=%s role=%s result=denied_readonly", actor["user"], actor["role"])
        return {"error": "Permission denied: your token is read-only."}

    title_clean = title.strip()
    contact_clean = contact.strip()
    if len(title_clean) < 3 or len(contact_clean) < 3:
        return {"error": "title and contact must each be at least 3 non-space characters."}
    if category not in CATEGORIES or building not in BUILDINGS or status not in ("lost", "found"):
        return {"error": "Invalid category, building, or status."}

    payload = {
        "title": title_clean[:120],
        "category": category,
        "building": building,
        "status": status,
        "contact": contact_clean[:120],
        "description": description.strip()[:1000],
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"{APP_BASE_URL}/api/items", json=payload, headers=_internal_headers(actor))

    log.info("tool=report_item caller=%s role=%s http=%s", actor["user"], actor["role"], resp.status_code)
    if resp.status_code not in (200, 201):
        return {"error": f"Failed to create item ({resp.status_code}): {resp.text}"}
    return resp.json()


@mcp.tool()
async def update_item_status(
    item_id: int = Field(..., ge=1, description="Numeric ID of the item to update."),
    status: Literal["lost", "found", "claimed"] = Field(..., description="New status: 'lost', 'found', or 'claimed'."),
    claimed_by: str = Field(default="", max_length=120, description="Name/ID of person who claimed the item (used when status='claimed')."),
) -> dict:
    """[Write] Update the status of an existing lost or found item.

    Students can update only their own items to 'lost' or 'found'. Only staff tokens can mark any item as 'claimed'.
    """
    actor = _actor()
    if not actor["can_write"]:
        log.warning("tool=update_item_status caller=%s role=%s result=denied_readonly", actor["user"], actor["role"])
        return {"error": "Permission denied: your token is read-only."}
    if item_id < 1 or status not in ("lost", "found", "claimed"):
        return {"error": "Invalid item_id or status."}
    if status == "claimed" and actor["role"] != "staff":
        log.warning("tool=update_item_status caller=%s role=%s item_id=%s result=denied_staff_only", actor["user"], actor["role"], item_id)
        return {"error": "Permission denied: only staff tokens can mark an item as claimed."}

    payload = {"status": status, "claimed_by": claimed_by.strip()[:120]}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.patch(f"{APP_BASE_URL}/api/items/{item_id}/status", json=payload, headers=_internal_headers(actor))

    log.info("tool=update_item_status caller=%s role=%s item_id=%s http=%s", actor["user"], actor["role"], item_id, resp.status_code)
    if resp.status_code == 403:
        return {"error": "Permission denied: you can only update items you reported."}
    if resp.status_code == 404:
        return {"error": f"Item {item_id} not found."}
    if resp.status_code != 200:
        return {"error": f"Failed to update item ({resp.status_code}): {resp.text}"}
    return resp.json()


class BearerAuthMiddleware:
    """ASGI middleware enforcing Bearer token auth on /mcp and exposing /health."""

    def __init__(self, inner_app: ASGIApp) -> None:
        self.inner_app = inner_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.inner_app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path == "/health":
            resp = JSONResponse({"status": "ok", "service": "lostfound-mcp", "tokens_configured": len(TOKEN_MAP)})
            await resp(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        auth = headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            log.warning("auth_failed path=%s reason=missing_bearer", path)
            resp = JSONResponse({"error": "unauthorized", "detail": "Missing Authorization: Bearer <token> header."}, status_code=401)
            await resp(scope, receive, send)
            return

        presented = auth[7:].strip()
        matched_actor = None
        for expected_tok, actor_info in TOKEN_MAP.items():
            if hmac.compare_digest(presented, expected_tok):
                matched_actor = actor_info
                break

        if not matched_actor:
            log.warning("auth_failed path=%s reason=invalid_token", path)
            resp = JSONResponse({"error": "unauthorized", "detail": "Invalid bearer token."}, status_code=401)
            await resp(scope, receive, send)
            return

        ctx_token = _current_actor.set(matched_actor)
        try:
            await self.inner_app(scope, receive, send)
        finally:
            _current_actor.reset(ctx_token)


app = BearerAuthMiddleware(mcp.streamable_http_app())
