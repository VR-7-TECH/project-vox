"""Exercise the offline Windows form without placing calls or using real credentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from tools import phone_window as ui
from vox.store import Store


class Inputs(unittest.TestCase):
    def test_numbers(self):
        for text in ("(202) 555-0121", "2025550121", "12025550121", "+1 202 555 0121"):
            self.assertEqual(ui.phone(text), "+12025550121")
        self.assertEqual(ui.phone("+44 20 7946 0110"), "+442079460110")
        self.assertEqual(ui.pair("2025550121", "2025550122"), ("+12025550121", "+12025550122"))

    def test_number_mistakes(self):
        for text in ("", "+", "20255", "2025550121x", "+1202555012", "+120255501211", "20255501212025550121"):
            with self.assertRaises(ValueError):
                ui.phone(text)
        with self.assertRaises(ValueError):
            ui.pair("2025550121", "+1 (202) 555-0121")

    def test_credential_errors_do_not_echo_fields(self):
        sid = "AC" + "b"*32
        token = "a"*32
        self.assertEqual(ui.credentials(" " + sid, token + " "), (sid, token))
        for a, b in ((sid, sid), (sid[1:], token), (sid, "secret"), (sid, "x y"*10)):
            with self.assertRaises(ValueError) as error:
                ui.credentials(a, b)
            self.assertNotIn(a, str(error.exception))
            self.assertNotIn(b, str(error.exception))

    def test_known_packages_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            window = root / "Vox-Window"
            self.assertIsNone(ui.find_setup(window, root))
            for name in ("Other", "Vox-Phone-Setup", "Vox-Phone-Setup (1)"):
                old = root / name
                db = old / ui.DB
                db.parent.mkdir(parents=True)
                db.touch()
                (old / "Start-Phone.cmd").touch()
                self.assertEqual(ui.find_setup(window, root), db if name == "Vox-Phone-Setup" else None)

    def test_dial_requires_recent_check(self):
        self.assertTrue(ui.can_dial("verified", 600, 25, 250, 30))
        for state in ("waiting", "used", "unsafe", "error", "cleared", "finished"):
            self.assertFalse(ui.can_dial(state, 600, 25, 250, 30))
        self.assertFalse(ui.can_dial("verified", 600, 25, 301, 30))
        self.assertFalse(ui.can_dial("verified", 600, 25, 250, 66))


@unittest.skipUnless(sys.platform == "win32" or os.getenv("DISPLAY"), "Desktop required")
class WindowsForm(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder).resolve() / "private-pilot.db"
        Store(self.path)
        self.root = tk.Tk()
        self.root.withdraw()
        self.ui = ui.Window(self.root, self.path)
        self.addCleanup(self.shutdown)
        self.root.update_idletasks()

    def shutdown(self):
        self.ui.worker = None
        self.ui.close()

    def boxes(self):
        return [w for row in self.ui.body.winfo_children() for w in row.winfo_children()
                if isinstance(w, tk.Entry)]

    def test_isolated_launcher(self):
        executable = Path(sys.executable)
        if sys.platform == "win32":
            executable = executable.with_name("pythonw.exe")
        subprocess.run([str(executable), "-I", "-B", ui.__file__, "--check"], check=True, timeout=45)

    def test_visible_numbers_and_private_paste(self):
        first, second = self.boxes()
        self.assertEqual(first.cget("show"), "")
        first.insert(0, "2025550121")
        second.insert(0, "2025550121")
        self.ui.account()
        self.assertIn("differ", self.ui.note.get())
        second.delete(0, "end")
        second.insert(0, "2025550122")
        self.ui.account()
        # Windows drops keyboard events aimed at unmapped widgets. Exercise both
        # ways of pasting with the actual form on screen and a fake clipboard.
        self.root.deiconify()
        self.root.update()
        first, second = self.boxes()
        self.assertTrue(first.winfo_ismapped() and second.winfo_ismapped())
        self.assertEqual([box.cget("show") for box in (first, second)], ["*", "*"])
        with patch.object(self.root, "clipboard_get", return_value="AC" + "c"*32), patch.object(self.root, "clipboard_clear") as clear:
            first.event_generate("<<Paste>>")
            self.assertEqual(len(first.get()), 34)
            clear.assert_called_once()
        with patch.object(self.root, "clipboard_get", side_effect=["x"*32, "other"]), patch.object(self.root, "clipboard_clear") as clear:
            button = next(b for b in second.master.winfo_children()
                          if isinstance(b, tk.Button) and b.cget("text") == "Paste")
            button.invoke()
            self.assertEqual(len(second.get()), 32)
            clear.assert_not_called()
        entries = list(self.ui.fields)
        with patch.object(ui, "Session") as session, patch.object(ui.threading, "Thread") as thread:
            self.ui.prepare()
            session.assert_called_once()
            thread.return_value.start.assert_called_once()
            self.assertEqual(thread.call_args.kwargs["args"][2:], ("+12025550121", "+12025550122"))
        self.assertEqual([v.get() for v in entries], ["", ""])
        self.ui.event("error", "Check the original setup.")
        self.ui.event("finished", "")
        self.assertEqual(self.ui.state, "finished")

    def test_one_call_and_shutdown(self):
        window = self.ui
        deadline = time.time() + 600
        window.event("link", ("https://unit.invalid/voice", "1234", deadline, "https://unit.invalid"))
        self.assertEqual(str(window.pin_button["state"]), "disabled")
        with patch.object(self.root, "clipboard_clear"), patch.object(self.root, "clipboard_append") as copied:
            window.copy_link()
            copied.assert_called_once_with("https://unit.invalid/voice")
        window.event("verified", None)
        window.show_pin()
        self.assertIn("1234", window.pin_button["text"])
        window.verified -= 50
        window.refresh()
        self.assertNotIn("1234", window.pin_button["text"])
        self.assertNotIn("ROUTE VERIFIED", window.status["text"])
        window.event("verified", None)
        window.event("used", None)
        window.event("verified", None)
        self.assertEqual(window.state, "used")
        window.event("cleared", None)
        self.assertEqual(str(window.pin_button["state"]), "disabled")
        window.event("finished", "Local result")
        self.assertEqual((window.link, window.pin, window.settings), ("", "", ""))

    def test_expiring_link(self):
        self.ui.event("link", ("https://unit.invalid/voice", "1234", time.time()+298, "https://unit.invalid"))
        self.ui.event("verified", None)
        self.assertEqual(self.ui.state, "unsafe")
        self.assertEqual(str(self.ui.copy_button["state"]), "disabled")
        self.assertEqual(str(self.ui.pin_button["state"]), "disabled")
