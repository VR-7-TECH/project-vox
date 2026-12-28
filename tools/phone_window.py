"""Local Windows form to resume an existing, unused Vox phone setup."""

import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser

if __name__ == "__main__":
    # pythonw has no console. Uvicorn and the connection diagnostics need streams.
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.window_session import Session, check_slot
from vox.config import PHONE_NUMBER

INK = "#142843"
BLUE = "#164bd3"
GRAY = "#466077"
TEAL = "#006749"
RED = "#a92927"
WHITE = "#ffffff"
PAPER = "#eef3fa"
CLEANUP = "Remove only the temporary primary voice URL in US1. Save and reopen to check it is blank."
DB = Path("app/runtime/private-pilot.db")


def find_setup(window_root, downloads):
    """Only examine the expected package locations. Never execute another copy."""
    folders = {window_root, window_root.parent}
    for parent in {window_root.parent, downloads}:
        try:
            folders.update(parent.glob("Vox-Phone-Setup*"))
        except OSError:
            pass
    choices = {folder / DB for folder in folders
               if (folder / "Start-Phone.cmd").is_file() and (folder / DB).is_file()}
    return choices.pop() if len(choices) == 1 else None


def phone(value):
    value = re.sub(r"[ ().-]", "", value.strip())
    if re.fullmatch("[0-9]{10}", value):
        value = "+1" + value
    elif re.fullmatch("1[0-9]{10}", value):
        value = "+" + value
    if not PHONE_NUMBER.fullmatch(value) or (value.startswith("+1") and len(value) != 12):
        raise ValueError("Use 10 US digits, or + and the full country code and number.")
    return value


def pair(first, second):
    number, caller = phone(first), phone(second)
    if number == caller:
        raise ValueError("Use your own mobile in the second box. The two numbers must differ.")
    return number, caller


def credentials(sid, token):
    sid, token = sid.strip(), token.strip()
    if not re.fullmatch("AC[0-9a-fA-F]{32}", sid):
        raise ValueError("Copy the full Account SID from Home. It begins with AC and has 34 characters.")
    if not re.fullmatch(r"[!-~]{24,128}", token) or token == sid:
        raise ValueError("Copy the primary Auth Token from Twilio. Keep your password private.")
    return sid, token


def can_dial(state, deadline, verified, now, tick):
    return (state == "verified" and deadline - now >= 300
            and verified is not None and 0 <= tick - verified <= 40)


