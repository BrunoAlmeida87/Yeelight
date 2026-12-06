"""Autenticação, proteção de origem e cabeçalhos de segurança.

Modelo de segurança:
- Por padrão o servidor escuta somente em 127.0.0.1 (acesso apenas pelo próprio PC).
- O acesso pela rede local precisa ser habilitado explicitamente e exige senha.
- Requisições do próprio computador (loopback) são consideradas confiáveis.
- O cabeçalho ``Host`` é validado (proteção contra DNS rebinding) e requisições
  que alteram estado precisam vir da mesma origem (proteção CSRF).
- Senhas são armazenadas com scrypt + sal; sessões guardam somente o hash do token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
from collections import defaultdict, deque
from typing import Any

SESSION_COOKIE = "lumi_session"
SESSION_TTL = 30 * 24 * 3600
CONTROL_HEADER = "x-lumicontrol-control"

PUBLIC_PREFIXES = ("/css/", "/js/", "/assets/")
PUBLIC_PATHS = {"/", "/index.html", "/manifest.webmanifest", "/sw.js", "/favicon.ico", "/favicon.svg",
                "/api/auth/login", "/api/auth/status", "/api/health"}


# ---------------------------------------------------------------------- senhas
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2**14, 8, 1
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt_b64), n=int(n), r=int(r),
                                p=int(p), dklen=32)
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


def validate_new_password(password: str) -> str | None:
    if len(password) < 8:
        return "A senha deve ter pelo menos 8 caracteres."
    if len(password) > 200:
        return "Senha muito longa."
    if password.lower() in {"12345678", "password", "senha123", "senha1234", "lumicontrol", "yeelight"}:
        return "Escolha uma senha menos óbvia."
    return None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


# ---------------------------------------------------------------------- limitador de login
class LoginLimiter:
    def __init__(self, max_failures: int = 5, window: float = 300.0):
        self.max_failures = max_failures
        self.window = window
        self._fails: dict[str, deque[float]] = defaultdict(deque)

    def _purge(self, key: str) -> deque[float]:
        q = self._fails[key]
        now = time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked_for(self, key: str) -> float:
        q = self._purge(key)
        if len(q) >= self.max_failures:
            return max(0.0, self.window - (time.monotonic() - q[0]))
        return 0.0

    def fail(self, key: str) -> None:
        self._purge(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


# ---------------------------------------------------------------------- utilidades
def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host in ("localhost", "testclient"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def split_host(host_header: str) -> str:
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def host_allowed(host_header: str, extra: list[str]) -> bool:
    """Aceita IPs literais, localhost, o nome do computador e hosts configurados."""
    host = split_host(host_header)
    if not host:
        return False
    if host in ("localhost", "testserver", "testclient") or host in extra:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    machine = socket.gethostname().lower()
    return host in (machine, f"{machine}.local", f"{machine}.lan", f"{machine}.home")


def _headers(scope: dict) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def _cookies(header: str) -> dict[str, str]:
    out = {}
    for part in header.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class SecurityMiddleware:
    """Middleware ASGI (HTTP e WebSocket)."""

    def __init__(self, app, *, state: Any):
        self.app = app
        self.state = state  # objeto com .db, .settings, .config, .control_token

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = _headers(scope)
        path = scope.get("path", "/")
        host_header = headers.get("host", "")
        client = (scope.get("client") or ("", 0))[0]
        local = is_loopback(client)

        # 1) Proteção contra DNS rebinding
        if not host_allowed(host_header, self.state.config.allowed_hosts):
            return await self._deny(scope, receive, send, 400, "Host não permitido")

        # 2) Mesma origem para métodos que alteram estado e WebSocket (CSRF)
        method = scope.get("method", "GET")
        origin = headers.get("origin")
        if origin and (scope["type"] == "websocket" or method not in ("GET", "HEAD", "OPTIONS")):
            origin_host = origin.split("://", 1)[-1].rstrip("/").lower()
            if origin_host != host_header.lower():
                return await self._deny(scope, receive, send, 403, "Origem não permitida")

        # 3) Autenticação
        auth = {"local": local, "authenticated": local, "token_hash": None}
        control = headers.get(CONTROL_HEADER)
        if control and hmac.compare_digest(control, self.state.control_token) and local:
            auth["authenticated"] = True
        if not auth["authenticated"]:
            token = _cookies(headers.get("cookie", "")).get(SESSION_COOKIE)
            bearer = headers.get("authorization", "")
            if not token and bearer.lower().startswith("bearer "):
                token = bearer[7:].strip()
            if token:
                th = token_hash(token)
                session = self.state.db.get_session(th)
                if session and session["expires_at"] > time.time():
                    auth["authenticated"] = True
                    auth["token_hash"] = th
                    if time.time() - session["last_used"] > 300:
                        self.state.db.touch_session(th)
        scope.setdefault("state", {})["auth"] = auth

        public = path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)
        if not auth["authenticated"] and not public:
            return await self._deny(scope, receive, send, 401, "Autenticação necessária")

        if scope["type"] == "http":
            async def send_wrapper(message):
                if message["type"] == "http.response.start":
                    hdrs = list(message.get("headers", []))
                    for k, v in security_headers(host_header, path).items():
                        hdrs.append((k.encode(), v.encode()))
                    message["headers"] = hdrs
                await send(message)
            return await self.app(scope, receive, send_wrapper)
        return await self.app(scope, receive, send)

    async def _deny(self, scope, receive, send, status: int, detail: str):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401 if status == 401 else 4403})
            return
        body = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def security_headers(host_header: str, path: str) -> dict[str, str]:
    host = host_header.strip()
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Content-Security-Policy": (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            f"connect-src 'self' ws://{host} wss://{host}; frame-ancestors 'none'; base-uri 'self'; "
            "form-action 'self'"
        ),
    }
    if path.startswith("/api/"):
        headers["Cache-Control"] = "no-store"
    return headers
