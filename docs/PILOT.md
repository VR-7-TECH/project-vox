# One private test call on Windows 11

## Start with the free check

1. Download the source ZIP from [GitHub](https://github.com/VR-7-TECH/project-vox) using **Code → Download ZIP**. If you already have the latest ZIP, use that one. In File Explorer right-click the ZIP, choose **Extract All** and open the folder containing **run.py**.
2. Double-click **Check-Pilot.cmd**. The first run needs internet access to install the pinned Python packages from PyPI in a separate folder. No Twilio login, tunnel, microphone or phone call is needed. A normal run ends with **LOCAL CHECK PASSED**. Optional tests can skip if OpenSSL or PocketSphinx is absent.
3. If Python is missing, follow [Start on Windows 11](../README.md#start-on-windows-11). If you prefer PowerShell, open the extracted folder in File Explorer, type `powershell` in the address bar and press Enter. Run `py -3.12 --version` and then `.\Check-Pilot.cmd`. A setup error is a reason to stop. Share only a redacted error line if you need help. Keep all security settings enabled.

## Check the internet connection without a phone call

1. Read the [Cloudflare Quick Tunnel guide](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) and [Cloudflare terms](https://www.cloudflare.com/website-terms/). The optional check opens a temporary public connection to two voice endpoints on your laptop. Cloudflare processes network metadata and fictional order messages. Keep your laptop awake and online. No Cloudflare account or domain is needed.
2. Open **Check-Connection.cmd** in the extracted folder. This installs the pinned packages if needed and offers only the connection check. Type **CHECK** and press Enter. Leave the prompt empty to cancel. If you already have version 0.5.7, extract this release to a new folder first. Keep any existing pilot database private. This path never asks for your phone, a PIN, a password, your Account SID or an Auth Token.
3. If the Cloudflare program is missing on your x64 Windows PC, type **GET** and press Enter to download the official [2026.12.2 release](https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2). Vox verifies the published SHA-256 checksum before saving the executable under `%LOCALAPPDATA%\ProjectVox`. No Windows service, password or elevation is required. A different file there is never overwritten. To remove this copy after closing Vox, open that folder and delete only the cloudflared.exe you added.
4. Watch the three stages. The HTTPS check can wait up to 75 seconds while the temporary address becomes ready. Only the unsigned readiness checks can retry. Wait for **CONNECTION CHECK PASSED**, the change from **$796 to $761** and **Temporary connection closed**. Close the window. Only share those success lines or the short error, never a full screenshot with personal details. The check exercises signed HTTPS, a secure WebSocket, typed speech events, keypad messages, stale-code refusal, order totals, a local receipt and audit verification. The test app discards its temporary database. There is no carrier call, no real customer, no payment and no change to Twilio.
5. If the download is blocked, use [Cloudflare downloads](https://developers.cloudflare.com/tunnel/downloads/) → **Windows → MSI → 64-bit** and use the official installation location. Verify the publisher first. The launcher checks the cloudflared folder under Program Files before the portable location. It trusts a system installation you provision. Stop if you see an unexpected publisher or an existing cloudflared config. Do not disable security software, delete configurations or change certificate settings.

**Stop here until a phone test is authorized.** Rental and provider charges are separate. A passing check cannot prove live recognition, credentials, real telephone access or a billing limit.

### If the check stops

Only share the final **VOX-** code. Keep all personal details, links and logs private. Do not edit Twilio or call the line. The previous generic HTTPS message cannot identify the cause. A new [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) may take time to start. [Cloudflare troubleshooting](https://developers.cloudflare.com/tunnel/troubleshooting/) explains why a running client alone does not prove the origin works.

| Final code | Meaning and action |
|---|---|
| VOX-CLIENT or VOX-EXIT | Check the client installation and internet connection. Review the official download instructions above. Keep existing configurations in place. |
| VOX-LOCAL | The isolated local listener did not pass. Check that the ZIP is fully extracted, close that instance of Vox and run Check-Pilot.cmd. |
| VOX-DNS, VOX-NETWORK or VOX-TIMEOUT | The temporary name or connection did not work. Verify ordinary internet access and confirm this connection permits temporary tunnels. |
| VOX-GATEWAY, VOX-PENDING or VOX-ORIGIN | The service or connection to Vox did not become ready. Wait a few minutes before trying the free check once more. |
| VOX-ACCESS, VOX-REDIRECT or VOX-LIMIT | Access was denied, redirected or rate limited. Stop. Ask the network owner about permitted access or wait if rate limited. |
| VOX-TLS | Certificate verification failed. Check Windows Settings → Time & language → Date & time. Keep security software, certificates and verification enabled. |
| VOX-PRIVACY, VOX-MARKER or VOX-GUARD | A safety check failed. No signed test order was sent. Stop and report only that code. |
| VOX-WEBHOOK, VOX-SOCKET, VOX-ORDER or VOX-PATH | The signed test, secure socket or correction could not be verified. Do not try PILOT. Report only the code. |

This test always uses a temporary database, never a real number or a live slot. Do not start a new real pilot in a different folder if a previous pilot has already been used. Keep the original database for review.

## Before a phone test

- Use a dedicated, authorized, voice-capable Twilio account and a consenting caller. Verify its identity and [Conversation Relay prerequisites](https://www.twilio.com/docs/voice/conversationrelay/onboarding). Resolve any exposed login credentials privately. Keep two-factor authentication on. Check available units, balance, rental, auto-recharge and permitted charges before dialing.
- Run on a trusted Windows PC using a private session without screen sharing, recording or terminal logging. Keep real customer data, card details and passwords out of the test. Call metadata, phone numbers and speech or transcripts can be processed by Twilio and its providers. Cloudflare proxies the signed form and voice WebSocket, including metadata and transcripts. Review these services and obtain consent before use. Keep the temporary address private.
- In the [Twilio Console](https://console.twilio.com/) open **Communications → Phone numbers & senders → My Inventory**. Select the dedicated line and **Configuration details → Voice and emergency address**. Record the current primary and backup settings privately. Use only an unused number with no existing application or active routing. Confirm how you will restore the original configuration before adding a temporary address. Leave Messaging, emergency calling, outgoing calls and billing unchanged.

## Start the private pilot

1. Double-click **Start-Pilot.cmd**. After tests finish, read the notice. Type `PILOT` and press Enter only when ready for the temporary connection. Press Enter without typing to cancel. The same synthetic connection check runs first. It must pass before the launcher will ask for any private information.
2. The next four entries stay hidden. Press Enter after each. Use the **Account SID** from Console Home, your Twilio number, the consenting caller's number and the account's **primary Auth Token** from **Home → API keys & auth tokens**. Use a plus sign, country code and digits only for both numbers. Paste secrets only into these local hidden prompts, never into chat, files or a shell command. The Auth Token enables privileged API access. Protect it. Clear the clipboard afterward. Stop if your account uses a different signing policy.
3. Vox reuses the checked address with a separate application and database. It confirms that a request to the dashboard is blocked and an unsigned webhook is refused. Wait for **HTTP checks passed** and a local browser tab showing **Private phone test**. If either fails, leave Twilio unchanged. The launcher never edits Twilio, places a call or sends an SMS.
4. The terminal shows a four-digit synthetic buyer PIN and a temporary HTTPS URL ending in `/voice`. Keep the PIN to yourself. Never share the private browser URL or a screenshot of the terminal. Only the temporary webhook URL belongs in Twilio. Never tunnel the ordinary local desk or the Render preview.
5. With routing permission, choose **Webhook** for incoming voice on the dedicated number, paste the temporary URL exactly and use **HTTP POST**. Save and re-open the configuration to verify it. If editing is unavailable, the number has unexpected routing, the existing setting cannot be restored, or a new agreement or fee appears, stop. See [phone connection](DEPLOY.md#4-twilio-phone-connection).
6. With test-call approval, dial once from the designated phone. Use the sample below. Hang up promptly when finished. **Before the 20-minute window ends**, restore and verify the previous voice routing in Twilio. Then press **Ctrl+C** in the terminal and close the local desk tab. If the process stops early or the tunnel disconnects, remove the temporary route immediately. Do not leave an expired random address on the number. Check the call log and balance. Do not redial automatically.

## What a correct result looks like

Say “I need 50 cases of bottled water, 20 boxes of cooking oil and 100 kilograms of rice delivered tomorrow morning. Use the same delivery address as my previous order.” Enter the four demo digits on the phone when prompted. Choose **Still water**, then **I accept the split**. The original quote should be **$796** with 200 liters of oil.

Interrupt with “Wait, make that eighteen boxes of oil instead, keep everything else the same.” Accept the revised split. The new quote should be **$761** with 12 ten-liter and 12 five-liter boxes. Use only the current two-digit approval on the keypad. Check for exactly one synthetic order and one local receipt. Record failures honestly, even if the call disconnected. No real products ship.

## Limits and recovery

Only the exact voice POST and secure Relay WebSocket reach the phone application. The dashboard uses a separate loopback port and a per-run key. Use one copy of the project. The first admitted call consumes one slot in `runtime/private-pilot.db`, even if setup later fails. Keep this database private. Never clear it to retry. The caller filter supplements the demo PIN. A live socket has at most four minutes, and the overall window is twenty minutes. Neither prevents provider billing for all traffic. This temporary launcher is unsuitable for unattended judging.

If you see **Tunnel check failed**, confirm you have an official current Windows executable, an unrestricted internet connection and no other cloudflared configuration. Never disable certificate or signature checks. If you see **already used**, preserve the database and review the earlier attempt. For a failed call check [the live test procedure](LIVE-TEST.md) before considering a separately approved retry.
