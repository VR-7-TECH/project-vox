"""All processes and banners are simulated. No executable or internet access is needed."""

import hashlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from tools import quick_tunnel as tunnel

URL = "https://sample-pilot-address.trycloudflare.com"
BANNER = "2026-06-30T00:00:00Z INF |  " + URL + "      |\r\n"


class QuickTunnel(unittest.TestCase):
    def setUp(self):
        self.spawn = self.enterContext(patch.object(subprocess, "Popen"))
        self.child = self.spawn.return_value
        self.child.poll.return_value = None
        self.child.stdout = io.StringIO("INF Requesting a tunnel\n" + BANNER + "trailing log\n")
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.exe = self.home / "ProjectVox" / "cloudflared.exe"
        self.exe.parent.mkdir()
        self.exe.touch()
        self.enterContext(patch.object(tunnel, "EXE_SHA256", hashlib.sha256(b"").hexdigest()))
        env = {
            "USERPROFILE": str(self.home),
            "LOCALAPPDATA": str(self.home),
            "SystemRoot": str(self.home),
            "TUNNEL_TOKEN": "private",
            "TWILIO_AUTH_TOKEN": "private",
            "VOX_OPERATOR": "private",
            "HTTPS_PROXY": "private",
            "PATH": str(self.home),
        }
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(tunnel.sys, "platform", "win32"))

    def rejected(self, port=4040):
        with self.assertRaises(ValueError) as failure, tunnel.quick_tunnel(port):
            self.fail("Unusable tunnel accepted")
        self.assertNotIn("private", str(failure.exception))

    def test_exact_loopback_command_and_minimal_environment(self):
        with tunnel.quick_tunnel(41234) as (origin, child):
            self.assertEqual(origin, URL)
            self.assertIs(child, self.child)
            child.terminate.assert_not_called()
            args, options = self.spawn.call_args
            self.assertEqual(args[0], [str(self.exe), "tunnel", "--url", "http://127.0.0.1:41234"])
            self.assertEqual(set(options["env"]), {"SystemRoot", "USERPROFILE"})
            self.assertIs(options["shell"], False)
            self.assertEqual(options["cwd"], str(self.exe.parent))
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            self.assertEqual(options["stdout"], subprocess.PIPE)
            self.assertEqual(options["stderr"], subprocess.STDOUT)
        self.assertTrue(child.stdout.closed)
        child.terminate.assert_called_once()
        child.wait.assert_called_once()

    def test_msi_paths_preferred_over_portable(self):
        exe = self.home / "cloudflared" / "cloudflared.exe"
        exe.parent.mkdir()
        exe.touch()
        for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            with patch.dict(os.environ, {name: str(self.home)}):
                self.assertEqual(tunnel._installation(), exe)
        self.spawn.assert_not_called()

    def test_reject_path_search_and_relative_locations(self):
        self.exe.rename(self.home / "cloudflared.exe")
        os.environ["LOCALAPPDATA"] = "."
        self.rejected()
        self.spawn.assert_not_called()

    def test_reject_existing_user_configs(self):
        for name in (".cloudflared", "cloudflare-warp", ".cloudflare-warp"):
            (self.home / name).mkdir()
            for ext in ("yaml", "yml"):
                config = self.home / name / ("config." + ext)
                config.touch()
                self.rejected()
                config.unlink()
        self.spawn.assert_not_called()

    def test_reject_invalid_ports_before_launch(self):
        for port in (0, -1, 65536, "4040", True):
            self.rejected(port)
        self.spawn.assert_not_called()

    def test_only_accept_valid_hostname_in_banner(self):
        invalid = [
            URL + suffix for suffix in (".example", ":443", "/", "?token=private", "#x", "@other")
        ] + [
            URL.replace("https:", "http:"),
            URL.replace("sample", "nested.other"),
            URL.replace("sample", "a" * 64),
            URL.replace("sample", "-leading"),
        ]
        self.child.stdout = io.StringIO(
            "ERR private " + URL + "\n" + "".join(BANNER.replace(URL, s) for s in invalid)
        )
        self.rejected()
        self.child.terminate.assert_called_once()

    def test_refuse_child_already_exited(self):
        self.child.poll.return_value = 1
        self.rejected()
        self.child.terminate.assert_not_called()
        self.child.wait.assert_called_once()

    def test_sanitize_start_error(self):
        self.spawn.side_effect = OSError("private")
        self.rejected()

    def test_timeout_kills_stuck_child(self):
        self.child.wait.side_effect = [subprocess.TimeoutExpired("private", 3), 0]
        with patch.object(tunnel.Future, "result", side_effect=TimeoutError) as waiting:
            self.rejected()
        waiting.assert_called_once_with(timeout=30)
        self.child.terminate.assert_called_once()
        self.child.kill.assert_called_once()
        self.assertEqual(self.child.wait.call_count, 2)

    def test_interrupt_inside_context_stops_child(self):
        with self.assertRaises(KeyboardInterrupt), tunnel.quick_tunnel(4040):
            raise KeyboardInterrupt
        self.child.terminate.assert_called_once()
        self.child.wait.assert_called_once()

    def test_verified_download_only_on_request(self):
        self.exe.unlink()
        payload = b"harmless test fixture"
        response = httpx.Response(
            200, content=payload, request=httpx.Request("GET", tunnel.DOWNLOAD)
        )
        with (
            patch.object(tunnel, "EXE_SHA256", hashlib.sha256(payload).hexdigest()),
            patch.object(tunnel.httpx, "stream") as download,
            patch("builtins.input", return_value="GET") as prompt,
        ):
            download.return_value.__enter__.return_value = response
            self.assertEqual(tunnel.prepare_client(), self.exe)
            self.assertEqual(self.exe.read_bytes(), payload)
            self.assertEqual(tunnel.prepare_client(), self.exe)
            prompt.assert_called_once()
            download.assert_called_once()
            self.spawn.assert_not_called()

    def test_cancel_download(self):
        self.exe.unlink()
        with (
            patch.object(tunnel.httpx, "stream") as download,
            patch("builtins.input", return_value=""),
            self.assertRaisesRegex(ValueError, "cancelled"),
        ):
            tunnel.prepare_client()
        download.assert_not_called()
        self.assertFalse(self.exe.exists())

    def test_bad_download_never_installed(self):
        self.exe.unlink()
        with (
            patch.object(tunnel.httpx, "stream") as download,
            self.assertRaisesRegex(ValueError, "checksum"),
        ):
            download.return_value.__enter__.return_value = httpx.Response(
                200, content=b"wrong", request=httpx.Request("GET", tunnel.DOWNLOAD)
            )
            tunnel.install_client(self.home)
        self.assertEqual(list(self.exe.parent.iterdir()), [])
        self.spawn.assert_not_called()

    def test_wrong_existing_client_preserved_and_blocked(self):
        self.exe.write_bytes(b"wrong")
        with (
            patch.object(tunnel.httpx, "stream") as download,
            self.assertRaisesRegex(ValueError, "checksum"),
        ):
            tunnel.prepare_client()
        download.assert_not_called()
        self.rejected()
        self.assertEqual(self.exe.read_bytes(), b"wrong")
        self.spawn.assert_not_called()
