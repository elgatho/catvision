# Deployment notes (VM / Proxmox / own LAN address)

Recommended: a Debian VM (or an LXC with `nesting=1,keyctl=1`) with Docker.
Resources: 2 vCPU / 2 GB RAM, plus disk for recordings (roughly 0.8 GB per day per camera for continuous
recording, much less in motion-only mode). Native web playback can pass H.264/H.265 through without
decode/encode cost; unsupported browser codecs may still require CPU transcoding. Give 4 vCPU if several people watch at once.

## Steps
1. Install Docker: `apt install docker.io docker-compose-plugin`.
2. `docker compose -f deploy/docker-compose.ghcr.yml up -d` (or see `deploy/examples/stack-own-ip.yml`
   for a container with its own LAN address).
3. Open `http://<host>:8080/ui/` and create the administrator account (first-run setup).
4. Add cameras in the panel. The host must reach each camera (RTSP 554, ISAPI 80).

## Security notes (read before exposing beyond a trusted LAN)
- Do not expose the ports to the internet. Put a reverse proxy with authentication in front, or restrict by firewall.
- The video WebSocket (7681) has no authentication: anyone who can reach the port can watch the cameras.
- Camera passwords are stored in plain text in `<DATA_DIR>/nvr.db`: protect the data directory and backups.
- Plain HTTP is available next to the self-signed HTTPS listener (redirect is optional, System > Security).
- Cameras limit concurrent RTSP sessions: recording and motion detection use one each, every live view one more.
- This is an emulator built from observed behaviour, not a certified NVR or a substitute for one.
