from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sentinel_agent.config import Settings
from sentinel_agent.sanitizer import redact_secrets

logger = logging.getLogger("sentinel.security")

OPERATOR_COOKIE_NAME = "sentinel_operator_session"


def _effective_session_key(cfg: Settings) -> str:
    return (cfg.session_signing_secret or cfg.operator_auth_token).strip()


def sign_operator_session_cookie(*, actor: str, cfg: Settings, now_epoch: int | None = None) -> str:
    """Create an HMAC-SHA256 signed HttpOnly session token bound to TTL and actor."""
    key = _effective_session_key(cfg)
    if not key:
        raise ValueError("Cannot sign operator session without session signing or auth secret.")
    exp = (int(time.time()) if now_epoch is None else now_epoch) + cfg.session_ttl_seconds
    nonce = secrets.token_hex(8)
    clean_actor = actor.strip()[:64] or "sre-operator"
    payload_dict = {"actor": clean_actor, "exp": exp, "nonce": nonce, "role": "operator"}
    payload_b64 = (
        base64.urlsafe_b64encode(json.dumps(payload_dict, separators=(",", ":")).encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    sig = hmac.new(key.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def _decode_signed_cookie_payload(payload_b64: str) -> dict[str, Any] | None:
    try:
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        return decoded if isinstance(decoded, dict) else None
    except Exception:
        return None


def verify_operator_session_cookie(
    cookie_val: str | None,
    *,
    cfg: Settings,
    now_epoch: int | None = None,
) -> dict[str, Any] | None:
    """Verify HMAC signature and expiry of signed operator session cookie."""
    key = _effective_session_key(cfg)
    if not key or not cookie_val or "." not in cookie_val:
        return None
    payload_b64, sig = cookie_val.strip().split(".", 1)
    expected_sig = hmac.new(
        key.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, sig):
        return None
    decoded = _decode_signed_cookie_payload(payload_b64)
    if decoded is None:
        return None
    try:
        exp = int(decoded.get("exp", 0))
    except (TypeError, ValueError):
        return None
    now_ts = int(time.time()) if now_epoch is None else now_epoch
    return decoded if exp > now_ts else None


def resolve_operator_identity(request: Request, cfg: Settings) -> tuple[bool, str]:
    """Return (is_authenticated, actor) using signed cookie or Bearer token."""
    if not cfg.is_auth_enforced:
        return True, "local-dev-operator"

    configured_token = cfg.operator_auth_token.strip()
    if not configured_token:
        return False, "public-visitor"

    cookie_token = request.cookies.get(OPERATOR_COOKIE_NAME)
    session_data = verify_operator_session_cookie(cookie_token, cfg=cfg)
    if session_data is not None:
        return True, str(session_data.get("actor") or "sre-operator")

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        candidate = auth_header[7:].strip()
        if candidate and hmac.compare_digest(candidate, configured_token):
            return True, "bearer-operator"

    return False, "public-visitor"


def require_operator(request: Request, cfg: Settings) -> str:
    """FastAPI gate enforcing fail-closed operator authentication when required."""
    is_auth, actor = resolve_operator_identity(request, cfg)
    if not is_auth:
        log_structured_audit(
            event_type="auth_denied",
            actor=actor,
            role="public_demo",
            request=request,
            status_code=401 if cfg.operator_auth_token.strip() else 403,
            cfg=cfg,
            detail="Blocked unauthenticated request to operator-protected endpoint.",
        )
        if not cfg.operator_auth_token.strip():
            raise HTTPException(
                status_code=403,
                detail="Operator actions are disabled while authentication credentials are unset.",
            )
        raise HTTPException(
            status_code=401,
            detail="Operator authentication required. Sign in or view DEMO_MODE simulations.",
        )
    return actor


def verify_webhook_secret_or_hmac(
    *,
    configured_secret: str,
    signature_header: str,
    token_header: str,
    raw_body: bytes,
    required: bool,
) -> bool:
    """Verify incoming webhook via X-Sentinel-Signature (sha256=<hex>) or shared token."""
    secret = configured_secret.strip()
    if not secret:
        return not required

    if signature_header.strip():
        expected = (
            "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        )
        if hmac.compare_digest(expected, signature_header.strip()):
            return True

    return bool(token_header.strip() and hmac.compare_digest(secret, token_header.strip()))


_BLOCKED_METADATA_HOSTS = {
    "169.254.169.254",
    "metadata.google.internal",
    "metadata",
    "fd00:ec2::254",
}


def _validate_target_ip(host: str, allow_internal_vpc: bool) -> None:
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        return
    if ip_obj.is_link_local or ip_obj.is_multicast:
        raise PermissionError(f"Blocked unsafe link-local/multicast target IP: {host}")
    if ip_obj.is_private and not allow_internal_vpc:
        raise PermissionError(f"Blocked private IP SSRF target: {host}")


def validate_outbound_url(url: str, *, allow_internal_vpc: bool = True) -> str:
    """Reject non-HTTP(S) schemes and cloud metadata/SSRF targets."""
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("Outbound URL must not be empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("https", "http"):
        raise ValueError(f"Unsafe URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Outbound URL missing hostname.")
    if host in _BLOCKED_METADATA_HOSTS:
        raise PermissionError(f"Blocked metadata service target host: {host}")
    _validate_target_ip(host, allow_internal_vpc)
    return cleaned


def extract_client_ip(request: Request) -> str:
    """Extract client IP safely (first X-Forwarded-For entry if present, else peer)."""
    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first[:64]
    return request.client.host if request.client else "unknown"


def log_structured_audit(
    *,
    event_type: str,
    actor: str,
    role: str,
    request: Request | None = None,
    status_code: int = 200,
    cfg: Settings | None = None,
    incident_id: str = "",
    detail: str = "",
) -> None:
    """Emit structured JSON audit logs with configured secret redaction."""
    secrets_list = cfg.configured_secrets() if cfg is not None else []
    payload: dict[str, Any] = {
        "audit": True,
        "event_type": event_type,
        "actor": redact_secrets(actor, secrets_list),
        "role": role,
        "incident_id": incident_id,
        "method": request.method if request else "",
        "path": request.url.path if request else "",
        "client_ip": extract_client_ip(request) if request else "",
        "status_code": status_code,
        "demo_mode": cfg.demo_mode if cfg else False,
        "detail": redact_secrets(detail, secrets_list)[:500],
    }
    logger.info(json.dumps(payload, separators=(",", ":")))


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-IP sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: float = 60.0) -> None:
        self._max = max(1, max_requests)
        self._window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune_stale_keys(self, cutoff: float) -> None:
        if len(self._hits) <= 10_000:
            return
        stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
        for k in stale[:5000]:
            del self._hits[k]

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        ts = time.monotonic() if now is None else now
        cutoff = ts - self._window
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self._max:
                retry_after = max(1, int(q[0] + self._window - ts) + 1)
                return False, retry_after
            q.append(ts)
            self._prune_stale_keys(cutoff)
            return True, 0


class RequestSizeLimitMiddleware:
    """ASGI middleware rejecting oversized Content-Length and chunked bodies."""

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        raw_cl = headers.get(b"content-length")
        if raw_cl:
            try:
                if int(raw_cl) > self._max_bytes:
                    resp = JSONResponse(
                        status_code=413,
                        content={
                            "detail": (
                                "Request payload exceeds maximum allowed size "
                                f"({self._max_bytes} bytes)."
                            )
                        },
                    )
                    await resp(scope, receive, send)
                    return
            except ValueError:
                pass

        received_bytes = 0

        async def bounded_receive() -> Message:
            nonlocal received_bytes
            msg = await receive()
            if msg["type"] == "http.request":
                body = msg.get("body", b"")
                received_bytes += len(body)
                if received_bytes > self._max_bytes:
                    raise _PayloadTooLargeError()
            return msg

        try:
            await self._app(scope, bounded_receive, send)
        except _PayloadTooLargeError:
            resp = JSONResponse(
                status_code=413,
                content={
                    "detail": (
                        f"Request payload exceeds maximum allowed size ({self._max_bytes} bytes)."
                    )
                },
            )
            await resp(scope, receive, send)


class _PayloadTooLargeError(Exception):
    pass


class ApiPrefixMiddleware:
    """Strip optional `/api/sentinel` prefix so ALB direct routing matches Nginx routes."""

    def __init__(self, app: ASGIApp, prefix: str = "/api/sentinel") -> None:
        self._app = app
        self._prefix = prefix.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == self._prefix or path.startswith(self._prefix + "/"):
                new_path = path[len(self._prefix) :] or "/"
                scope = dict(scope)
                scope["path"] = new_path
                scope["raw_path"] = new_path.encode("utf-8")
        await self._app(scope, receive, send)


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Apply baseline HTTP security headers and sliding-window per-IP rate limits."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        general_limit_per_min: int,
        demo_trigger_limit_per_min: int,
    ) -> None:
        super().__init__(app)
        self._general = SlidingWindowRateLimiter(general_limit_per_min)
        self._demo = SlidingWindowRateLimiter(demo_trigger_limit_per_min)
        self._auth = SlidingWindowRateLimiter(15)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if path not in ("/health", "/ready"):
            client_ip = extract_client_ip(request)
            if path.startswith("/demo/incidents/") and path.endswith("/trigger"):
                ok, retry_after = self._demo.allow(f"demo:{client_ip}")
            elif path == "/auth/login":
                ok, retry_after = self._auth.allow(f"auth:{client_ip}")
            else:
                ok, retry_after = self._general.allow(f"gen:{client_ip}")

            if not ok:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                    content={"detail": "Rate limit exceeded. Retry shortly."},
                )

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if path.startswith("/auth/") or request.method in ("POST", "PUT", "PATCH", "DELETE"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response