class Window:
    def __init__(self, root, path=None):
        self.root = root
        root.title("Project Vox   |   Private phone setup")
        root.configure(bg=WHITE)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self.fail_closed
        self.width = int(root.winfo_fpixels("1i") * 5.5)
        self.body = tk.Frame(root, padx=23, pady=17, bg=WHITE)
        self.body.pack(fill="both", expand=True)
        self.events = queue.SimpleQueue()
        self.worker = None
        self.state = "idle"
        self.verified = None
        self.deadline = 0
        self.error = self.link = self.pin = self.settings = ""
        self.path = None
        self.number = self.caller = ""
        self.fields = []
        self.stopping = False
        self.timer_id = self.root.after(200, self.pump)
        self.load(path)

    def fail_closed(self, *_):
        if self.worker:
            self.worker.stop()
        messagebox.showerror("Vox paused", "Do not dial. If connected, " + CLEANUP, parent=self.root)
        self.root.destroy()

    def page(self, step, title):
        for var in self.fields:
            var.set("")
        self.fields = []
        for child in self.body.winfo_children():
            child.destroy()
        self.label("PROJECT VOX     /     " + step, BLUE, 9, True)
        self.heading = self.label(title, INK, 17, True, 4)
        self.note = tk.StringVar(master=self.root)

    def label(self, text, color=GRAY, size=10, bold=False, top=0):
        widget = tk.Label(self.body, text=text, fg=color, bg=WHITE,
                          font=("Segoe UI", size, "bold" if bold else "normal"),
                          justify="left", anchor="w", wraplength=self.width)
        widget.pack(fill="x", pady=(top, 0))
        return widget

    def row(self):
        row = tk.Frame(self.body, bg=WHITE)
        row.pack(fill="x", pady=(9, 1))
        return row

    def button(self, row, text, command, primary=False):
        button = tk.Button(row, text=text, command=command, bg=BLUE if primary else PAPER,
                           fg=WHITE if primary else INK, activebackground="#d3e2ff",
                           activeforeground=INK, bd=0, padx=12, pady=6, cursor="hand2",
                           font=("Segoe UI", 10, "bold"), relief="flat")
        button.pack(side="left", padx=(0, 7))
        return button

    def hint(self):
        self.label("", RED, 10, True, 5).configure(textvariable=self.note)

    def load(self, path):
        reason = "Keep the original Vox-Phone-Setup folder. Choose Start-Phone in that folder to locate the saved setup."
        if path is not None:
            try:
                check_slot(path)
            except ValueError as exc:
                reason = str(exc)
            else:
                self.path = path
                self.numbers()
                return
        self.page("LOCAL CHECK", "Find the original setup")
        self.label(reason, RED, 10, True)
        self.label("Do not start a second copy or make a call. Vox will only read the existing setup here.", top=7)
        row = self.row()
        if path is None:
            self.button(row, "Find Start-Phone", self.choose, True)
        self.button(row, "Close", self.close)

    def choose(self):
        selection = filedialog.askopenfilename(parent=self.root, title="Select the original Start-Phone",
                                              filetypes=[("Vox launcher", "Start-Phone.cmd")])
        if selection:
            file = Path(selection)
            path = file.parent / DB
            self.load(path if file.name.lower() == "start-phone.cmd" and path.is_file() else None)

    def field(self, label, value="", mask=False):
        self.label(label, INK, 10, True, 8)
        row = self.row()
        var = tk.StringVar(master=self.root, value=value)
        self.fields.append(var)
        box = tk.Entry(row, textvariable=var, exportselection=False, width=19,
                       font=("Segoe UI", 12), relief="solid", bd=1, fg=INK,
                       show="*" if mask else "")
        box.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        count = self.label("", GRAY, 9)

        def update(*_):
            text = var.get().strip()
            if mask:
                count.configure(text=f"{len(text)} characters entered" if text else "Empty")
            else:
                digits = sum(ch in "0123456789" for ch in text)
                count.configure(text=f"{digits} digits entered" if digits else "Enter your number here")
        var.trace_add("write", update)
        update()

        def paste(event=None):
            try:
                raw = self.root.clipboard_get()
                if len(raw) > 140 or "\n" in raw.strip() or "\r" in raw.strip():
                    self.note.set("Copy a single value and try again.")
                    return "break"
                var.set(raw.strip())
                self.note.set("")
                if mask and raw and self.root.clipboard_get() == raw:
                    self.root.clipboard_clear()
            except tk.TclError:
                self.note.set("Copy the value again, then choose Paste.")
            return "break"

        self.button(row, "Paste", paste)
        self.button(row, "Clear", lambda: (var.set(""), box.focus_set()))
        box.bind("<<Paste>>", paste)
        if len(self.fields) == 1:
            box.focus_set()
        return box

    def numbers(self):
        self.page("1 OF 3", "Phone numbers")
        self.label("Type 10 digits for a US number. Vox adds +1. For other countries, include + and the country code.")
        self.field("Twilio number you will call", self.number)
        self.field("Your mobile number you will call from", self.caller)
        self.hint()
        self.button(self.row(), "Continue", self.account, True)
        self.label("Keep this window private. No call starts here.", top=9)

    def account(self):
        try:
            self.number, self.caller = pair(*(v.get() for v in self.fields))
        except ValueError as exc:
            self.note.set(str(exc))
            return
        self.page("2 OF 3", "Twilio account")
        self.label("In Twilio Console, copy one item at a time. Paste each here. Stars hide the text and the count shows it arrived.")
        self.field("Account SID   /   Home", mask=True)
        self.field("Primary Auth Token   /   API keys & auth tokens", mask=True)
        self.hint()
        self.label("Use a dedicated, unused US1 line only. Vox checks its settings with Twilio. Cloudflare proxies this test. One inbound call may be billed. Vox never dials or edits Twilio.")
        row = self.row()
        self.button(row, "Prepare Vox", self.prepare, True)
        self.button(row, "Open Twilio", lambda: self.open_url("https://console.twilio.com/"))
        self.button(row, "Back", self.numbers)

    def prepare(self):
        if self.worker:
            return
        try:
            sid, token = credentials(*(v.get() for v in self.fields))
        except ValueError as exc:
            self.note.set(str(exc))
            return
        self.error = ""
        self.stopping = False
        self.state = "preparing"
        self.page("3 OF 3", "Checking the connection")
        self.status = self.label("Keep this window open. Do not dial.")
        self.button(self.row(), "Stop", self.close)
        self.worker = Session(self.path, lambda k, v: self.events.put((k, v)))
        threading.Thread(target=self.worker.run, args=(sid, token, self.number, self.caller),
                         name="Vox-Session", daemon=False).start()

    def open_url(self, url):
        try:
            if webbrowser.open_new_tab(url):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showwarning("Twilio", "Open Twilio Console in your browser.", parent=self.root)

    def route(self, payload):
        self.link, self.pin, self.deadline, self.settings = payload
        self.state = "waiting"
        self.page("3 OF 3", "Connect the Twilio number")
        self.status = self.label("Wait for ROUTE VERIFIED. Do not dial.", RED, 11, True)
        self.timer = self.label("")
        row = self.row()
        self.button(row, "Open number settings", lambda: self.open_url(self.settings))
        self.copy_button = self.button(row, "Copy webhook", self.copy_link, True)
        self.instructions = self.label(
            "1. In Twilio open Voice and emergency address > Edit configuration details > United States (US1).\n"
            "2. Copy the webhook here. Paste it into the empty primary voice URL. Keep HTTP POST. Save.\n"
            "3. Return here and wait. Checks run every 12 seconds.", INK, top=10)
        self.label("After hangup, remove the temporary URL and save. No redial.", top=6)
        row = self.row()
        self.pin_button = self.button(row, "Show demo PIN", self.show_pin)
        self.pin_button.configure(state="disabled")
        self.button(row, "Stop", self.close)
        self.refresh()

    def copy_link(self):
        if self.state != "waiting" or self.deadline - time.time() < 300 or self.stopping:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.link)
            self.copy_button.configure(text="Copied")
        except tk.TclError:
            self.status.configure(text="Copy failed. Try Copy webhook again. Do not dial.", fg=RED)

    def show_pin(self):
        if self.state == "used" or can_dial(self.state, self.deadline, self.verified, time.time(), time.monotonic()):
            self.pin_button.configure(text="Demo PIN   " + self.pin)
            if hasattr(self, "pin_timer"):
                self.root.after_cancel(self.pin_timer)
            self.pin_timer = self.root.after(12000, self.hide_pin)

    def hide_pin(self):
        if self.pin_button.winfo_exists():
            self.pin_button.configure(text="Show demo PIN")

    def refresh(self):
        if not self.link or self.stopping:
            return
        remaining = int(self.deadline - time.time())
        self.timer.configure(text=f"Session time left    {max(0, remaining)//60}:{max(0, remaining)%60:02d}")
        good = can_dial(self.state, self.deadline, self.verified, time.time(), time.monotonic())
        if self.state in ("waiting", "verified") and remaining < 300:
            self.event("unsafe", None)
            return
        if self.state == "verified":
            if good:
                self.status.configure(text="ROUTE VERIFIED    /    One approved call only.", fg=TEAL)
            else:
                self.heading.configure(text="Checking the route")
                self.status.configure(text="Waiting for a fresh check. Do not dial.", fg=RED)
                self.instructions.configure(text="Wait here. If you already made an attempt, never redial. " + CLEANUP)
        if not good and self.state != "used":
            self.pin_button.configure(text="Show demo PIN", state="disabled")

    def event(self, kind, value):
        if self.stopping and kind not in ("finished", "error"):
            return
        if kind == "progress":
            self.status.configure(text=value)
        elif kind == "link":
            self.route(value)
        elif kind == "verified" and self.state in ("waiting", "verified"):
            self.verified = time.monotonic()
            self.state = "verified"
            self.heading.configure(text="Twilio connected")
            self.copy_button.configure(state="disabled")
            self.pin_button.configure(state="normal")
            self.instructions.configure(text="Call from the mobile you entered, once only. Use Show demo PIN for the keypad. "
                                        "Order 50 cases of still water, 20 boxes of cooking oil and 100 kg of rice for tomorrow morning. "
                                        "Accept the split, then change the oil to 18 boxes. Check the revised total before approval.")
            self.refresh()
        elif kind in ("cleared", "unsafe", "used") and self.link:
            self.state = kind
            self.heading.configure(text={"cleared": "Route cleared", "unsafe": "Stop and check Twilio",
                                         "used": "Admission recorded"}[kind])
            self.status.configure(text="Do not dial again.", fg=RED)
            self.copy_button.configure(state="disabled")
            self.instructions.configure(text={"cleared": "The US1 primary URL is blank. After hangup, select Stop to see the local result.",
                "unsafe": "Readiness could not be confirmed. " + CLEANUP,
                "used": "Finish this call only. After hangup, " + CLEANUP}[kind])
            if kind != "used":
                self.pin_button.configure(state="disabled", text="Show demo PIN")
            else:
                self.pin_button.configure(state="normal")
        elif kind == "error":
            self.error = value
            self.state = "error"
            self.status.configure(text="Do not dial. " + value, fg=RED)
        elif kind == "finished":
            needs_cleanup = bool(self.link) and self.state != "cleared"
            retry = bool(self.error) and not self.link and not self.stopping
            self.worker = None
            self.link = self.pin = self.settings = ""
            self.state = "finished"
            self.page("SESSION CLOSED", "Check Twilio" if needs_cleanup else "Setup stopped")
            self.label("Do not dial. " + self.error, RED, 10, True)
            if needs_cleanup:
                self.label(CLEANUP, INK, 11, True, 10)
            if value:
                self.label(value, INK, 10, True, 10)
            row = self.row()
            if retry:
                self.button(row, "Review entries", lambda: self.load(self.path), True)
            self.button(row, "Close", self.close)

    def pump(self):
        while not self.events.empty():
            self.event(*self.events.get_nowait())
        self.refresh()
        self.timer_id = self.root.after(200, self.pump)

    def close(self):
        if not self.worker:
            self.root.after_cancel(self.timer_id)
            if hasattr(self, "pin_timer"):
                self.root.after_cancel(self.pin_timer)
            self.root.destroy()
            return
        if self.stopping:
            return
        if self.link and self.state != "cleared" and not messagebox.askokcancel(
                "Stop Vox?", "If you added a webhook, clear it and save in Twilio. "
                "Select Cancel to keep Vox running. OK stops Vox now.", parent=self.root):
            return
        if self.worker is None:
            return
        self.stopping = True
        if self.link:
            self.copy_button.configure(state="disabled")
            self.pin_button.configure(state="disabled", text="Show demo PIN")
        self.status.configure(text="Stopping the connection. Do not dial.", fg=RED)
        self.worker.stop()


def main():
    root = tk.Tk()
    if sys.argv[1:] == ["--check"]:
        root.withdraw()
        root.update_idletasks()
        root.destroy()
        return
    Window(root, find_setup(Path(__file__).resolve().parents[2], Path.home() / "Downloads"))
    root.mainloop()


if __name__ == "__main__":
    main()
