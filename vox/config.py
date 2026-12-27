"""Environment contract. Local sessions cannot opt in to a billable service from the UI."""

import os
import re
import secrets
import time
from dataclasses import dataclass, field

PHONE_NUMBER = re.compile(r"\+[1-9][0-9]{7,14}")
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _valid_origin(origin: str) -> bool:
    # The exact origin is signed. Reject pasted paths and whitespace without rewriting it.
    host = origin.removeprefix("https://")
    if host == origin or len(host) > 253:
        return False
    labels = host.split(".")
    return (
        len(labels) >= 2
        and re.fullmatch("[A-Za-z]{2,63}", labels[-1]) is not None
        and all(HOST_LABEL.fullmatch(label) for label in labels[:-1])
    )


@dataclass(frozen=True)
class Settings:
    db: str
    operator: str = field(repr=False)
    pin: str = field(repr=False, default="4826")
    origin: str = ""
    account: str = field(repr=False, default="")
    token: str = field(repr=False, default="")
    number: str = field(repr=False, default="")
    mic: bool = False
    preview: bool = False
    call_slots: int = 3
    pilot_from: str = field(repr=False, default="")
    pilot_until: int = 0

    def __post_init__(self):
        if type(self.call_slots) is not int or not 0 <= self.call_slots <= 10000:
            raise ValueError("Set VOX_CALL_SLOTS to a whole number from 0 through 10000")
        if self.pilot_from or self.pilot_until:
            if not (
                self.origin
                and self.call_slots <= 1
                and type(self.pilot_until) is int
                and 0 < self.pilot_until <= time.time() + 1800
                and PHONE_NUMBER.fullmatch(self.pilot_from)
                and self.pilot_from != self.number
            ):
                raise ValueError("Check the pilot caller, slot count and 30-minute UTC deadline")
        if self.preview and any((self.mic, self.origin, self.account, self.token, self.number)):
            raise ValueError("A public pricing preview cannot enable phone or dictation")
        if self.mic and self.origin:
            raise ValueError("Dictation is limited to local mode")
        if not re.fullmatch(r"[!-~]{32,}", self.operator):
            raise ValueError("Set VOX_OPERATOR to at least 32 visible ASCII characters")
        if not re.fullmatch("[0-9]{4}", self.pin):
            raise ValueError("Set a four-digit sandbox PIN")
        if self.origin:
            if not _valid_origin(self.origin):
                raise ValueError("Set VOX_ORIGIN to https:// followed by the host name only")
            if not re.fullmatch("AC[0-9a-fA-F]{32}", self.account):
                raise ValueError("Check TWILIO_ACCOUNT_SID")
            if not re.fullmatch(r"[!-~]{24,}", self.token):
                raise ValueError("Check TWILIO_AUTH_TOKEN for missing or invalid characters")
            if not PHONE_NUMBER.fullmatch(self.number):
                raise ValueError("Set TWILIO_NUMBER to an E.164 number using ASCII digits")
            if self.pin == "4826":
                raise ValueError("Set a non-default sandbox PIN")

    @classmethod
    def env(cls):
        db = os.getenv("VOX_DB", "runtime/desk.db")
        if os.getenv("VOX_MODE", "local") == "local":
            return cls(
                db,
                os.getenv("VOX_OPERATOR") or secrets.token_urlsafe(32),
                mic=os.getenv("VOX_MIC") == "1",
            )
        if os.getenv("VOX_MODE") == "preview":
            return cls(db, secrets.token_urlsafe(32), preview=True, call_slots=0)
        mode = os.getenv("VOX_MODE")
        if mode not in {"twilio", "pilot"} or not os.getenv("VOX_ORIGIN"):
            raise ValueError("Choose local, preview, pilot or twilio with a public VOX_ORIGIN")
        pilot = mode == "pilot"
        caller = os.getenv("VOX_PILOT_FROM", "")
        deadline = os.getenv("VOX_PILOT_UNTIL", "")
        if pilot:
            if not caller or not re.fullmatch("[1-9][0-9]{9}", deadline):
                raise ValueError("Pilot mode needs VOX_PILOT_FROM and VOX_PILOT_UNTIL in seconds")
        elif caller or deadline:
            raise ValueError("Remove pilot restrictions explicitly before switching to twilio")
        slots = os.getenv("VOX_CALL_SLOTS", "1" if pilot else "3")
        if not re.fullmatch(r"0|[1-9][0-9]{0,4}", slots):
            raise ValueError("Invalid VOX_CALL_SLOTS")
        return cls(
            db,
            os.environ["VOX_OPERATOR"],
            os.environ["VOX_PIN"],
            os.environ["VOX_ORIGIN"],
            os.environ["TWILIO_ACCOUNT_SID"],
            os.environ["TWILIO_AUTH_TOKEN"],
            os.environ["TWILIO_NUMBER"],
            call_slots=int(slots),
            pilot_from=caller,
            pilot_until=int(deadline) if pilot else 0,
        )
