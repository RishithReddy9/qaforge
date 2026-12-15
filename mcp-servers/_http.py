"""Small HTTP helper shared by the real-system MCP servers (Atlassian Cloud, GitHub)."""
from __future__ import annotations

import functools
import html
import os
import re
import ssl
from typing import Any, Optional

import httpx


class ApiError(Exception):
    pass


def explain(e: Exception) -> str:
    """Human-readable reason for any failure. The MCP layer hides exception text, so servers return this instead."""
    if isinstance(e, ApiError):
        return str(e)
    msg = str(e)
    if "CERTIFICATE_VERIFY_FAILED" in msg or "self-signed" in msg or "unable to get local issuer" in msg:
        return ("TLS certificate not trusted — typical behind a company proxy that inspects HTTPS. Fix: "
                "`pip install truststore` (uses the Windows/macOS certificate store), or set REAL_TOOLS_CA_BUNDLE to your "
                f"company CA file (.pem). Details: {msg[:200]}")
    if isinstance(e, (httpx.ConnectTimeout, httpx.ReadTimeout)):
        return f"timed out reaching the server — blocked by a firewall/proxy? set HTTPS_PROXY if your company requires one. ({type(e).__name__})"
    if isinstance(e, httpx.ProxyError):
        return f"proxy error: {msg[:200]} — check HTTPS_PROXY / HTTP_PROXY"
    if isinstance(e, httpx.ConnectError):
        return f"cannot connect: {msg[:200]} — wrong URL, no internet, or blocked by the company network"
    if isinstance(e, (httpx.InvalidURL, httpx.UnsupportedProtocol)):
        return f"the configured URL is invalid ({msg[:150]}) — it must start with https:// (check .env)"
    return f"{type(e).__name__}: {msg[:300]}"


def safe_tools(app) -> None:
    """Make every @app.tool() of a server return {"error": <real reason>} instead of raising (the MCP layer would
    reduce a raised exception to 'Error executing tool x' and the reason would be lost)."""
    orig = app.tool

    def tool(*a, **kw):
        register = orig(*a, **kw)

        def apply(fn):
            @functools.wraps(fn)
            def wrapped(*args, **kws):
                try:
                    return fn(*args, **kws)
                except Exception as e:  # noqa: BLE001
                    return {"error": explain(e)}
            return register(wrapped)
        return apply

    app.tool = tool


def _verify() -> Any:
    # MCP workers run in separate processes and inherit QAForge's environment.
    if os.getenv("QAFORGE_INSECURE_TLS", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    ca = os.getenv("REAL_TOOLS_CA_BUNDLE")
    if ca:
        return ca
    try:   # trust the operating system's certificate store (company root certificates), if truststore is installed
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001
        return True


class Api:
    def __init__(self, base: str, user: str = "", secret: str = "", bearer: str = "", timeout: float = 30):
        if not base:
            raise ApiError("Base URL is not configured (check .env)")
        self.base = base.rstrip("/")
        auth = (user, secret) if user and secret else None
        headers = {"Accept": "application/json"}
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        self.client = httpx.Client(auth=auth, headers=headers, timeout=timeout, verify=_verify(), follow_redirects=True)

    def request(self, method: str, path: str, *, params: Optional[dict] = None, json: Any = None,
                data: Any = None, headers: Optional[dict] = None, raw: bool = False) -> Any:
        url = path if path.startswith("http") else f"{self.base}{path}"
        r = self.client.request(method, url, params=params, json=json, content=data, headers=headers)
        if r.status_code >= 400:
            hint = {401: "authentication failed (check user/email and API token)",
                    403: "permission denied for this user/token",
                    404: "not found (check URL, project key or id)"}.get(r.status_code, "")
            raise ApiError(f"{method} {path} -> HTTP {r.status_code} {hint}: {r.text[:400]}")
        if raw:
            return r
        if not r.content:
            return {}
        try:
            return r.json()
        except ValueError:
            return {"text": r.text}

    def get(self, path: str, **kw) -> Any:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw) -> Any:
        return self.request("POST", path, **kw)


def html_to_text(s: str) -> str:
    """Confluence storage / simple HTML -> readable text with markdown-ish headings and bullets."""
    if not s:
        return ""
    s = re.sub(r"<h([1-3])[^>]*>", lambda m: "\n" + "#" * int(m.group(1)) + " ", s)
    s = re.sub(r"</h[1-6]>", "\n", s)
    s = re.sub(r"<li[^>]*>", "\n- ", s)
    s = re.sub(r"<br\s*/?>|</p>|</li>|</tr>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def text_to_storage(s: str) -> str:
    """'# heading', '- bullet' and paragraphs -> Confluence storage format."""
    out, in_list = [], False
    for line in s.splitlines():
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{html.escape(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        m = re.match(r"^(#{1,3}) (.*)", line)
        if m:
            out.append(f"<h{len(m.group(1))}>{html.escape(m.group(2))}</h{len(m.group(1))}>")
        elif line.strip():
            out.append(f"<p>{html.escape(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


def parse_acceptance_criteria(text: str) -> list[dict]:
    """Find 'AC-1: ...' lines (any bullet style); fall back to bullets under an 'Acceptance criteria' heading."""
    acs = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*(?:[*#\-•]+\s*)?(AC-\d+)\s*[:.)\-]\s*(.+)$", line.strip())
        if m:
            acs.append({"id": m.group(1), "text": m.group(2).strip()})
    if acs:
        return acs
    m = re.search(r"acceptance criteria\s*:?\s*\n((?:\s*[*\-•#].+\n?)+)", text or "", re.I)
    if m:
        for i, l in enumerate(re.findall(r"[*\-•#]+\s*(.+)", m.group(1)), start=1):
            acs.append({"id": f"AC-{i}", "text": l.strip()})
    return acs


def strip_ac_block(text: str) -> str:
    parts = re.split(r"\n\s*(?:h\d\.\s*)?acceptance criteria\s*:?\s*\n", text or "", flags=re.I)
    return parts[0].strip()
