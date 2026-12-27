<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="ui/logo-light.svg">
    <img src="ui/logo.svg" alt="CATvision" height="58">
  </picture>
</p>

<h3 align="center">Simple, private, self-hosted security camera recorder</h3>

<p align="center">
  Watch your cameras, answer the doorbell, replay events, and connect Home Assistant —<br>
  all inside a single lightweight Docker container. No cloud. No subscriptions.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0d9488?style=flat-square"></a>
  <a href="https://github.com/elgatho/catvision/pkgs/container/catvision"><img alt="Docker Image" src="https://img.shields.io/badge/docker-GHCR-0f766e?style=flat-square&logo=docker&logoColor=white"></a>
  <img alt="Self-hosted" src="https://img.shields.io/badge/self--hosted-100%25_local-14b8a6?style=flat-square">
  <a href="https://buymeacoffee.com/elgatho"><img alt="Buy Me a Coffee" src="https://img.shields.io/badge/support-Buy_Me_a_Coffee-ffdd00?style=flat-square&logo=buymeacoffee&logoColor=000"></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.pl.md">Polski</a> · <a href="#quick-start">Quick Start</a> · <a href="#screenshots">Screenshots</a> · <a href="#technical-reference">Technical Reference</a>
</p>

---

<p align="center">
  <img src="docs/screenshots/live.png" alt="CATvision Live View" width="100%">
  <br><sub><i>Live view grid with motion alerts, snapshots, sound controls, and light/dark themes (camera images blurred for privacy).</i></sub>
</p>

## Why CATvision?

Most home camera systems force you to pick between clunky manufacturer apps and expensive cloud plans. **CATvision** puts everything back on your own server:

- **Your video stays at home** — recordings go straight to your own drives, never to someone else's cloud.
- **Works with the cameras you already own** — Hikvision, Annke, and standard network cameras (ONVIF/RTSP) work side by side.
- **Built for everyone in the house** — a clean, calm interface that works on laptops, tablets, and phones (no confusing NVR jargon).
- **One lightweight container** — runs effortlessly on a home server or mini PC with `docker compose`.

---

## What You Can Do

