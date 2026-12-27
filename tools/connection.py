"""Bounded readiness checks. Report only known codes, never raw connection details."""

import asyncio
import socket
import ssl
import sys
import time

import httpx

# The banner announces a hostname before cloudflared establishes the connector.
EDGE_SECONDS = 75
RETRYABLE = {"DNS", "TIMEOUT", "NETWORK", "GATEWAY", "ORIGIN", "PENDING"}
MESSAGES = {
    "LOCAL": "The private listener did not pass its local check.",
    "EXIT": "The Cloudflare program stopped before the check finished.",
    "DNS": "Windows could not find the temporary address.",
    "TLS": "The secure connection could not be verified. Check the Windows date and time.",
    "TIMEOUT": "The temporary address did not respond in time.",
    "NETWORK": "The internet connection could not be established.",
    "GATEWAY": "The service was still unavailable after waiting.",
    "ORIGIN": "The connection to the local voice service did not become ready.",
    "PENDING": "The temporary address was still starting.",
    "LIMIT": "The service asked us to slow down. Try again later.",
    "ACCESS": "Access was denied. Check whether this network permits temporary tunnels.",
    "REDIRECT": "The temporary address redirected. Vox refused to follow it.",
    "MARKER": "The reply did not identify this Vox session.",
    "PRIVACY": "The public dashboard check did not return the required denial.",
    "GUARD": "The unsigned voice request did not return the required denial.",
    "WEBHOOK": "The signed test request did not return the expected voice instructions.",
    "SOCKET": "The secure WebSocket test failed.",
    "ORDER": "The fictional order or its receipt failed verification.",
    "PATH": "The connection check did not finish.",
}
LINK = {
    "up": "Connector registered.",
    "retry": "Connector still trying.",
    "origin": "Connector could not reach the local app.",
    "dns": "Connector reported a name lookup error.",
    "tls": "Connector reported a certificate error.",
}


class CheckIssue(ValueError):
    def __init__(self, code):
        self.code = code if code in MESSAGES else "PATH"
        super().__init__(f"VOX-{self.code}  {MESSAGES[self.code]} Leave Twilio disconnected.")


def client_tls():
    if sys.platform == "win32":
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return ssl.create_default_context()


def classify(error, default="NETWORK"):
    """Walk wrapped transport errors without formatting remote text."""
    seen = set()
    code = default
    while error is not None and id(error) not in seen and len(seen) < 12:
        seen.add(id(error))
        if isinstance(error, CheckIssue):
            return error.code
        if isinstance(error, ssl.SSLError):
            return "TLS"
        if isinstance(error, socket.gaierror):
            return "DNS"
        if isinstance(error, (httpx.TimeoutException, TimeoutError)):
            code = "TIMEOUT"
        error = error.__cause__ or error.__context__
    return code


def unexpected(status, default):
    if status in (401, 403, 407, 451):
        return "ACCESS"
    if status == 429:
        return "LIMIT"
    if 300 <= status <= 399:
        return "REDIRECT"
    if status == 502:
        return "ORIGIN"
    if status == 530:
        return "PENDING"
    if 500 <= status <= 599:
        return "GATEWAY"
    return default


def inspect_edge(client, origin, marker=None):
    # Do not send even the unsigned POST until the expected private boundary is proven.
    denied = client.get(origin + "/api/data")
    if denied.status_code != 404 or denied.content:
        raise CheckIssue(unexpected(denied.status_code, "PRIVACY"))
    if marker is not None and denied.headers.get("x-vox-instance") != marker:
        raise CheckIssue("MARKER")
    voice = client.post(origin + "/voice", data={"Probe": "unsigned"})
    if voice.status_code != 403 or voice.content != b'{"detail":"Forbidden"}':
        code = "GUARD" if voice.status_code == 403 else unexpected(voice.status_code, "GUARD")
        raise CheckIssue(code)
    return True


def probe(origin, marker):
    with httpx.Client(
        verify=client_tls(), trust_env=False, timeout=5, follow_redirects=False
    ) as client:
        return inspect_edge(client, origin, marker)


def check_local(port, marker):
    try:
        with httpx.Client(trust_env=False, timeout=3, follow_redirects=False) as client:
            inspect_edge(client, f"http://127.0.0.1:{port}", marker)
    except Exception:
        raise CheckIssue("LOCAL") from None


async def wait_edge(probe_fn, origin, marker, child, task):
    """Use a monotonic deadline. Retry transient startup only, never a signed transaction."""
    start = time.monotonic()
    next_notice = start
    code = "PENDING"
    try:
        async with asyncio.timeout(EDGE_SECONDS):
            for attempt in range(24):
                if child.poll() is not None:
                    raise CheckIssue("EXIT")
                if task.done():
                    raise CheckIssue("LOCAL")
                try:
                    if not await asyncio.to_thread(probe_fn, origin, marker):
                        raise CheckIssue("PRIVACY")
                    if child.poll() is not None:
                        raise CheckIssue("EXIT")
                    return
                except (httpx.HTTPError, OSError, CheckIssue) as exc:
                    code = classify(exc)
                if code not in RETRYABLE:
                    raise CheckIssue(code)
                now = time.monotonic()
                if now >= next_notice:
                    status = LINK.get(getattr(child, "vox_link", None), "")
                    print(f"Waiting for HTTPS ({int(now - start)}s, {code}). {status}", flush=True)
                    next_notice = now + 10
                await asyncio.sleep(min(1 + attempt, 4))
    except TimeoutError:
        if code == "PENDING":
            code = "TIMEOUT"
    raise CheckIssue(code)
