"""Temporarily set only the pinned US1 number's primary inbound voice URL."""

import re

import httpx

from tools import phone_route
from tools.connection import client_tls
from tools.quick_tunnel import ORIGIN
from vox.config import PHONE_NUMBER


def _post(cfg, sid, url):
    endpoint = (
        f"https://api.twilio.com/2010-04-01/Accounts/{cfg.account}/IncomingPhoneNumbers/{sid}.json"
    )
    try:
        with httpx.Client(
            verify=client_tls(), trust_env=False, follow_redirects=False, timeout=5
        ) as client:
            # Ignore the response body. The independent number lookup verifies the change.
            with client.stream(
                "POST", endpoint, auth=(cfg.account, cfg.token), data={"VoiceUrl": url}
            ) as result:
                return result.status_code == 200
    except (httpx.HTTPError, OSError, ValueError):
        return False


def _change(cfg, sid, *, clear):
    try:
        if not (
            re.fullmatch(r"AC[0-9a-fA-F]{32}", cfg.account)
            and re.fullmatch(r"PN[0-9a-fA-F]{32}", sid)
            and ORIGIN.fullmatch(cfg.origin)
            and PHONE_NUMBER.fullmatch(cfg.number)
            and cfg.token
        ):
            return False
        before = phone_route.read_route(cfg, sid)
        if clear and before == ("blank", sid):
            return True
        if before != ("matched" if clear else "blank", sid):
            return False
        acknowledged = _post(cfg, sid, "" if clear else cfg.origin + "/voice")
        # Never retry a write. A lost acknowledgement can still leave a verified blank.
        if not acknowledged and not clear:
            return False
        return phone_route.read_route(cfg, sid) == ("blank" if clear else "matched", sid)
    except Exception:
        # Keep credentials, remote errors and paths out of the UI.
        return False


def attach(cfg, sid) -> bool:
    """Require a fresh blank and an exact read-back. Always restore, even after failure."""
    return _change(cfg, sid, clear=False)


def restore(cfg, sid) -> bool:
    """Clear only this session's URL. Success requires a verified blank."""
    return _change(cfg, sid, clear=True)
