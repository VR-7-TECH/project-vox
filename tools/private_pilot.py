"""Temporary, opt-in laptop pilot. Only the voice listener may be tunneled."""

import asyncio
import getpass
import re
import secrets
import socket
import sqlite3
import sys
import tempfile
import time
import warnings
import webbrowser
from pathlib import Path

import httpx
import uvicorn
from starlette.responses import Response

from tools.line_check import check_order
from tools.quick_tunnel import ORIGIN, prepare_client, quick_tunnel
from vox.config import Settings
from vox.server import create
from vox.store import Store

DB = Path(__file__).resolve().parents[1] / "runtime" / "private-pilot.db"
LOOPBACK = "127.0.0.1"
WINDOW = 20 * 60


async def deny(scope, receive, send):
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 1008})
    else:
        await Response(status_code=404, headers={"Cache-Control": "no-store"})(scope, receive, send)


def voice_only(app):
    """The existing Twilio validators still authorize both routes."""

    async def boundary(scope, receive, send):
        kind = scope["type"]
        if kind == "lifespan":
            return await app(scope, receive, send)
        path = "/relay" if kind == "websocket" else "/voice"
        if (
            (kind == "websocket" or (kind == "http" and scope["method"] == "POST"))
            and scope.get("query_string") == b""
            and scope.get("path") == path
            and scope.get("raw_path") == path.encode()
        ):
            return await app(scope, receive, send)
        return await deny(scope, receive, send)

    return boundary


def split_ports(app, voice, desk, marker=None):
    """Select by accepting socket alone. No proxy or client header can select the desk."""
    phone = voice_only(app)
    desk_host = f"{LOOPBACK}:{desk}".encode()

    async def router(scope, receive, send):
        if scope["type"] == "lifespan":
            return await app(scope, receive, send)
        server = scope.get("server")
        if server == (LOOPBACK, voice):
            if marker and scope["type"] == "http" and scope["path"] == "/api/data":
                return await Response(
                    status_code=404, headers={"Cache-Control": "no-store", "X-Vox-Instance": marker}
                )(scope, receive, send)
            return await phone(scope, receive, send)
        if (
            server == (LOOPBACK, desk)
            and scope["type"] == "http"
            and [v for k, v in scope["headers"] if k.lower() == b"host"] == [desk_host]
            and (
                (
                    scope["method"] == "GET"
                    and (
                        scope["path"] in ("/", "/api/data", "/api/integrity")
                        or scope["path"].startswith("/ui/")
                    )
                )
                or (
                    scope["method"] == "POST"
                    and re.fullmatch(r"/api/action/[0-9a-f]{16,24}/(assign|resolve)", scope["path"])
                )
            )
        ):
            return await app(scope, receive, send)
        return await deny(scope, receive, send)

    return router


def reserve():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind((LOOPBACK, 0))
        return s
    except BaseException:
        s.close()
        raise


def unused(path):
    with Store(path).db(False) as db:
        if db.execute("SELECT 1 FROM tickets LIMIT 1").fetchone():
            raise ValueError(
                "The private call slot was already used. Keep the database for review."
            )


def read_secret(label):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(label + " (input hidden): ")


def pilot_settings(path, origin, account, token, number, caller):
    if not ORIGIN.fullmatch(origin):
        raise ValueError("Use only the temporary https://...trycloudflare.com address, no slash.")
    pin = "4826"
    while pin == "4826":
        pin = f"{secrets.randbelow(10000):04d}"
    return Settings(
        str(path),
        secrets.token_urlsafe(32),
        pin,
        origin,
        account,
        token,
        number,
        call_slots=1,
        pilot_from=caller,
        pilot_until=int(time.time()) + WINDOW,
    )


def check_edge(client, origin, marker=None):
    # No Twilio credentials, signed requests or real caller details leave the laptop.
    denied = client.get(origin + "/api/data")
    voice = client.post(origin + "/voice", data={"Probe": "unsigned"})
    return (
        denied.status_code == 404
        and (marker is None or denied.headers.get("x-vox-instance") == marker)
        and not denied.content
        and voice.status_code == 403
        and voice.content == b'{"detail":"Forbidden"}'
    )


class PilotServer(uvicorn.Server):
    def __init__(self, cfg, voice, desk, tunnel):
        self.marker = secrets.token_hex(16)
        self.tunnel = tunnel
        self.ready = False
        self.settings = cfg
        self.desk_port = desk
        super().__init__(
            uvicorn.Config(
                split_ports(create(cfg), voice, desk, self.marker),
                host=LOOPBACK,
                workers=1,
                port=0,
                log_level="warning",
                access_log=False,
                proxy_headers=False,
                ws="websockets-sansio",
                ws_max_size=16384,
                limit_concurrency=40,
                timeout_keep_alive=5,
                timeout_graceful_shutdown=5,
            )
        )

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if not self.started:
            return
        self.probe = asyncio.create_task(self.show_when_ready())

    async def show_when_ready(self):
        cfg = self.settings
        for _ in range(8):
            try:
                if await asyncio.to_thread(probe, cfg.origin, self.marker):
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(2)
        else:
            print("Tunnel check failed. Do not connect Twilio. Stop the tunnel and check setup.")
            self.should_exit = True
            return
        if self.should_exit or time.time() >= cfg.pilot_until:
            return
        url = f"http://{LOOPBACK}:{self.desk_port}/#key={cfg.operator}"
        try:
            opened = await asyncio.to_thread(webbrowser.open_new_tab, url)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            print("Cannot open the local desk. Do not connect Twilio. Stop the tunnel.")
            self.should_exit = True
            return
        self.ready = True
        print("HTTP checks passed. Check the browser for Private phone test.")
        print("Keep this screen private. Synthetic buyer PIN:", cfg.pin)
        print("After approval, use POST with this temporary voice webhook:", cfg.origin + "/voice")
        print(
            "Restore Twilio's previous routing BEFORE closing the tunnel. Then press Ctrl+C here.",
            flush=True,
        )

    async def on_tick(self, counter):
        if self.tunnel.poll() is not None:
            print("Tunnel stopped. Restore Twilio routing now.")
            return True
        if time.time() >= self.settings.pilot_until:
            print("Window closed. Restore Twilio routing and stop the tunnel now.")
            return True
        return await super().on_tick(counter)

    async def shutdown(self, sockets=None):
        if hasattr(self, "probe"):
            self.probe.cancel()
            await asyncio.gather(self.probe, return_exceptions=True)
        await super().shutdown(sockets)


