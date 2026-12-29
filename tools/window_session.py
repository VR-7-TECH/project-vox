"""Background work for a single private Windows pilot. Tk stays on the main thread."""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from tools import private_pilot as pilot
from vox.store import SCHEMA
from tools.one_call import OneCall, marker

_MISSING = "Open the original runtime/private-pilot.db on this PC. Do not start a new pilot."
_INVALID = "Cannot verify the original pilot database. Close other Vox windows and check the file."
_SPENT = "This pilot already admitted a call. Keep the original database and do not redial."
_CLEANUP = "Check Task Manager for the pilot cloudflared process."
_SERVER = "VOX-SERVER | The local phone service stopped. Vox left Twilio unchanged."
_CHECK = "VOX-CHECK | The final connection check did not pass. Vox left Twilio unchanged."
_TUNNEL = "VOX-TUNNEL | The Cloudflare connection closed. Check your internet connection."
_SESSION = "VOX-SESSION | The phone test stopped unexpectedly. Check the disconnection result."
_UNKNOWN = "Result: LOCAL PILOT | Records unavailable. Order status unknown."


class _SlotError(ValueError):
    """Messages constructed here contain no filesystem or database values."""


def check_slot(path: Path):
    """Check the original pilot without calling Store, which would create a missing file."""
    try:
        path = Path(path)
        if (not path.is_absolute() or path.drive.startswith("\\\\")
                or path.name != "private-pilot.db" or not path.is_file()
                or path.resolve(strict=True) != path):
            raise _SlotError(_MISSING)
        if marker(path).exists():
            raise _SlotError("An earlier cleanup is unconfirmed. Do not dial. Check the dedicated US1 number in Twilio and remove only the temporary Vox address if present.")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            # Compare definitions against Vox's own schema, including keys and constraints.
            query = "SELECT type,name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY type,name"
            with closing(sqlite3.connect(":memory:")) as expected:
                expected.executescript(SCHEMA)
                if db.execute(query).fetchall() != expected.execute(query).fetchall():
                    raise _SlotError(_INVALID)
            if (db.execute("SELECT 1 FROM tickets LIMIT 1").fetchone()
                    or db.execute("SELECT 1 FROM calls WHERE source='Twilio' LIMIT 1").fetchone()):
                raise _SlotError(_SPENT)
    except _SlotError:
        raise
    except (sqlite3.Error, OSError, TypeError, ValueError, RuntimeError):
        raise _SlotError(_INVALID) from None


class Session:
    """One worker per run. The desktop button opts into a temporary inbound route."""

    def __init__(self, path: Path, send):
        self.path = path
        self.send = send
        self._stopped = threading.Event()
        self.connector = OneCall()
        self._server = None
        self._child = None
        self._failure = _INVALID

    def stop(self):
        """Signal only. The worker owns socket cleanup and bounded process waits."""
        self._stopped.set()
        server, child = self._server, self._child
        if server is not None:
            server.should_exit = True
        elif child is not None:
            try:
                if child.poll() is None:
                    child.terminate()  # Wake a pending preflight. quick_tunnel also reaps it.
            except OSError:
                pass

    def run(self, account, token, number, caller):
        result = ""
        try:
            if self._stopped.is_set():
                return
            check_slot(self.path)
            self._failure = "Check the Account SID, primary Auth Token and both phone numbers."
            # Validate before opening a tunnel. Only the real connection gets a live deadline.
            pilot.pilot_settings(self.path, "https://precheck.trycloudflare.com",
                                 account, token, number, caller)
            if self._stopped.is_set():
                return
            self._failure = "Cannot open the local ports. Close other Vox windows and try again."
            with pilot.reserve() as voice, pilot.reserve() as desk:
                port = voice.getsockname()[1]
                self._failure = "Check the installed Cloudflare client and your internet connection."
                self.send("progress", "Starting the temporary Cloudflare connection. Do not dial.")
                if self._stopped.is_set():
                    return
                with pilot.quick_tunnel(port) as (origin, child):
                    self._child = child
                    try:
                        self._serve(voice, desk, origin, child, account, token, number, caller)
                    finally:
                        self._child = None
                    self._failure = _CLEANUP
        except _SlotError as exc:
            self.send("error", str(exc))
        except (Exception, SystemExit):
            # Never send exception text, which may contain a URL, local path or credentials.
            if not self._stopped.is_set() or self._failure == _CLEANUP:
                self.send("error", self._failure)
        finally:
            server, self._server = self._server, None
            if server is not None and server.ready:
                try:
                    result = pilot.local_result(self.path)
                except Exception:
                    result = _UNKNOWN
            self.send("finished", result)

    def _serve(self, voice, desk, origin, child, account, token, number, caller):
        if self._stopped.is_set():
            return
        self._failure = "The connection test failed. Keep Twilio disconnected and check the network."
        self.send("progress", "Testing a fictional order. Allow up to two minutes. Do not dial.")
        try:
            pilot.run_preflight(voice, origin, child)
        except pilot.CheckIssue as exc:
            self._failure = str(pilot.CheckIssue(exc.code))
            raise
        if self._stopped.is_set():
            return
        if child.poll() is not None:
            self._failure = _TUNNEL
            raise RuntimeError
        cfg = pilot.pilot_settings(self.path, origin, account, token, number, caller)
        check_slot(self.path)
        self._failure = ("Could not confirm a blank US1 voice route. Check the account, token "
                         "and number. Leave the settings unchanged and do not dial.")
        self.send("progress", "Reading US1 voice settings from Twilio. Do not dial.")
        if self._stopped.is_set():
            return
        sid = pilot.blank_number(cfg)
        if self._stopped.is_set():
            return
        if not sid:
            raise RuntimeError
        self._failure = "Vox could not open the private desk. Leave Twilio disconnected."
        self.send("progress", "Checking the last connection step. Do not dial.")
        check_slot(self.path)
        if self._stopped.is_set():
            return
        if child.poll() is not None:
            self._failure = _TUNNEL
            raise RuntimeError
        server = pilot.PilotServer(cfg, voice.getsockname()[1], desk.getsockname()[1], child)
        server.number_sid = sid
        server.notify = self.send
        server.connector = self.connector
        self._server = server
        if self._stopped.is_set():
            return
        self._failure = _SERVER
        try:
            server.run(sockets=[voice, desk])
            if self._stopped.is_set():
                return
            if child.poll() is not None:
                self._failure = _TUNNEL
                raise RuntimeError
            if not server.ready:
                self._failure = _CHECK
                if isinstance(server.check_failure, str):
                    self._failure = str(pilot.CheckIssue(server.check_failure))
                raise RuntimeError
        finally:
            if self.connector.requested.is_set() and self._failure != _TUNNEL:
                self._failure = _SESSION
            self.connector.finish(server)
