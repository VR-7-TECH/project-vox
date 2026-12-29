"""A single, explicitly requested US1 inbound connection and verified restoration."""
import asyncio
import os
from pathlib import Path
import threading
import time

from tools import phone_route, voice_link
from vox.relay import PILOT_SECONDS, SETUP_SECONDS


def marker(path):
    return Path(path).with_name("vox-restore-pending.txt")


class OneCall:
    """Only the local desktop button can request the temporary route."""

    def __init__(self):
        self.requested = threading.Event()
        self._lock = threading.Lock()
        self._closed = False
        self._owned = False
        self._attempted = False
        self._started = False

    def connect(self):
        self.requested.set()

    def _eligible(self, server, budget=340):
        return (not server.should_exit and server.tunnel.poll() is None and
                server.settings.pilot_until - time.time() >= budget)

    def _start(self, server, probe):
        with self._lock:
            cfg = server.settings
            if (self._closed or self._attempted or not self.requested.is_set()
                    or not self._eligible(server) or not probe(cfg.origin, server.marker)
                    or phone_route.used_slot(cfg.db) or not self._eligible(server)):
                return False
            self._attempted = True
            # No account IDs, phone numbers, URLs, PINs or credentials on disk.
            # Exclusive creation also prevents two desktop windows from arming at once.
            with marker(cfg.db).open("x", encoding="ascii") as note:
                note.write("Vox may still be connected. Do not dial. Check the Twilio US1 primary voice setting.\n")
                note.flush()
                os.fsync(note.fileno())
            self._owned = True
            if phone_route.used_slot(cfg.db) or not self._eligible(server):
                return False
            self._started = voice_link.attach(cfg, server.number_sid)
            return self._started

    def finish(self, server):
        """Run inside the tunnel's lifetime, even on cancellation during a POST."""
        with self._lock:
            self._closed = True
            if not self._owned:
                return
            cfg = server.settings
            server.notify("restoring", None)
            try:
                # A timed-out write may still have been accepted by the provider.
                restored = voice_link.restore(cfg, server.number_sid)
                if restored and not self._started:
                    time.sleep(2)
                    restored = voice_link.restore(cfg, server.number_sid)
                if restored:
                    marker(cfg.db).unlink()
                    self._owned = False
            except Exception:
                pass
            server.notify("check_twilio" if self._owned else "restored", None)

    async def manage(self, server, probe):
        """Run in the pilot event loop. Stop on uncertainty and never re-arm."""
        try:
            while not self.requested.is_set():
                if not self._eligible(server):
                    if not server.should_exit:
                        server.notify("unsafe", None)
                    return
                await asyncio.sleep(0.2)
            if not await asyncio.to_thread(self._start, server, probe):
                if not server.should_exit:
                    server.notify("unsafe", None)
                return
            await self._watch(server, probe)
        except Exception:
            server.notify("unsafe", None)
        finally:
            server.should_exit = True

    async def _watch(self, server, probe):
        cfg, sid = server.settings, server.number_sid
        end = time.monotonic() + 300
        while self._eligible(server, 0):
            if await asyncio.to_thread(phone_route.used_slot, cfg.db):
                server.notify("used", None)
                # Keep the live socket available for the one caller. Allow setup and
                # a short reconnect grace. The relay enforces its own 4-minute cap.
                start = last_active = time.monotonic()
                connected = False
                while self._eligible(server, 0):
                    now = time.monotonic()
                    if server.active_calls:
                        connected = True
                        last_active = now
                    if (now - start > SETUP_SECONDS + PILOT_SECONDS + 5
                            or now - last_active > (12 if connected else SETUP_SECONDS + 1)):
                        return
                    await asyncio.sleep(1)
                return
            if time.monotonic() >= end or not self._eligible(server, 305):
                server.notify("unsafe", None)
                return
            if (await asyncio.to_thread(phone_route.read_route, cfg, sid) != ("matched", sid)
                    or not await asyncio.to_thread(probe, cfg.origin, server.marker)):
                server.notify("unsafe", None)
                return
            if await asyncio.to_thread(phone_route.used_slot, cfg.db):
                continue
            if not self._eligible(server, 300) or time.monotonic() >= end:
                server.notify("unsafe", None)
                return
            server.notify("verified", (time.monotonic(), end))
            # Check the local record frequently. Refresh provider status every 12 s.
            for _ in range(12):
                await asyncio.sleep(1)
                if not self._eligible(server, 0):
                    return
                if time.monotonic() >= end or await asyncio.to_thread(phone_route.used_slot, cfg.db):
                    break
