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
        root.title("Project Vox   |   One-call setup")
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
        self.error = self.pin = self.settings = ""
        self.dial_until = None
        self.cleanup = "none"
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
        self.label("Use a dedicated, unused US1 line only. Prepare Vox checks your line and starts a Cloudflare test. The next screen lets you connect one billable inbound call. Vox never dials.")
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
        self.cleanup = "none"
        self.dial_until = self.verified = None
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
        self.pin, self.deadline, self.settings = payload
        self.state = "waiting"
        self.page("3 OF 3", "Connect for one call")
        self.status = self.label("Do not dial yet.", RED, 11, True)
        self.timer = self.label("")
        self.instructions = self.label(
            f"Vox will temporarily connect your Twilio number {self.number} in US1. "
            f"Only call from the mobile ending in {self.caller[-4:]}. "
            "Vox will set the incoming voice address and try to remove it after the call or when you stop. "
            "Leave Twilio settings alone while connected. Usage may be billed.", INK, top=8)
        self.label("Keep this window open. Never redial. No recording or SMS.", top=5)
        self.top = self.row()
        self.connect_button = self.button(self.top, "Connect for one call", self.connect, True)
        self.pin_button = self.button(self.top, "Show demo PIN", self.show_pin)
        self.pin_button.configure(state="disabled")
        self.stop_button = self.button(self.top, "Stop", self.close)
        self.refresh()
        self.root.lift()

    def connect(self):
        if (not self.worker or self.stopping or self.state != "waiting"
                or self.deadline - time.time() < 340):
            return
        self.state = "connecting"
        self.cleanup = "pending"
        self.connect_button.configure(state="disabled", text="Connecting")
        self.status.configure(text="Checking Twilio. Do not dial.", fg=RED)
        self.instructions.configure(text="Keep this window open. Wait for the green message before you call.")
        self.worker.connector.connect()

    def dial_ready(self):
        return (self.dial_until is not None and time.monotonic() < self.dial_until
                and can_dial(self.state, self.deadline, self.verified, time.time(), time.monotonic()))

    def show_pin(self):
        if self.state == "used" or self.dial_ready():
            self.pin_button.configure(text="Demo PIN   " + self.pin)
            if hasattr(self, "pin_timer"):
                self.root.after_cancel(self.pin_timer)
            self.pin_timer = self.root.after(12000, self.hide_pin)

    def hide_pin(self):
        if self.pin_button.winfo_exists():
            self.pin_button.configure(text="Show demo PIN")

    def refresh(self):
        if not self.pin or self.stopping:
            return
        remaining = int(self.deadline - time.time())
        if self.state == "verified":
            remaining = min(remaining-300, int(self.dial_until-time.monotonic()))
            if self.dial_ready() and remaining > 0:
                self.heading.configure(text="Ready for one call")
                self.status.configure(text=f"ROUTE VERIFIED    /    Call {self.number} once", fg=TEAL)
                self.pin_button.configure(state="normal")
            else:
                self.heading.configure(text="Checking the connection")
                self.status.configure(text="Do not dial. Waiting for a fresh check.", fg=RED)
                self.instructions.configure(text="If you already tried once, hang up and select Stop. Never redial.")
                self.pin_button.configure(text="Show demo PIN", state="disabled")
        if self.state == "waiting" and remaining < 340:
            self.event("unsafe", None)
        if self.state == "waiting":
            remaining -= 340
        label = {"waiting": "Time to connect", "verified": "Time to dial"}.get(self.state, "Session time left")
        self.timer.configure(text=f"{label}    {max(0, remaining)//60}:{max(0, remaining)%60:02d}")

    def event(self, kind, value):
        if self.stopping and kind not in ("finished", "error", "restoring", "restored", "check_twilio"):
            return
        if kind == "progress":
            self.status.configure(text=value)
        elif kind == "ready":
            self.route(value)
        elif kind == "verified" and self.state in ("connecting", "verified"):
            self.verified, self.dial_until = value
            self.state = "verified"
            self.connect_button.configure(text="Connected", state="disabled")
            self.instructions.configure(text="Use Show demo PIN when prompted. On your phone, say “I need 50 cases of bottled water, "
                                        "20 boxes of cooking oil and 100 kilograms of rice for tomorrow morning. Use the same address.” "
                                        "Choose still water. Accept the split. At $796, change the oil to 18 boxes. "
                                        "Approve only the revised $761 total using its latest keypad code.")
            self.refresh()
        elif kind == "used" and self.state in ("connecting", "verified"):
            self.state = "used"
            self.heading.configure(text="Call admitted")
            self.status.configure(text="Finish this call only. Do not redial.", fg=TEAL)
            self.connect_button.configure(state="disabled", text="Connected")
            self.pin_button.configure(state="normal")
            self.stop_button.configure(text="End test")
            self.instructions.configure(text="Use Show demo PIN if prompted. Ask for still water and accept the split. "
                                        "Before approving $796, say “Wait, change the oil to 18 boxes, keep everything else the same.” "
                                        "Accept the revised split. Check $761 and use only its new approval code. Hang up, then select End test.")
        elif kind in ("unsafe", "restoring", "restored", "check_twilio"):
            self.state = kind
            if kind in ("restoring", "restored", "check_twilio"):
                self.cleanup = kind
            self.heading.configure(text={"unsafe":"Connection stopped", "restoring":"Disconnecting",
                "restored":"Twilio disconnected", "check_twilio":"Check Twilio now"}[kind])
            self.status.configure(text="Do not dial. Keep this window open.", fg=RED)
            if self.pin:
                self.connect_button.configure(state="disabled", text="Stopped")
                self.pin_button.configure(state="disabled", text="Show demo PIN")
                self.instructions.configure(text={"unsafe":"A check failed or the timer ended.",
                    "restoring":"Removing the temporary address and checking Twilio.",
                    "restored":"Vox verified a blank incoming voice address.",
                    "check_twilio":CLEANUP}[kind])
            if kind == "unsafe":
                self.error = "Vox could not confirm readiness or time ran out."
        elif kind == "error":
            self.error = value
            self.state = "error"
            self.status.configure(text="Do not dial. " + value, fg=RED)
        elif kind == "finished":
            needs_cleanup = self.cleanup not in ("none", "restored")
            retry = bool(self.error) and not self.settings and not self.stopping
            self.worker = None
            self.pin = ""
            self.state = "finished"
            title = {"none":"Setup stopped", "restored":"Twilio disconnected"}.get(self.cleanup, "Check Twilio now")
            self.page("SESSION CLOSED", title)
            self.label("Do not dial again. " + self.error, RED, 10, True)
            if needs_cleanup:
                self.label("Automatic cleanup could not be confirmed. " + CLEANUP, INK, 11, True, 10)
            elif self.cleanup == "restored":
                self.label("Vox verified the primary US1 voice address is blank.", TEAL, 10, True, 10)
            if value:
                self.label(value, INK, 10, True, 10)
            row = self.row()
            if needs_cleanup and self.settings:
                self.button(row, "Open Twilio settings", lambda: self.open_url(self.settings), True)
            else:
                self.settings = ""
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
        self.stopping = True
        if self.pin:
            self.connect_button.configure(state="disabled", text="Stopping")
            self.pin_button.configure(state="disabled", text="Show demo PIN")
        self.status.configure(text="Stopping. Wait for the cleanup result. Do not dial.", fg=RED)
        self.worker.stop()


def main():
    root = tk.Tk()
    if sys.argv[1:] == ["--check"]:
        root.withdraw()
        root.update_idletasks()
        root.destroy()
        return
    form = Window(root, find_setup(Path(__file__).resolve().parents[2], Path.home() / "Downloads"))
    try:
        root.mainloop()
    finally:
        if form.worker:
            form.worker.stop()


if __name__ == "__main__":
    main()