| Feature | How it helps you |
|---|---|
| **Live View** | Watch 1, 4, 9, or 16 cameras at once, filter and drag-to-reorder your grid, expand any camera to full screen with sound and quick snapshots. |
| **Playback & Timeline** | Pick a camera and date, click anywhere on the green recording timeline, pause/resume, speed up (2× / 4×), jump straight to the next event, or save any clip as an MP4 file. |
| **Events & Face Snapshots** | See motion, doorbell presses, and smart alerts in a clean timeline with camera names and durations. Click any event to jump straight to that moment in video. |
| **Find Cameras Automatically** | Search your home network to discover Hikvision-compatible cameras without hunting for IP addresses. Set passwords, change network settings, reboot, or add cameras right from the browser. |
| **Multi-Disk Storage** | Use one drive or several. Set how many days to keep footage, reserve free space, automatically overwrite the oldest clips, or assign different cameras to different drives. |
| **Doorbell & Phone App** | Answer supported door stations directly from your phone, talk two-way, open the gate, use **Courier mode** (plays a message and unlocks), and get instant push alerts. |
| **Pan/Tilt/Zoom (PTZ) Control** | Hold an arrow to smoothly move supported cameras, release to stop, adjust speed, and save/recall favorite viewpoints. |
| **Home Assistant & Mobile Apps** | Connects cleanly to Home Assistant (automatic sensors, cameras, and event images) and stays compatible with Hik-Connect (Hikvision's mobile app). |
| **Privacy Masks & Zones** | Draw blackout rectangles over neighbor windows or streets directly on your laptop or phone touchscreen. Set motion grids, tripwire lines, and schedules. |
| **Built-In User Manual** | Includes an offline 10-chapter wiki manual with diagrams, search, and copy-paste setup examples right inside the app. |
| **Light & Dark Themes** | Switch between light and dark mode anytime from the sidebar or login screen. Full mobile menu and thumb-friendly bottom bar included. |
| **Backups & Alerts** | Export/restore your settings in one click, keep all camera clocks in sync, send e-mail alerts with snapshots, and use optional HTTPS. |

---

## Screenshots

*(Camera feeds are blurred for privacy.)*

| System Overview | Playback & Timeline |
| :---: | :---: |
| ![System Overview](docs/screenshots/overview.png) | ![Playback](docs/screenshots/playback.png) |
| Health banner, CPU/memory, storage & camera table | Color-coded timeline, event markers, speed & export |

| Events List | Camera Management |
| :---: | :---: |
| ![Events](docs/screenshots/events.png) | ![Cameras](docs/screenshots/cameras.png) |
| Live-updating alerts — click any row to watch the clip | Status badges, features & one-click pause/edit |

| Built-In Wiki Manual | Mobile Experience |
| :---: | :---: |
| ![Manual](docs/screenshots/manual.png) | <img src="docs/screenshots/mobile.png" alt="Mobile Live View" width="160"> |
| Offline docs, search & setup guides inside the UI | 1-column mobile view with bottom navigation bar |

---

## Quick Start

All you need is a Linux server (or mini PC / NAS) with **Docker** and **Docker Compose**.

### 1. Start CATvision

Copy this into a `compose.yaml` file (works great with Dockhand, Portainer, Dockge, or plain Docker Compose — no `git clone` needed):

```yaml
services:
  catvision:
    image: ghcr.io/elgatho/catvision:latest
    restart: unless-stopped
    environment:
      TZ: Europe/Warsaw   # change to your time zone
      DEVICE_TZ: Europe/Warsaw
    ports:
      - "8080:8080"       # Web panel & API
      - "554:7681"        # RTSP for Home Assistant (change left side if 554 is busy)
      - "7681:7681"       # Live & playback streaming
      - "8000:8000"       # Hik-Connect app compatibility
      # Uncomment below for HTTPS & the Doorbell phone app (/app/):
      # - "8443:8443"
      # - "7682:7682"
      # - "5060:5060/udp"
    volumes:
      - ${DATA_DIR:-./data}:/data
      # Optional extra recording drives (appear under System -> Storage):
      # - /path/to/drive:/disks/hdd1
```

Then start it:

```bash
docker compose up -d
```

> **Note:** Already running Frigate, go2rtc, or another app on port `554`? Change `"554:7681"` to another free port (or remove that line).
>
> **Prefer cloning the repo?** Run `git clone https://github.com/elgatho/catvision.git && cd catvision && docker compose -f deploy/docker-compose.ghcr.yml up -d` (or add `--build` with `deploy/docker-compose.yml`).
>
> **Updating later:** `docker compose pull && docker compose up -d`

### 2. Create your admin account

Open **`http://<your-server-ip>:8080/ui/`** in your browser.

There are **no default passwords**. On first launch, a friendly setup screen walks you through creating your administrator account.

### 3. Add your cameras

1. Open **Cameras & rules → All cameras** and click **+ Add camera**.
2. Choose **Find on my network** to automatically discover compatible cameras (or enter your camera's IP address manually).
3. Save — CATvision starts showing live video and recording right away.

Recordings are saved inside your `./data` folder (or wherever `DATA_DIR` points). Want to store video on a separate hard drive or NAS share? Mount any folder under `/disks/<name>` in your `compose.yaml` — it shows up automatically under **System → Storage**.

> **Tip:** To save CPU on older hardware, you can turn on direct video passthrough inside **System → Services → Settings**. It streams your camera's video straight to the browser without re-encoding (and falls back automatically if your browser needs help).

---

## Doorbell Phone App

If you use a supported video doorbell, CATvision includes a lightweight installable phone app at **`https://<your-server-ip>:8443/app/`**.

> **Before opening `/app/`:** make sure you uncommented ports `8443`, `7682`, and `5060/udp` in your `compose.yaml` (the minimal `deploy/docker-compose.ghcr.yml` leaves HTTPS/SIP off by default). Browsers require HTTPS for microphone access, installing to your home screen, and push notifications. On your home network you can accept the built-in self-signed certificate warning once, or upload your own certificate under **System → Secure access**.

- **Instant ring alerts** that open straight to the doorbell camera.
- **Two-way talk** right from your phone's browser.
- **Gate & Courier buttons** to unlock the gate or play a delivery message.
- **Optional smart-lock trigger** through Home Assistant (no Home Assistant token is stored in CATvision).
- **Family accounts:** Viewer accounts can watch cameras; only Administrators can unlock doors or change settings.

---

## Getting Help & Reporting Problems

If a camera isn't playing nicely or something looks off, logs make it much easier to help:

1. Reproduce the issue so it gets recorded.
2. Open **System → Services → Logs**.
3. Click **Export debug ZIP** (passwords, tokens, and cookies are automatically hidden — it includes the raw answers of your cameras; review IP and MAC addresses and serial numbers before sharing publicly).
4. [Open an issue on GitHub](https://github.com/elgatho/catvision/issues/new), mention your camera brand/model, and attach the ZIP file.

---

## Security & Disclaimer

- **Keep it local:** CATvision is designed for your trusted home network (or VPN). Do **not** expose it directly to the public internet. See [SECURITY.md](SECURITY.md) for details.
- **No built-in vendor code:** CATvision is an independent open-source project and is **not affiliated with, endorsed by, or sponsored by** Hangzhou Hikvision Digital Technology, Annke, EZVIZ, Dahua, or any other manufacturer. Brand and protocol names are used solely to describe compatibility.

---

## Support the Project

If CATvision saves you time or keeps your home a little safer, you can support ongoing development on [Buy Me a Coffee](https://buymeacoffee.com/elgatho) or [Revolut](https://revolut.me/krzyszr1v6).

---

## Technical Reference

<details>
<summary><b>Click to expand: ports, environment variables & architecture</b></summary>

### Platform

- Prebuilt GHCR image (`ghcr.io/elgatho/catvision:latest`) is built for **`linux/amd64`**.

### Ports

| Port | Purpose |
|---|---|
| `8080/tcp` | Web UI & ISAPI HTTP endpoint |
| `8443/tcp` | HTTPS Web UI & Intercom PWA (`/app/`) |
| `554/tcp` | RTSP listener (mapped to container port `7681` for Home Assistant compatibility) |
| `7681/tcp` | WebSocket live & playback video (HTTP) |
| `7682/tcp` | WebSocket live & playback video (HTTPS/WSS) |
| `8000/tcp` | Hik-Connect compatible SDK port |
| `5060/udp` | SIP door-station intercom |
| `123/udp` | Built-in NTP time server for cameras |

> If your host already uses port `554`, change the left-hand side of `"554:7681"` in your Compose file to a free port or remove that line.

### Environment Variables

All core settings (cameras, users, disks, SMTP, MQTT, TLS certificates, passthrough toggles) are configured in the web UI. Optional Compose defaults:

| Variable | Description |
|---|---|
| `TZ` / `DEVICE_TZ` | Container and device time zone (e.g. `Europe/Warsaw`) |
| `NVR_USER` / `NVR_PASSWORD` | Optional one-time seeding of the initial admin account (headless setups) |
| `HTTPS_PORT` | External HTTPS port used for redirects & PWA links |
| `REC_SEG` | Recording segment length in seconds |
| `KEEP_DAYS` | Default footage retention in days |
| `MOTION_ONLY` | `1` to record only on motion/events, `0` for continuous recording |
| `BROWSER_NATIVE_PASSTHROUGH` | Default for direct H.264/H.265 browser playback (toggleable in UI) |
| `SDK_H264_PASSTHROUGH` | Experimental direct H.264 for Hik-Connect SDK clients (toggleable in UI) |

### Architecture & Protocols

- **Runtime:** Python 3.11 standard library + `cryptography` (Web Push / VAPID) + `ffmpeg` (optional transcoding & recording).
- **Frontend:** Vendored Preact + htm + inline SVG icons — zero build step, zero external CDN dependencies, works completely offline.
- **Entry point:** `aio.py` supervises modular background services (`relay`, `isapi_server`, `ws_stream`, `sdk_server`, `recorder`, `motion`).
- **Compatibility:**
  - Camera ingestion: RTSP, ONVIF, ISAPI, Hikvision SADP discovery (UDP multicast `239.255.255.250:37020`).
  - Downstream clients: Home Assistant `hikvision_next` (ISAPI + `alertStream`), MQTT auto-discovery (helper blueprint in `ha/event_push.yaml`), Hik-Connect SDK (`:8000`).
  - Intercom: SIP, ISAPI `VideoIntercom`, Web Push notifications, G.711 µ-law two-way audio.
- **Smoke test:** `python3 tests/smoke.py http://<host>:8080`
- **License:** [MIT](LICENSE) · Third-party notices: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

</details>