def probe(origin, marker):
    with httpx.Client(trust_env=False, timeout=3, follow_redirects=False) as client:
        return check_edge(client, origin, marker)


async def preflight(voice, origin, child):
    """Use a throwaway app and a duplicate socket. Keep the same reserved port for the pilot."""
    with tempfile.TemporaryDirectory() as folder, voice.dup() as listener:
        cfg = pilot_settings(
            Path(folder) / "probe.db",
            origin,
            "AC" + secrets.token_hex(16),
            secrets.token_hex(32),
            "+12025550121",
            "+12025550127",
        )
        marker = secrets.token_hex(16)
        app = create(cfg)
        private = split_ports(app, listener.getsockname()[1], -1, marker)
        server = uvicorn.Server(
            uvicorn.Config(
                private,
                host=LOOPBACK,
                port=0,
                access_log=False,
                log_level="warning",
                proxy_headers=False,
                ws="websockets-sansio",
                ws_max_size=16384,
                timeout_graceful_shutdown=3,
                limit_concurrency=40,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        stage = "HTTPS"
        try:
            async with asyncio.timeout(45):
                for _ in range(10):
                    if child.poll() is not None or task.done():
                        raise ValueError
                    try:
                        if server.started and await asyncio.to_thread(probe, origin, marker):
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(1)
                else:
                    raise ValueError
                stage = "signed voice webhook, WebSocket or synthetic order"
                await check_order(cfg, app.state.desk)
                if child.poll() is not None or task.done():
                    raise ValueError
        except Exception:
            raise ValueError(f"Check failed at {stage}. Leave Twilio disconnected.") from None
        finally:
            server.should_exit = True
            await task
    print("CONNECTION CHECK PASSED. Synthetic order corrected from $796 to $761.")
    print("Old code rejected. One temporary order verified and discarded. No phone call.")


def run_preflight(voice, origin, child):
    # A Windows socket stays associated with its first completion port across dup().
    # Use a selector here so the pilot can take over on a fresh event loop.
    asyncio.run(preflight(voice, origin, child), loop_factory=asyncio.SelectorEventLoop)


def check_connection():
    """Run only the fictional order and close the tunnel before returning."""
    with reserve() as voice:
        with quick_tunnel(voice.getsockname()[1]) as (origin, child):
            run_preflight(voice, origin, child)
    print("Temporary connection closed.")


def main():
    if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        raise ValueError("Use a private interactive terminal. Redirected input is disabled.")
    print("Cloudflare terms: https://www.cloudflare.com/website-terms/")
    print("CHECK tests a temporary Cloudflare connection with fictional data. No account needed.")
    print("PILOT also prepares one inbound call. Twilio usage can be billable.")
    print("Cloudflare proxies the connection. This launcher never edits Twilio or places calls.")
    choice = input("Read docs/PILOT.md. Type CHECK or PILOT, or press Enter to stop: ")
    if choice not in {"CHECK", "PILOT"}:
        return
    prepare_client()
    if choice == "CHECK":
        check_connection()
        return
    unused(DB)
    with reserve() as voice, reserve() as desk:
        port = voice.getsockname()[1]
        print("Starting a temporary connection and testing a fictional order...")
        with quick_tunnel(port) as (origin, child):
            run_preflight(voice, origin, child)
            print("One caller, one admission, 20 minutes, 4 minutes per call. Keep inputs private.")
            account = read_secret("Account SID")
            number = read_secret("Twilio destination number with + and country code")
            caller = read_secret("Your test phone number with + and country code")
            token = read_secret("Primary Twilio Auth Token")
            if child.poll() is not None:
                raise ValueError("Connection closed. Leave Twilio disconnected.")
            cfg = pilot_settings(DB, origin, account, token, number, caller)
            unused(DB)
            print("Checking the public URL using unsigned HTTP requests only...")
            server = PilotServer(cfg, port, desk.getsockname()[1], child)
            server.run(sockets=[voice, desk])
            if not server.ready:
                raise ValueError("Launch stopped before the private desk was ready.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("Stopped.")
    except ValueError as e:
        print(e)
        sys.exit(1)
    except (OSError, sqlite3.Error, getpass.GetPassWarning):
        print("Private setup failed. Check terminal, storage and port access.")
        sys.exit(1)
    finally:
        print("If connected, restore Twilio's original routing. Check the number in Console.")
