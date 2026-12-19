"""Vox entry point. Never auto-open a public or unbound address."""

import asyncio
import os
import webbrowser

import uvicorn

from vox.config import Settings
from vox.server import create


class VoxServer(uvicorn.Server):
    def __init__(self, settings, port):
        self.settings = settings
        host = "0.0.0.0" if settings.origin or settings.preview else "127.0.0.1"
        super().__init__(
            uvicorn.Config(
                create(settings),
                host=host,
                port=port,
                workers=1,
                access_log=False,
                proxy_headers=False,
                ws="websockets-sansio",
                ws_max_size=16384,
            )
        )

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if not self.started or self.settings.origin or self.settings.preview:
            return
        port = self.servers[0].sockets[0].getsockname()[1]
        url = f"http://127.0.0.1:{port}/#key={self.settings.operator}"
        print(
            "Local demo only. No Twilio calls. Keep this window open. Press Ctrl+C to stop.",
            flush=True,
        )
        if os.getenv("VOX_OPEN") == "1":
            try:
                if await asyncio.to_thread(webbrowser.open_new_tab, url):
                    print(
                        "Opening your browser. If the desk stays closed, restart with python run.py.",
                        flush=True,
                    )
                    return
            except (OSError, webbrowser.Error):
                pass
        print(
            f"Open this private local link in your browser. Do not share it.\n{url}\n", flush=True
        )


if __name__ == "__main__":
    VoxServer(Settings.env(), int(os.getenv("PORT", "8787"))).run()
