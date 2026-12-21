# CATvision

A self-hosted, lightweight **network video recorder (NVR) written in Python** that sits in front of your IP cameras (RTSP/ONVIF), records them, and presents itself to the outside world as a Hikvision-style NVR. That lets the Hik-Connect mobile app and the Home Assistant `hikvision_next` integration work with cameras that have no cloud support of their own.

*(Polish version: [README.pl.md](README.pl.md))*

> **Disclaimer.** CATvision is an independent project. It is **not affiliated with, endorsed by or sponsored by** Hangzhou Hikvision Digital Technology, Annke, EZVIZ, Dahua or any other manufacturer. Hikvision, Hik-Connect, ISAPI, Annke, EZVIZ and Dahua are trademarks of their respective owners and are used here only to describe compatibility. The protocol behaviour was implemented for interoperability purposes. No vendor firmware or proprietary code is included.

![Overview](docs/screenshots/02-overview.png)

## Features

- **Live view** – grid 1/4/9/16, camera selection and layout saved per browser, full-screen main stream, JPEG snapshots, low-latency WebSocket streaming (H.264/H.265 → browser).
- **Recording & playback** – continuous or motion-only recording, segmented files, timeline playback with seeking, per-camera and per-disk retention.
- **Multiple disks** – every folder under `/disks/<name>` is a separate recording disk; quota, minimum free space, overwrite-oldest, per-camera disk assignment, "continuous retention" (keep everything for N hours, then only event segments).
- **Events** – motion detection, camera alarm streams, event log, last-event snapshots, e-mail notifications (SMTP), schedules and holidays.
- **Video / image settings** – stream parameters, OSD, privacy masks, PTZ.
- **Intercom** – SIP-based door-station integration and a [PWA call screen](#intercom-pwa) (answer, talk, open the door).
- **Home Assistant** – MQTT auto-discovery (sensors, cameras, event images, push helper in `ha/event_push.yaml`) and a Hikvision-compatible ISAPI endpoint for `hikvision_next`.
- **Hikvision SADP discovery** – scan the local L2 subnet (UDP multicast `239.255.255.250:37020`) to find cameras, add them quickly as ISAPI devices, activate inactive devices, change IP/mask/gateway/DHCP settings or reboot them. Available for administrators under **Camera management → Cameras → ＋ (*Add camera*) → SADP (Discovery)**.
- **Hik-Connect compatible** – emulation of the ISAPI, ONVIF and SDK (port 8000) protocols so the mobile app can see live video and playback.
- **Mobile PWA** – installable web app with Web Push notifications.
- **Everything is configured in the web panel** – accounts, cameras, disks, SMTP, MQTT, TLS certificate. No passwords live in files or in the source code.
- **Backup** – configuration backup/restore.
- No build step for the UI (Preact + htm, vendored, no CDN – works offline).

## Quick start

```bash
git clone https://github.com/elgatho/catvision.git
cd catvision
docker compose -f deploy/docker-compose.yml up -d --build
```

Or use the prebuilt image (published to GHCR on every `v*` tag):

```bash
docker compose -f deploy/docker-compose.ghcr.yml up -d
```

Open `http://<host>:8080/ui/`. On first start CATvision asks you to **create the administrator account** – there are no default credentials:

![First-run setup](docs/screenshots/01-first-run-setup.png)

Then add cameras under *Camera management* (RTSP main/sub stream URLs, ONVIF or ISAPI protocol), and set up the rest in the panel. Recordings are stored in the `./data` volume, extra recording disks can be mounted as `/disks/<name>`.

Optional environment variables (see `deploy/docker-compose.yml`): `TZ`, `NVR_USER`/`NVR_PASSWORD` (one-time headless seeding of the first account only), `REC_SEG`, `KEEP_DAYS`, `MOTION_ONLY`, `BROWSER_NATIVE_PASSTHROUGH` and `SDK_H264_PASSTHROUGH` (defaults only). Browser codec passthrough is switched in the panel: *System → Services → Settings* (off by default; falls back to transcoding if the browser can't play the codec). When enabled, live view and 1× recording playback can pass through H.264/H.265; 2×/4× recording playback and unsupported codecs still transcode to H.264. `?nativeVideo=1` remains available as a per-browser override. Native H.264 for Hik-Connect/SDK clients (*experimental*, not verified with the Hik-Connect app; the default is transcoding to H.265) is switched in the same place.

Ports: `8080` HTTP (UI, ISAPI), `8443` HTTPS, `554` RTSP (Home Assistant/Hikvision), `7681/7682` WebSocket streaming, `8000` SDK, `5060/udp` SIP. Home Assistant's Hikvision integration expects standard RTSP host port `554`; Compose forwards it to Catvision's RTSP listener on container port `7681`. If the host already uses port `554` (another RTSP service), the container will fail to start: change the left-hand side of `"554:7681"` in the Compose file to a free port, or remove that mapping.

## Intercom PWA

A small installable web app for the door station lives at `https://<host>:8443/app/` (use HTTPS – browsers only allow the microphone, install-to-home-screen and Web Push on a secure origin; the certificate is managed in the panel under *System → SSL*). It is meant for your phone's home screen:

- **Call screen** – live picture from the intercom camera. Web Push notifications open it directly when someone rings (`/app/?cam=<id>`).
- **Talk** – answer the call and talk through the phone's microphone (sent to the door station as G.711 µ-law) while hearing the live stream; the call is hung up when you stop.
- **Gate / courier** – "open the gate" button and a "courier" button that plays a message and then opens the gate (door-station commands).
- **Open a lock via Home Assistant** – an optional button publishes an MQTT message (`catvision/pwa_lock/open`) that you wire to a Home Assistant automation (e.g. a smart lock); no Home Assistant token is stored in CATvision.
- **Web Push** – ring notifications with subscribe/unsubscribe and a test notification from the app (VAPID keys are generated on first use; `cryptography` is included in the image).
- Sign in with a CATvision account. Viewers can look at the picture; only administrators can talk and open doors/gates.

The door station itself (SIP, ISAPI events, `VideoIntercom` commands) is set up in the panel under *Intercom*.

## Screenshots

| | |
|---|---|
| ![Live](docs/screenshots/04-live.png) Live grid | ![Cameras](docs/screenshots/03-cameras.png) Cameras |
| ![Playback](docs/screenshots/13-playback.png) Playback | ![Storage](docs/screenshots/05-storage.png) Storage management |
| ![Event settings](docs/screenshots/10-event-settings.png) Event settings | ![Video](docs/screenshots/11-video.png) Video settings |
| ![MQTT](docs/screenshots/06-mqtt.png) MQTT / Home Assistant | ![Users](docs/screenshots/07-users.png) Users |
| ![SMTP](docs/screenshots/16-smtp.png) SMTP | ![Display](docs/screenshots/12-display.png) Display / OSD |

## Reporting bugs and sending logs

Does a camera not work, or something else misbehave? [Open an issue](https://github.com/elgatho/catvision/issues/new) and attach the logs – they are the fastest way for me to add support for other camera models.

1. Open the panel → **System → Services → Logs** (reproduce the problem first so it ends up in the log).
2. Click **Export logs** – you get `catvision-logs-<date>.txt`.
3. The file masks passwords, tokens and cookies, but **IP addresses are kept** – open it and check before posting publicly.
4. Open a [new issue](https://github.com/elgatho/catvision/issues/new), describe what happened (camera brand/model, firmware, RTSP/ONVIF/ISAPI) and drag the `.txt` file into the issue.

## Security

See [SECURITY.md](SECURITY.md). Short version: run it on a trusted LAN, do not expose it to the internet.

## Development

Pure Python 3.11 standard library plus `cryptography` (Web Push) and `ffmpeg` for transcoding. Entry point: `aio.py` (starts the relay, API, WebSocket, SDK, recorder and motion processes). Smoke test: `python3 tests/smoke.py http://<host>:8080`.

## Support the project

If CATvision is useful to you, you can support its development on [Buy Me a Coffee](https://buymeacoffee.com/elgatho) or [Revolut](https://revolut.me/krzyszr1v6).

## License

[MIT](LICENSE). Third-party components: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
