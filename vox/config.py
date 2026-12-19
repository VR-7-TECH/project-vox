"""Environment contract. Local sessions cannot opt in to a billable service from the UI."""

import os
import re
import secrets
from dataclasses import dataclass, field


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

    def __post_init__(self):
        if type(self.call_slots) is not int or not 0 <= self.call_slots <= 10000:
            raise ValueError("Set VOX_CALL_SLOTS to a whole number from 0 through 10000")
        if self.preview and any((self.mic, self.origin, self.account, self.token, self.number)):
            raise ValueError("A public pricing preview cannot enable phone or dictation")
        if self.mic and self.origin:
            raise ValueError("Dictation is limited to local mode")
        if len(self.operator) < 32 or not self.operator.isascii():
            raise ValueError("Generate a random operator key of at least 32 ASCII characters")
        if not re.fullmatch("[0-9]{4}", self.pin):
            raise ValueError("Set a four-digit sandbox PIN")
        if self.origin:
            if not (
                re.fullmatch(r"https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}", self.origin)
                and re.fullmatch("AC[0-9a-fA-F]{32}", self.account)
                and len(self.token) >= 24
                and re.fullmatch(r"\+[1-9]\d{7,14}", self.number)
                and self.pin != "4826"
            ):
                raise ValueError(
                    "Check origin, Twilio credentials, E.164 number and a non-default sandbox PIN"
                )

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
        if os.getenv("VOX_MODE") != "twilio" or not os.getenv("VOX_ORIGIN"):
            raise ValueError("Choose local, preview or twilio with a public VOX_ORIGIN")
        slots = os.getenv("VOX_CALL_SLOTS", "3")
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
        )
