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
from contextlib import ExitStack, closing
from pathlib import Path

import httpx
import uvicorn
from starlette.responses import Response

from tools.connection import (
    RETRYABLE,
    CheckIssue,
    check_local,
    classify,
    inspect_edge,
    probe,
    wait_edge,
)
from tools.line_check import check_order
from tools.phone_route import blank_number, watch_route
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
    try:
        return inspect_edge(client, origin, marker)
    except CheckIssue:
        return False


class PilotServer(uvicorn.Server):
    def __init__(self, cfg, voice, desk, tunnel):
        self.marker = secrets.token_hex(16)
        self.tunnel = tunnel
        self.ready = False
        self.number_sid = None
        self.notify = None
        self.connector = None
        self.check_failure = None
        self.voice_port = voice
        self.settings = cfg
        self.desk_port = desk
        app = create(cfg)
        self.active_calls = app.state.active_calls
        super().__init__(
            uvicorn.Config(
                split_ports(app, voice, desk, self.marker),
                host=LOOPBACK,
                # Reuse the preflight socket with the same I/O model on Windows.
                # A new proactor must not take ownership of the duplicate listener.
                loop="asyncio:SelectorEventLoop",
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

    def run(self, sockets=None):
        # Keep the original bound handles solely as reservations. As in preflight,
        # let asyncio listen on its own copies. On Windows, calling listen on the
        # original after a duplicate has served preflight can raise WinError 10022.
        if not sockets:
            raise ValueError("The private pilot requires reserved loopback ports.")
        with ExitStack() as stack:
            copies = [stack.enter_context(sock.dup()) for sock in sockets]
            return super().run(sockets=copies)

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if not self.started:
            return
        self.probe = asyncio.create_task(self._start_checks())

    async def _start_checks(self):
        """Test the replacement listener directly before testing the remote path."""
        try:
            if self.connector is not None:
                self.notify("progress", "Checking the phone service on this PC. Do not dial.")
                await asyncio.to_thread(check_local, self.voice_port, self.marker)
                if self.should_exit:
                    return
                self.notify("progress", "Checking the phone service through Cloudflare. Do not dial.")
            await self.show_when_ready()
        except Exception as exc:
            # Never leave a hidden failed task waiting for the 20-minute timeout.
            self.check_failure = classify(exc, "PATH")
            self.should_exit = True

    async def show_when_ready(self):
        cfg = self.settings
        code = "PENDING"
        for _ in range(8):
            if self.should_exit:
                return
            if self.tunnel.poll() is not None:
                self.should_exit = True
                if self.notify is not None:
                    self.notify("unsafe", None)
                return
            try:
                if await asyncio.to_thread(probe, cfg.origin, self.marker):
                    break
                raise CheckIssue("PRIVACY")
            except (httpx.HTTPError, CheckIssue, OSError) as exc:
                code = classify(exc)
                if code not in RETRYABLE:
                    self.check_failure = code
                    print(CheckIssue(code))
                    self.should_exit = True
                    return
            await asyncio.sleep(2)
        else:
            self.check_failure = code
            print("Tunnel check failed. Do not connect Twilio. Stop the tunnel and check setup.")
            self.should_exit = True
            return
        if self.should_exit or time.time() >= cfg.pilot_until:
            return
        if self.connector is None:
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
        if self.notify is not None:
            if (not re.fullmatch(r"PN[0-9a-fA-F]{32}", self.number_sid or "")
                    or not ORIGIN.fullmatch(cfg.origin) or self.tunnel.poll() is not None
                    or self.should_exit or cfg.pilot_until - time.time() < 300):
                self.notify("unsafe", None)
                self.should_exit = True
                return
            settings_url = (
                f"https://1console.twilio.com/account/{cfg.account}/us1/senders-hub/"
                f"phone-numbers/{self.number_sid}/configure/voice?tab=emergency-calling-configuration"
            )
            if self.connector is not None:
                self.notify("ready", (cfg.pin, cfg.pilot_until, settings_url))
                await self.connector.manage(self, probe)
                return
            self.notify("link", (cfg.origin + "/voice", cfg.pin, cfg.pilot_until, settings_url))
            await watch_route(self, probe)
            return
        if self.number_sid:
            print("STEP 3 | Link the phone in Twilio. Wait for ROUTE VERIFIED before dialing.")
            print("On the dedicated US1 line, use the primary voice webhook only. Keep HTTP POST.")
        else:
            print("PILOT READY | Waiting for the approved caller. No call confirmed yet.")
        print("HTTP checks passed. Check the browser for Private phone test.")
        print("Keep this screen private. Synthetic buyer PIN:", cfg.pin)
        print("After approval, use POST with this temporary voice webhook:", cfg.origin + "/voice")
        print(
            "Restore Twilio's previous routing BEFORE closing the tunnel. Then press Ctrl+C here.",
            flush=True,
        )

        if self.number_sid:
            print("Waiting for Twilio routing. No phone call yet. Rechecking every 12 seconds.", flush=True)
            await watch_route(self, probe)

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
        stage = "LOCAL"
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        raise CheckIssue("LOCAL")
                    await asyncio.sleep(0.05)
                await asyncio.to_thread(check_local, listener.getsockname()[1], marker)
            print("[1/3] Local service passed. Checking HTTPS for up to 75 seconds...", flush=True)
            stage = "NETWORK"
            await wait_edge(probe, origin, marker, child, task)
            print("[2/3] Private boundary passed. Checking the signed order...", flush=True)
            stage = "ORDER"
            async with asyncio.timeout(35):
                await check_order(cfg, app.state.desk)
            if child.poll() is not None or task.done():
                raise CheckIssue("EXIT")
        except Exception as exc:
            raise CheckIssue(classify(exc, stage)) from None
        finally:
            server.should_exit = True
            await task
    print("[3/3] CONNECTION CHECK PASSED | SYNTHETIC ONLY | No phone call.")
    print("Sample data discarded. This step did not use the telephone network.")


def run_preflight(voice, origin, child):
    # A Windows socket stays associated with its first completion port across dup().
    # Use a selector here so the pilot can take over on a fresh event loop.
    asyncio.run(preflight(voice, origin, child), loop_factory=asyncio.SelectorEventLoop)


def check_connection():
    """Run only the fictional order and close the tunnel before returning."""
    print("Starting Cloudflare. No phone call or Twilio login needed.", flush=True)
    with reserve() as voice:
        with quick_tunnel(voice.getsockname()[1]) as (origin, child):
            run_preflight(voice, origin, child)
    print("Practice order: $796 to $761. Old code rejected. Practice data discarded.")
    print("Temporary connection closed.")
    print("Result: PRACTICE ONLY | No phone call tested. No pilot order saved.")


def check_only():
    """Check-only entry point. No route to pilot mode or account input."""
    print("Project Vox 0.5.8 | Temporary Cloudflare test using fictional orders only.")
    print("Cloudflare terms: https://www.cloudflare.com/website-terms/")
    if input("Type CHECK to start, or press Enter to close: ").strip().upper() != "CHECK":
        print("Cancelled. No tunnel started.")
        return
    try:
        prepare_client()
        check_connection()
    except CheckIssue:
        raise
    except Exception:
        raise ValueError("VOX-CLIENT  Check the Cloudflare installation and connection.") from None


def local_result(path):
    """Only summarize the pilot file. Never create, seed or retry a missing database."""
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            admitted, sessions, placed, cancelled = db.execute("""
                SELECT (SELECT count(*) FROM tickets), count(c.id),
                       count(CASE WHEN o.status='Placed' THEN 1 END),
                       count(CASE WHEN o.status='Cancelled' THEN 1 END)
                FROM calls c LEFT JOIN orders o ON o.call=c.id
                WHERE c.source='Twilio'
            """).fetchone()
    except (sqlite3.Error, OSError, ValueError):
        return "Result: LOCAL PILOT | Records unavailable. Order status unknown."
    return (f"Result: LOCAL PILOT | Admissions {admitted} | Relay sessions {sessions} | "
            f"Placed orders {placed} | Cancelled orders {cancelled} | Carrier unverified")


def main(phone_only=False):
    if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        raise ValueError("Use a private interactive terminal. Redirected input is disabled.")
    print("Cloudflare terms: https://www.cloudflare.com/website-terms/")
    if not phone_only:
        print("CHECK tests a temporary Cloudflare connection with fictional data. No account needed.")
    print("PILOT also prepares one inbound call. Twilio usage can be billable.")
    print("Cloudflare proxies the connection. This launcher never edits Twilio or places calls.")
    if phone_only:
        print("STEP 1 | Phone setup. Do not dial now. Keep this screen private.")
        print("After the connection test, use four hidden inputs on this PC.")
        print("Vox reads only this number's US1 routing from Twilio using your account credential.")
        print("Check the active region in Console. Only continue for US1 and an unused line.")
        choice = input("With approval, type PILOT and press Enter. Press Enter alone to stop: ").strip().upper()
        if choice != "PILOT":
            print("Stopped before phone setup. No call was made.")
            return
    else:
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
            print("STEP 2 | Console Home. No text appears as you enter each value. Press Enter after each.")
            print("Keep all four entries private. Never paste them into chat.")
            account = read_secret("1/4 Twilio Account SID from Home").strip()
            number = read_secret("2/4 Twilio number you will call, + and country code, digits only").strip()
            caller = read_secret("3/4 Your own phone you will call FROM, + and country code, digits only").strip()
            token = read_secret("4/4 Primary Auth Token from API keys & auth tokens").strip()
            if child.poll() is not None:
                raise ValueError("Connection closed. Leave Twilio disconnected.")
            cfg = pilot_settings(DB, origin, account, token, number, caller)
            unused(DB)
            number_sid = None
            if phone_only:
                print("Checking the selected US1 phone number in Twilio. Read only. Do not dial.")
                number_sid = blank_number(cfg)
            print("Checking the public URL using unsigned HTTP requests only...")
            server = PilotServer(cfg, port, desk.getsockname()[1], child)
            server.number_sid = number_sid
            try:
                server.run(sockets=[voice, desk])
            finally:
                if server.ready:
                    print("Keep runtime/private-pilot.db in the original Vox folder.")
                    print("Share only the Result line. Check Twilio Voice Logs separately.")
                    print(local_result(DB), flush=True)
            if not server.ready:
                raise ValueError("Launch stopped before the private desk was ready.")


if __name__ == "__main__":
    only = sys.argv[1:] == ["--check-only"]
    try:
        if only:
            check_only()
        elif sys.argv[1:] in ([], ["--phone"]):
            main(phone_only=sys.argv[1:] == ["--phone"])
        else:
            raise ValueError("Unknown launcher option. Stopped.")
    except (KeyboardInterrupt, EOFError):
        print("Stopped.")
    except ValueError as e:
        print(e)
        sys.exit(1)
    except (OSError, sqlite3.Error, getpass.GetPassWarning):
        print("Private setup failed. Check terminal, storage and port access.")
        sys.exit(1)
    finally:
        if not only:
            print("If connected, restore Twilio's original routing. Check the number in Console.")
