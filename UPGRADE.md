# v1.6 — direct Wi-Fi ZIP to iPhone, no ZIP upload to Telegram

## What changes

Default route:

**Telegram originals → Windows RAM → local Wi-Fi → Safari on your iPhone**

The originals are fetched once using the laptop's internet connection. The resulting ZIP goes over the local network, not back through Telegram. Neither source files nor the complete ZIP are stored by this application on the laptop. Small session/settings/receipt files remain.

A 1 GB batch uses roughly 1 GB of external download traffic plus 1 GB transferred locally, not an extra 1 GB Telegram upload and another 1 GB internet ZIP download. Protocol overhead, retries, other applications, and cloud saving can add usage. The laptop must stay on and both devices must be mutually reachable on trusted Wi-Fi.

## 1 · Update Windows

1. Stop the existing bot terminal with **Ctrl+C**. Close any other old instance.
2. Extract this ZIP separately.
3. Copy its entire **`app` folder** into your existing project, replacing files. This adds `lan.py`.
4. Copy **`requirements.txt`** too. Keep your real `.env`, `data`, and `.venv` unchanged.
5. Install the new local-web-server dependency in that same environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2 · Set your laptop's local address

Run:

```powershell
ipconfig
```

Under **Wireless LAN adapter Wi-Fi**, find **IPv4 Address**. Do not use the Default Gateway, your iPhone's address, a VPN/virtual adapter, or `0.0.0.0`.

Add these lines to your existing `.env`, replacing the example address with your actual laptop Wi-Fi IPv4:

```dotenv
LAN_BASE_URL=http://192.168.1.23:8765
LAN_HOST=0.0.0.0
LAN_PORT=8765
LAN_LINK_MINUTES=15
LAN_MAX_ZIP_MB=3900
```

The address above is only an example. If the router later changes your laptop's address, update this value or set a DHCP reservation on your router. Leaving LAN_BASE_URL blank only works when exactly one private IPv4 is detected.

## 3 · Allow trusted private-network access

If Windows asks whether Python may communicate through the firewall, allow **Private networks only**, on your trusted home Wi-Fi. Do not turn off your firewall or enable public-network access.

If necessary, an administrator can add a scoped rule in **PowerShell opened as Administrator**:

```powershell
New-NetFirewallRule -DisplayName "Telegram Batch Desk Wi-Fi" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

Make sure your trusted home Wi-Fi is marked **Private** in Windows network settings. Do not change an untrusted/public Wi-Fi network to Private merely to make downloads work. Do not configure router port-forwarding, a tunnel, or a public reverse proxy for this service.

## 4 · Start and test connectivity

From the existing project directory:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

On your iPhone, join the same Wi-Fi and open **Safari** to:

```text
http://YOUR_LAPTOP_WIFI_IPV4:8765/health
```

You should see “Wi-Fi server is reachable.” If not, check the address, firewall, and router isolation before trying a batch. Guest Wi-Fi/client isolation or a VPN can block local traffic despite matching Wi-Fi names. Allow local-network access if your browser/device prompts. The HTTP service accepts private IPv4/loopback peers only, but you must still keep it off public/forwarded networks.

## 5 · Request one ZIP

In your private bot chat:

```text
/delivery wifi
/batchsize 10
/skipdone on
/save
```

If the queue is empty, select a source and run `/downloadall` instead of `/save`.

1. Tap **Create Wi-Fi ZIP link** in the bot confirmation.
2. Open the resulting private link in **Safari** on your iPhone.
3. Tap **Download ZIP over Wi-Fi** on the local page and accept any Safari download prompt.
4. Check Safari's Downloads/Files. Keep the laptop running and the phone connected to Wi-Fi until complete.
5. Use `/status` for progress and `/next` to confirm the next queued batch.

The bot sends only the control link/status messages via Telegram—**not the ZIP**. No files are fetched simply by generating or previewing the landing page.

## Choose local iPhone storage

Safari, not the bot, controls the save destination. In your iPhone's Safari settings, look for **Downloads** and choose **On My iPhone** if you do not want iCloud Drive to upload another cloud copy. Settings placement varies by iOS version (it may be under Settings → Apps → Safari). The bot cannot change these settings or silently grant storage permissions. A download can begin after your tap, but Safari may still ask for confirmation.

## Links, retries, and receipt meaning

- Each high-entropy bearer link allows **one download attempt** and expires after 15 minutes by default. Anyone on your LAN who obtains it can use it before it expires—never share it.
- The local server uses HTTP, not HTTPS. Use only trusted private Wi-Fi; traffic is not protected from a compromised router/local network observer. Normal access logging is disabled to avoid logging link tokens.
- New links, batch/settings changes, service restart, or `/cancel` revoke waiting links. Merely opening the landing page does not fetch source media or consume the download.
- Failed/disconnected downloads need `/save` for a fresh link. Discard partial browser downloads; range/byte-resume is not supported. A retry fetches the ZIP from the beginning and can consume internet data again.
- The completion ledger records when the server finishes writing the full ZIP response. It cannot prove Safari saved/extracted a permanent copy. A late browser/storage failure may require `/skipdone off`, `/save`, then restore `/skipdone on`.
- Incomplete server streams do not create completion receipts. A crash at the completion/receipt boundary can still cause a repeat; exactly-once storage is not guaranteed.
- LAN ZIPs default to a 3,900 MiB archive cap and must fit classic ZIP's less-than-4-GiB limit. Existing raw-batch/per-file caps still apply. Reduce `/batchsize` if one ZIP is too large; no automatic splitting.
- `/purgetemp` can remove media left by earlier disk-based versions without clearing your queue, sessions, or receipts.

## Optional fallback (extra internet usage)

`/delivery telegram` explicitly restores the prior stream-upload-to-Telegram workflow. It uploads the finished archive back to Telegram, then your phone downloads it from Telegram, so this is not the low-internet-data path. There is no silent fallback.

## Verification

Local automated tests use mocked Telegram responses and a real loopback HTTP client/server. They verify valid streamed ZIPs to the browser, no Telegram media upload in Wi-Fi mode, no source/ZIP disk files, expired/used/revoked tokens, peer checks, queue integrity, and cancellation/streaming behavior. Live Windows firewall/router/Safari connectivity and real account transfers are **not** tested here. Test one small non-sensitive file first.
