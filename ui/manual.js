import {h} from "preact";
import {useState, useEffect, useMemo} from "preact/hooks";
import htm from "htm";
const html = htm.bind(h);

function CodeBlock({title, code}) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    const done = () => { setCopied(true); setTimeout(() => setCopied(false), 1800); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(code).then(done, () => fallback());
    } else fallback();
    function fallback() {
      const ta = document.createElement("textarea");
      ta.value = code; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); done(); } catch {}
      document.body.removeChild(ta);
    }
  };
  return html`<div class="wk-code">
    <div class="wk-code-hd">
      <span>${title || "Example"}</span>
      <button type="button" class="wk-copy" onClick=${copy}>${copied ? "Copied!" : "Copy"}</button>
    </div>
    <pre><code>${code}</code></pre>
  </div>`;
}

function Figure({src, alt, caption}) {
  return html`<figure class="wk-fig">
    <img src=${"/ui/manual/img/" + src} alt=${alt} loading="lazy"/>
    ${caption && html`<figcaption>${caption}</figcaption>`}
  </figure>`;
}

function Callout({kind = "note", title, children}) {
  const labels = {tip: "Tip", note: "Note", warn: "Warning", sec: "Security"};
  return html`<div class=${"wk-call wk-" + kind}>
    <strong>${title || labels[kind] || "Note"}</strong>
    <div>${children}</div>
  </div>`;
}

const COMPOSE_GHCR = `# docker-compose.yml — Quick start using the prebuilt GHCR image
# Start:  docker compose up -d
# Panel:  http://<host>:8080/ui/
services:
  catvision:
    image: ghcr.io/elgatho/catvision:latest   # pin a release tag (e.g. :3.71) in production
    container_name: catvision
    restart: unless-stopped
    environment:
      TZ: \${TZ:-Europe/Warsaw}
      DEVICE_TZ: \${TZ:-Europe/Warsaw}
      # Optional one-time admin seed (omit to use the web setup wizard on first launch):
      # NVR_USER: admin
      # NVR_PASSWORD: change-this-password
      # Explicit HTTPS port (avoids the 8443 vs 8444 fallback mismatch on redirects/PWA config):
      HTTPS_PORT: "8443"
      # Recording defaults:
      REC_SEG: "300"         # segment length in seconds (5 min)
      KEEP_DAYS: "7"         # retention in days
      MOTION_ONLY: "1"       # 1 = record on motion/events, 0 = record continuously
      # Optional codec defaults (normally switched in System > Services > Settings):
      # BROWSER_NATIVE_PASSTHROUGH: "0"
      # SDK_H264_PASSTHROUGH: "0"
    ports:
      - "8080:8080"          # Web UI & ISAPI HTTP
      - "8443:8443"          # HTTPS Web UI & Intercom PWA (/app/)
      - "554:7681"           # RTSP for Home Assistant Hikvision integration
      - "7681:7681"          # WebSocket live/playback video (HTTP)
      - "7682:7682"          # WebSocket live/playback video (HTTPS/WSS)
      - "8000:8000"          # Hikvision SDK / Hik-Connect compatible port
      - "5060:5060/udp"      # SIP door-station intercom
      - "123:123/udp"        # Built-in NTP server for cameras
    volumes:
      - \${DATA_DIR:-./data}:/data
      # Optional extra recording disks (each subfolder under /disks becomes a disk in System > Storage):
      # - /mnt/nvr-hdd1:/disks/hdd1
      # - /mnt/nvr-hdd2:/disks/hdd2`;

const COMPOSE_BUILD = `# Build and run directly from source
git clone https://github.com/elgatho/catvision.git
cd catvision
docker compose -f deploy/docker-compose.yml up -d --build`;

const COMPOSE_OWN_IP = `# Example: Give CATvision its own LAN IP address (macvlan)
# Best option for SADP Layer-2 camera discovery and standard ports 80/443/554/123.
services:
  nvr:
    image: ghcr.io/elgatho/catvision:3.71
    restart: unless-stopped
    environment:
      TZ: Europe/Warsaw
      DEVICE_TZ: Europe/Warsaw
      TLS_SAN: 192.168.1.22       # IP or hostname written into the self-signed certificate
      HTTP_PORT: "80"
      HTTPS_PORT: "443"
    volumes:
      - ./data:/data
      - /mnt/nvr-hdd1:/disks/disk1
    networks:
      lan:
        ipv4_address: 192.168.1.22
    dns: [192.168.1.1]

networks:
  lan:
    external: true
    name: my-macvlan`;

const DOT_ENV = `# .env file (placed next to docker-compose.yml)
TZ=Europe/Warsaw
DATA_DIR=/opt/catvision/data`;

const HA_MQTT_LOCK = `# Home Assistant automation triggered by the Intercom PWA "Lock" button
alias: Open front door lock from CATvision PWA
trigger:
  - platform: mqtt
    topic: catvision/pwa_lock/open
action:
  - service: lock.unlock
    target:
      entity_id: lock.front_door`;

const PAGES = [
  {
    slug: "home",
    group: "Getting Started",
    title: "Welcome to CATvision",
    summary: "What CATvision is, who it is for, and where to start.",
    keywords: "overview intro features welcome quick start disclaimer",
    render: ({go}) => html`
      <p class="wk-lead">CATvision is a self-hosted, lightweight <strong>network video recorder (NVR)</strong> written in Python. It connects to your IP cameras over RTSP, ONVIF, or ISAPI, records video to one or more local disks, and presents itself to compatible apps as a Hikvision-style NVR.</p>
      <${Callout} kind="note" title="Independent project">
        CATvision is an independent open-source project. It is <strong>not affiliated with, endorsed by, or sponsored by</strong> Hikvision, Annke, EZVIZ, Dahua, or any other manufacturer. Protocol compatibility is implemented solely for interoperability.
      <//>
      <h2>What you can do with CATvision</h2>
      <div class="wk-cards">
        <a class="wk-card" href="#/manual/docker" onClick=${e => go(e, "docker")}>
          <b>🐳 Docker Setup</b>
          <span>Deploy in minutes with Docker Compose, ports, volumes, and first-run admin setup.</span>
        </a>
        <a class="wk-card" href="#/manual/live-view" onClick=${e => go(e, "live-view")}>
          <b>📺 Live View & PTZ</b>
          <span>Watch 1/4/9/16 camera grids, save layouts, take snapshots, and control PTZ cameras.</span>
        </a>
        <a class="wk-card" href="#/manual/playback-events" onClick=${e => go(e, "playback-events")}>
          <b>🎞 Playback & Events</b>
          <span>Scrub the color-coded timeline, filter motion or smart events, and browse face captures.</span>
        </a>
        <a class="wk-card" href="#/manual/intercom" onClick=${e => go(e, "intercom")}>
          <b>🚪 Intercom & PWA</b>
          <span>Answer door-station calls on your phone, talk two-way, open gates, and get Web Push alerts.</span>
        </a>
        <a class="wk-card" href="#/manual/cameras" onClick=${e => go(e, "cameras")}>
          <b>📷 Cameras & SADP</b>
          <span>Discover cameras on your LAN, activate new devices, adjust video/OSD/privacy masks.</span>
        </a>
        <a class="wk-card" href="#/manual/integrations" onClick=${e => go(e, "integrations")}>
          <b>🏠 Home Assistant & Services</b>
          <span>Connect MQTT, hikvision_next, Hik-Connect SDK, SMTP alerts, NTP time sync, and SSL.</span>
        </a>
      </div>
      <h2>At a glance</h2>
      <table class="wk-tbl">
        <thead><tr><th>Area</th><th>Highlights</th></tr></thead>
        <tbody>
          <tr><td><strong>Web interface</strong></td><td>Clean offline-friendly panel (no CDN required), light & dark themes, desktop and mobile layout.</td></tr>
          <tr><td><strong>Recording</strong></td><td>Continuous or event-only recording, segmented files, multi-disk quotas and retention rules.</td></tr>
          <tr><td><strong>Smart features</strong></td><td>Motion, line crossing, intrusion, region enter/exit, tamper, face snapshots, PIR, audio alerts.</td></tr>
          <tr><td><strong>Intercom</strong></td><td>SIP door stations, two-way G.711 µ-law audio, gate & courier actions, installable mobile PWA.</td></tr>
          <tr><td><strong>Compatibility</strong></td><td>ISAPI, ONVIF, RTSP fan-out, SDK port 8000 (Hik-Connect), Home Assistant MQTT auto-discovery.</td></tr>
        </tbody>
      </table>
      <h2>Quick start checklist</h2>
      <ol class="wk-steps">
        <li>Install CATvision using the <a href="#/manual/docker" onClick=${e => go(e, "docker")}>Docker Compose example</a>.</li>
        <li>Open <code>http://&lt;host&gt;:8080/ui/</code> and create your <strong>Administrator</strong> account (there are no default passwords).</li>
        <li>Add cameras under <strong>Camera management → Cameras → ＋</strong> (manually via RTSP/ONVIF/ISAPI or using <strong>SADP Discovery</strong>).</li>
        <li>Verify your disks under <strong>System → Storage management</strong> and set up schedules or retention if needed.</li>
        <li>Optionally enable <strong>MQTT</strong>, <strong>SMTP</strong>, <strong>NTP</strong>, and <strong>SSL</strong> for Home Assistant, email alerts, and the Intercom PWA.</li>
      </ol>
      <${Callout} kind="tip" title="Support CATvision">
        If CATvision is useful to you, consider supporting its development on <a href="https://buymeacoffee.com/elgatho" target="_blank" rel="noopener noreferrer">Buy Me a Coffee</a> or <a href="https://revolut.me/krzyszr1v6" target="_blank" rel="noopener noreferrer">Revolut</a>.
      <//>
    `,
  },
  {
    slug: "architecture",
    group: "Getting Started",
    title: "How CATvision Works",
    summary: "Plain-English overview of the internal services, data flow, and storage.",
    keywords: "architecture relay api ws sdk recorder motion services aio supervisor mkv mp4 export",
    render: () => html`
      <p class="wk-lead">CATvision runs as a single Docker container managed by a lightweight supervisor (<code>aio.py</code>). If any internal worker stops unexpectedly, the supervisor restarts it automatically.</p>
      <${Figure} src="architecture.svg" alt="CATvision architecture diagram showing cameras, container services, storage volumes, and client apps" caption="Figure 1 — End-to-end data flow from your LAN cameras through CATvision to web, mobile, and Home Assistant clients."/>
      <h2>Internal services</h2>
      <table class="wk-tbl">
        <thead><tr><th>Service</th><th>Default port</th><th>What it does</th></tr></thead>
        <tbody>
          <tr><td><strong>relay.py</strong></td><td>127.0.0.1:9100</td><td>Pulls RTSP streams from each camera once and fans them out internally to reduce camera load.</td></tr>
          <tr><td><strong>isapi_server.py</strong></td><td>8080 / 8443</td><td>Serves this web panel, the Intercom PWA, REST API (<code>/poc/*</code>), and Hikvision-compatible ISAPI endpoints.</td></tr>
          <tr><td><strong>ws_stream.py</strong></td><td>7681 / 7682</td><td>Streams live and playback video to browsers over WebSocket (WS/WSS) and provides RTSP output (mapped to host port 554).</td></tr>
          <tr><td><strong>sdk_server.py</strong></td><td>8000</td><td>Emulates the Hikvision SDK protocol so the Hik-Connect mobile app can connect for live view and playback.</td></tr>
          <tr><td><strong>recorder.py</strong></td><td>—</td><td>Writes <code>.mkv</code> video segments to <code>/disks/&lt;name&gt;</code> (or <code>/data</code>) and enforces disk quotas and retention rules.</td></tr>
          <tr><td><strong>motion.py</strong></td><td>—</td><td>Monitors cameras for motion and complements camera-side alarm streams.</td></tr>
        </tbody>
      </table>
      <h2>Built-in helper features</h2>
      <p>Inside the API process, CATvision also runs:</p>
      <ul>
        <li><strong>SIP listener (UDP 5060)</strong> — detects incoming rings from door stations.</li>
        <li><strong>NTP server (UDP 123)</strong> — keeps camera clocks synchronized to your NVR timezone.</li>
        <li><strong>MQTT & SMTP clients</strong> — publish Home Assistant discovery entities and send alert emails with snapshots.</li>
        <li><strong>Automatic SQLite backup loop</strong> — backs up <code>nvr.db</code> every 6 hours and keeps daily backups for 7 days.</li>
      </ul>
      <${Callout} kind="tip" title="Resource sizing">
        For a typical home setup (4–8 cameras), <strong>2 vCPU / 2 GB RAM</strong> is enough if you use camera-native passthrough or motion-only recording. If multiple browsers transcode H.265 to H.264 simultaneously, allocate <strong>4 vCPU</strong> or more.
      <//>
    `,
  },
  {
    slug: "docker",
    group: "Getting Started",
    title: "Docker Installation & Configuration",
    summary: "Complete Docker Compose examples, port reference, volumes, and environment variables.",
    keywords: "docker compose ghcr install ports volumes env macvlan own ip tz rec_seg keep_days motion_only 8443 8444 https_port",
    render: () => html`
      <p class="wk-lead">The easiest way to run CATvision is with <strong>Docker Compose</strong> using the official prebuilt image published to GitHub Container Registry (<code>ghcr.io/elgatho/catvision</code>).</p>
      <${Figure} src="docker-layout.svg" alt="Diagram showing Docker host ports mapped to CATvision container ports and storage volumes" caption="Figure 2 — Recommended port and volume mapping between your Docker host and the CATvision container."/>
      <h2>1. Quick start (prebuilt GHCR image)</h2>
      <p>Save the following as <code>docker-compose.yml</code>, adjust your timezone and disk paths, and start it with <code>docker compose up -d</code>.</p>
      <${Callout} kind="note" title="Minimal vs. full Compose file">
        The repository's built-in <code>deploy/docker-compose.ghcr.yml</code> exposes only the core ports (<code>8080</code>, <code>554:7681</code>, <code>7681</code>, <code>8000</code>). The example below adds <code>8443</code> (HTTPS/PWA), <code>7682</code> (WSS), <code>5060/udp</code> (SIP intercom), and <code>123/udp</code> (NTP server) for full functionality. Setting <code>HTTPS_PORT: "8443"</code> explicitly ensures HTTP→HTTPS redirects and PWA discovery always match your published port (avoiding a fallback to <code>8444</code>).
      <//>
      <${CodeBlock} title="docker-compose.yml" code=${COMPOSE_GHCR}/>
      <${CodeBlock} title=".env (optional)" code=${DOT_ENV}/>
      <${Callout} kind="tip" title="First-run administrator setup">
        After starting the container, visit <code>http://&lt;host&gt;:8080/ui/</code>. On first launch CATvision asks you to create the administrator account (8–64 printable ASCII characters). If you prefer headless provisioning, uncomment <code>NVR_USER</code> and <code>NVR_PASSWORD</code> for the very first boot only.
      <//>
      <h2>2. Alternative: Build from source</h2>
      <${CodeBlock} title="Shell" code=${COMPOSE_BUILD}/>
      <h2>3. Alternative: Own LAN IP (macvlan)</h2>
      <p>If you want <strong>SADP Layer-2 camera discovery</strong> and standard ports (80, 443, 554, 123) without conflicts on the host, assign CATvision its own IP address on your LAN:</p>
      <${CodeBlock} title="docker-compose.macvlan.yml" code=${COMPOSE_OWN_IP}/>
      <h2>Port reference</h2>
      <table class="wk-tbl">
        <thead><tr><th>Host : Container</th><th>Protocol</th><th>Purpose</th></tr></thead>
        <tbody>
          <tr><td><code>8080:8080</code></td><td>TCP</td><td>Web panel (<code>/ui/</code>), REST API, and ISAPI endpoints.</td></tr>
          <tr><td><code>8443:8443</code></td><td>TCP</td><td>HTTPS web panel and Intercom PWA (<code>/app/</code>). Required for mic & Web Push.</td></tr>
          <tr><td><code>554:7681</code></td><td>TCP</td><td>RTSP output expected by Home Assistant's Hikvision integration. Change left side if port 554 is already busy on the host.</td></tr>
          <tr><td><code>7681:7681</code></td><td>TCP</td><td>WebSocket video stream for browser live view and playback.</td></tr>
          <tr><td><code>7682:7682</code></td><td>TCP</td><td>Encrypted WebSocket (WSS) video stream for HTTPS sessions.</td></tr>
          <tr><td><code>8000:8000</code></td><td>TCP</td><td>Hikvision SDK emulation for the Hik-Connect mobile app.</td></tr>
          <tr><td><code>5060:5060</code></td><td>UDP</td><td>SIP listener for door-station intercom call alerts.</td></tr>
          <tr><td><code>123:123</code></td><td>UDP</td><td>Built-in SNTP time server for keeping camera clocks accurate.</td></tr>
        </tbody>
      </table>
      <h2>Environment variables reference</h2>
      <table class="wk-tbl">
        <thead><tr><th>Variable</th><th>Default</th><th>Description</th></tr></thead>
        <tbody>
          <tr><td><code>TZ</code> / <code>DEVICE_TZ</code></td><td><code>UTC</code> / <code>Europe/Warsaw</code></td><td>Container and NVR device timezone.</td></tr>
          <tr><td><code>NVR_USER</code> / <code>NVR_PASSWORD</code></td><td><em>unset</em></td><td>Optional one-time seed for the initial admin account (ignored once an account exists).</td></tr>
          <tr><td><code>REC_SEG</code></td><td><code>300</code></td><td>Recording segment length in seconds.</td></tr>
          <tr><td><code>KEEP_DAYS</code></td><td><code>7</code></td><td>Default recording retention in days.</td></tr>
          <tr><td><code>MOTION_ONLY</code></td><td><code>1</code></td><td><code>1</code> = record on motion/events, <code>0</code> = record continuously.</td></tr>
          <tr><td><code>BROWSER_NATIVE_PASSTHROUGH</code></td><td><code>0</code></td><td>Initial default for native browser codec playback (change anytime in <strong>System → Services → Settings</strong>).</td></tr>
          <tr><td><code>SDK_H264_PASSTHROUGH</code></td><td><code>0</code></td><td>Experimental default for sending H.264 natively over SDK/Hik-Connect (change in panel).</td></tr>
          <tr><td><code>TLS_SAN</code></td><td><em>empty</em></td><td>Extra IP or DNS name added to the self-signed HTTPS certificate.</td></tr>
          <tr><td><code>HTTP_PORT</code> / <code>HTTPS_PORT</code></td><td><code>8080</code> / <code>8443</code></td><td>Override internal listener ports (useful with macvlan).</td></tr>
        </tbody>
      </table>
      <${Callout} kind="sec" title="Keep CATvision on a trusted LAN">
        Never expose CATvision ports directly to the public internet. In particular, WebSocket port <code>7681</code> has no authentication, and camera passwords are stored in <code>/data/nvr.db</code>. Protect access with a firewall, VPN, or authenticated reverse proxy.
      <//>
    `,
  },
  {
    slug: "live-view",
    group: "Daily Use",
    title: "Live View & PTZ Control",
    summary: "Grid layouts, snapshots, browser codec passthrough, and PTZ movement.",
    keywords: "live view grid 1 4 9 16 fullscreen snapshot ptz preset nativeVideo passthrough transcode",
    render: () => html`
      <p class="wk-lead">The <strong>Live</strong> view displays your cameras in a responsive grid with low-latency WebSocket streaming. Your selected cameras and layout are remembered automatically in each browser.</p>
      <${Figure} src="live-view-mockup.svg" alt="Stylized mockup of the CATvision 2x2 live view grid using illustrative vector placeholders" caption="Figure 3 — Illustrative 2×2 Live View mockup (synthetic vector placeholders — no real camera images). Motion highlights the tile border in red."/>
      <h2>Grid controls & layouts</h2>
      <ul>
        <li><strong>Grid size:</strong> Switch between <strong>1</strong>, <strong>4</strong>, <strong>9</strong>, or <strong>16</strong> tiles using the toolbar buttons at the top.</li>
        <li><strong>Select cameras:</strong> Open the camera picker to choose which cameras appear in the grid.</li>
        <li><strong>Edit layout:</strong> Toggle layout editing to drag and drop tiles into your preferred order.</li>
        <li><strong>Motion highlight:</strong> When a camera detects motion, its tile border turns red so your eyes catch it immediately.</li>
        <li><strong>Tile toolbar:</strong> Hover (or tap on mobile) a camera tile to save a <strong>JPEG snapshot</strong> or open the <strong>fullscreen main stream</strong>.</li>
      </ul>
      <h2>Codec passthrough vs. transcoding</h2>
      <p>Cameras often send H.265 (HEVC), which saves disk space but isn't supported by every browser. CATvision gives you two modes under <strong>System → Services → Settings</strong>:</p>
      <table class="wk-tbl">
        <thead><tr><th>Mode</th><th>Pros</th><th>When to use</th></tr></thead>
        <tbody>
          <tr><td><strong>Transcode to H.264</strong> (default)</td><td>Plays reliably in virtually all browsers.</td><td>Maximum compatibility across older phones/browsers.</td></tr>
          <tr><td><strong>Native codec passthrough</strong></td><td>Very low CPU usage, best image sharpness, instant start.</td><td>Modern Safari, Edge, Chrome with H.265 hardware decode. Falls back automatically if unsupported.</td></tr>
        </tbody>
      </table>
      <${Callout} kind="tip" title="Per-browser override">
        You can test native passthrough on a single browser without changing the global setting by appending <code>?nativeVideo=1</code> to the address bar, then pressing <strong>F5</strong>.
      <//>
      <h2>PTZ (Pan-Tilt-Zoom)</h2>
      <p>If at least one camera supports PTZ, a dedicated <strong>PTZ</strong> entry appears in the main sidebar menu. Administrators can:</p>
      <ul>
        <li>Adjust movement <strong>Speed</strong> (10–100%).</li>
        <li>Press and hold <strong>▲ ▼ ◀ ▶</strong> to pan/tilt, or click <strong>■ Stop</strong> to halt movement.</li>
        <li>Jump to saved camera <strong>Presets</strong> or store the current view as a new preset number (1–255).</li>
      </ul>
      <p>You can also control PTZ directly inside the fullscreen overlay from the Live grid.</p>
    `,
  },
  {
    slug: "playback-events",
    group: "Daily Use",
    title: "Playback, Events & Faces",
    summary: "Searching recorded video, reading the timeline, reviewing events, and face snapshots.",
    keywords: "playback timeline green amber red cursor download clip mp4 mkv export events faces filter",
    render: () => html`
      <p class="wk-lead">CATvision pairs a fast 24-hour visual timeline with searchable event logs and face-capture galleries so you can locate what happened in seconds.</p>
      <${Figure} src="playback-timeline.svg" alt="Annotated playback timeline showing green recording bars, amber event markers, selected range, and red playhead" caption="Figure 4 — Reading the Playback timeline: green bars show recorded footage, amber marks indicate events, and the red cursor shows your current position."/>
      <h2>Using Playback</h2>
      <ol class="wk-steps">
        <li>Open <strong>Playback</strong> in the sidebar.</li>
        <li>Pick a <strong>camera</strong> and a <strong>date</strong>.</li>
        <li>Click anywhere along a <strong>green bar</strong> to jump straight to that timestamp, or click an <strong>amber event marker</strong> to inspect an alert.</li>
        <li>Select a range on the timeline to download a clip directly to your device.</li>
      </ol>
      <h2>Events log</h2>
      <p>The <strong>Events</strong> page lists recent camera and system events chronologically — including Motion, Line crossing, Intrusion, Region entrance/exiting, Tamper, PIR, Video loss, Disk error, Disk full, and Intercom rings. Each event links directly back to the matching moment in Playback.</p>
      <h2>Faces gallery</h2>
      <p>If your cameras support face detection and emit face-crop snapshots, open <strong>Camera management → Faces</strong> to browse thumbnails grouped chronologically. Click any thumbnail to view the larger image.</p>
      <${Callout} kind="note" title="Retention of face snapshots">
        Face snapshots are stored in <code>/data</code> and automatically cleaned up after <strong>14 days</strong> by default (configurable via <code>FACE_KEEP_DAYS</code>).
      <//>
    `,
  },
  {
    slug: "intercom",
    group: "Daily Use",
    title: "Intercom & Mobile PWA",
    summary: "Door-station monitoring, two-way audio, gate/courier buttons, and phone app setup.",
    keywords: "intercom sip door station pwa app https 8443 web push vapid courier gate lock mqtt catvision/pwa_lock/open",
    render: () => html`
      <p class="wk-lead">Add a Hikvision-compatible door station (such as a DS-KV series unit) as a camera to manage calls, talk to visitors, and open the gate from either the web panel or the installable <strong>Intercom PWA</strong> on your phone.</p>
      <${Figure} src="intercom-pwa.svg" alt="Illustration of the Intercom mobile PWA call screen with notification banner, live view, and action buttons" caption="Figure 5 — The Intercom PWA (/app/) gives one-tap access to Talk, Gate, Courier, and optional Home Assistant smart lock actions."/>
      <h2>Web panel Intercom page</h2>
      <p>Under <strong>Intercom</strong>, you can check call state (Idle, Ringing, In call), network/SIP/SD card status, door relay states, and recent device events. Administrators can:</p>
      <ul>
        <li><strong>Open door / gate</strong> (with confirmation prompt).</li>
        <li><strong>Courier mode</strong> — plays your configured message and opens door 1 automatically.</li>
        <li><strong>Talk</strong> — enables two-way audio directly from your browser microphone (G.711 µ-law).</li>
        <li><strong>Answer / Reject / Hang up</strong> active calls.</li>
      </ul>
      <h2>Installing the Mobile PWA</h2>
      <ol class="wk-steps">
        <li>Make sure TLS/HTTPS is configured under <strong>System → SSL</strong> (self-signed certificates work, or upload your own).</li>
        <li>On your phone, open <code>https://&lt;host&gt;:8443/app/</code> — HTTPS is required by browsers for microphone access, home-screen installation, and Web Push notifications.</li>
        <li>Sign in with your CATvision account. <strong>Viewers</strong> can watch the camera feed; <strong>Administrators</strong> can talk and open doors/gates.</li>
        <li>Use your browser's <strong>Add to Home Screen</strong> menu to install it like a native app.</li>
        <li>Enable <strong>Web Push notifications</strong> inside the app and tap <strong>Test</strong> to confirm rings arrive on your phone.</li>
      </ol>
      <h2>Optional: Open a smart lock via Home Assistant</h2>
      <p>The PWA includes an optional <strong>Lock</strong> button that publishes the MQTT topic <code>catvision/pwa_lock/open</code> — so you never have to store a Home Assistant access token inside CATvision. Add this automation in Home Assistant:</p>
      <${CodeBlock} title="Home Assistant automation (YAML)" code=${HA_MQTT_LOCK}/>
    `,
  },
  {
    slug: "cameras",
    group: "Administration",
    title: "Cameras & SADP Discovery",
    summary: "Adding cameras via SADP, RTSP, ONVIF, or ISAPI and tuning video/image/event settings.",
    keywords: "camera add edit delete rtsp onvif isapi sadp discovery activate ip dhcp reboot osd privacy mask",
    render: () => html`
      <p class="wk-lead">CATvision supports cameras over <strong>RTSP</strong>, <strong>ONVIF</strong>, and <strong>ISAPI</strong>. Administrators can also discover, activate, and re-IP Hikvision-compatible cameras directly from the web panel using built-in <strong>SADP Discovery</strong>.</p>
      <${Figure} src="sadp-flow.svg" alt="Four-step diagram illustrating SADP discovery: Scan LAN, Review Devices, Configure, Add to NVR" caption="Figure 6 — Hikvision SADP discovery workflow under Camera management → Cameras → ＋ → SADP (Discovery)."/>
      <h2>Adding a camera</h2>
      <p>Go to <strong>Camera management → Cameras</strong> and click the <strong>＋</strong> button. Choose one of three tabs:</p>
      <table class="wk-tbl">
        <thead><tr><th>Method</th><th>Best for</th><th>What you enter</th></tr></thead>
        <tbody>
          <tr><td><strong>SADP (Discovery)</strong></td><td>Finding Hikvision/Annke cameras on your LAN quickly.</td><td>Scan, review discovered devices, optionally activate or change IP/DHCP, then click Add.</td></tr>
          <tr><td><strong>ONVIF</strong></td><td>Most third-party IP cameras.</td><td>Camera IP, port, username, and password — CATvision discovers stream URLs automatically.</td></tr>
          <tr><td><strong>ISAPI / RTSP</strong></td><td>Hikvision-style devices or custom RTSP streams.</td><td>Name, IP, credentials, protocol, and main/sub RTSP URLs if needed.</td></tr>
        </tbody>
      </table>
      <${Callout} kind="note" title="SADP network tip">
        SADP sends UDP multicast probes to <code>239.255.255.250:37020</code>. If CATvision runs behind Docker bridge NAT, it may not see Layer-2 broadcast replies from cameras — use <strong>macvlan</strong> (own LAN IP) or host networking for reliable LAN discovery.
      <//>
      <h2>Video, image & smart event settings</h2>
      <p>All camera-level settings live inside <strong>Camera management</strong>:</p>
      <ul>
        <li><strong>Video / Audio:</strong> Bitrate, resolution, codec, frame rate, and audio input options.</li>
        <li><strong>Image → Display / OSD / Privacy mask:</strong> Brightness/contrast/exposure, draggable on-screen text overlays, and privacy mask rectangles drawn right on the snapshot preview.</li>
        <li><strong>Event settings:</strong> Basic events (Motion grid editor, Tamper, Video loss, Exception), SMD events (Line crossing, Intrusion polygon editor, Region entrance/exit, Face detection, Scene change), schedules, and linkage actions.</li>
      </ul>
      <p>Unsupported smart features are automatically dimmed in the sidebar menu based on each camera's reported capabilities.</p>
    `,
  },
  {
    slug: "storage-schedules",
    group: "Administration",
    title: "Storage, Multi-Disk & Schedules",
    summary: "Managing recording disks, quotas, continuous retention windows, schedules, and holidays.",
    keywords: "storage disks hdd quota free space overwrite continuous retention schedule holidays",
    render: () => html`
      <p class="wk-lead">CATvision separates <strong>metadata</strong> (<code>/data</code>) from <strong>video recordings</strong> (<code>/disks/&lt;name&gt;</code>). Every subfolder mounted under <code>/disks</code> automatically appears as an independent recording disk in <strong>System → Storage management</strong>.</p>
      <${Figure} src="storage-lifecycle.svg" alt="Diagram showing continuous retention window, event-only retention, and oldest-segment overwrite across multiple disks" caption="Figure 7 — How recording segments age across multiple disks before the oldest files are overwritten."/>
      <h2>Per-disk settings</h2>
      <ul>
        <li><strong>Quota & minimum free space:</strong> Cap how much of a shared drive CATvision may use and protect the OS from running out of space.</li>
        <li><strong>Overwrite oldest:</strong> Automatically rotate out the oldest segments when the quota or retention limit is reached.</li>
        <li><strong>Per-camera assignment:</strong> Route specific cameras (for example, high-bitrate 4K cameras) to dedicated HDDs.</li>
        <li><strong>Continuous retention window:</strong> Keep <em>all</em> continuous footage for the last <strong>N hours</strong>, then automatically prune non-event segments while keeping motion/alarm recordings longer.</li>
        <li><strong>Format:</strong> Deletes only CATvision recordings (<code>.mkv</code> files in the <code>cam*</code> subfolders of that disk), except segments being written at that moment. Other files and folders are kept. With a single disk the event history is deleted too. This cannot be undone.</li>
      </ul>
      <h2>Recording schedule & holidays</h2>
      <p>Administrators can configure weekly recording schedules under <strong>Camera management → Recording schedule</strong> using visual color bars (green = continuous, amber = event/motion). Define special holiday date ranges under <strong>System → Holidays</strong> so holiday rules apply automatically.</p>
      <${Callout} kind="tip" title="Disk space estimate">
        Continuous recording typically uses roughly <strong>10–40 GB per camera per day</strong> (~0.5–1.5 GB per hour, depending on resolution, bitrate, and codec — for example, a 2 Mbps stream writes ~21 GB/day). Motion-only recording usually uses far less.
      <//>
    `,
  },
  {
    slug: "integrations",
    group: "Administration",
    title: "Home Assistant, Hik-Connect & System Services",
    summary: "Connecting MQTT, hikvision_next, Hik-Connect SDK, SMTP, NTP, SSL, users, and backups.",
    keywords: "home assistant mqtt hikvision_next hik-connect sdk smtp email ntp timezone ssl tls users backup restore",
    render: () => html`
      <p class="wk-lead">Everything in CATvision is configured directly inside the web panel — no passwords or API tokens need to be hardcoded into configuration files.</p>
      <${Figure} src="integrations-hub.svg" alt="Hub diagram connecting CATvision to Home Assistant ISAPI, MQTT broker, Hik-Connect SDK, SMTP mail, and NTP time server" caption="Figure 8 — CATvision acts as a local hub bridging IP cameras with Home Assistant, Hik-Connect, email alerts, and NTP time sync."/>
      <h2>Home Assistant (two ways to integrate)</h2>
      <ul>
        <li><strong>MQTT Auto-Discovery (System → MQTT):</strong> Enter your broker host, port, and credentials. CATvision automatically publishes sensors, cameras, and event images to Home Assistant. See <code>ha/event_push.yaml</code> in the repository for a ready-made push notification helper.</li>
        <li><strong>hikvision_next (ISAPI + RTSP):</strong> Point Home Assistant's Hikvision integration at CATvision's HTTP port (<code>8080</code>) and RTSP port (<code>554</code>, mapped to container <code>7681</code>). It receives the multipart <code>alertStream</code> and JPEG snapshots just like a physical NVR.</li>
      </ul>
      <h2>Hik-Connect / SDK (port 8000)</h2>
      <p>CATvision emulates the Hikvision SDK protocol on TCP port <code>8000</code> so the Hik-Connect app can browse live view and timeline playback. By default, H.264 cameras are transcoded to H.265 for maximum compatibility with the mobile app. You can toggle experimental native H.264 passthrough under <strong>System → Services → Settings</strong>.</p>
      <h2>SMTP, NTP, SSL & Users</h2>
      <table class="wk-tbl">
        <thead><tr><th>Menu path</th><th>What it manages</th></tr></thead>
        <tbody>
          <tr><td><strong>System → SMTP</strong></td><td>Outgoing email server for event alerts with snapshot attachments and a built-in Test button.</td></tr>
          <tr><td><strong>System → NTP</strong></td><td>Built-in SNTP server (UDP 123) and IANA timezone sync. Automatically configures newly added cameras or applies to all cameras with one click.</td></tr>
          <tr><td><strong>System → SSL</strong></td><td>Self-signed or custom TLS certificate for HTTPS (<code>8443</code>) and optional HTTP → HTTPS browser redirect.</td></tr>
          <tr><td><strong>System → Users</strong></td><td>Manage accounts with two roles: <strong>Administrator</strong> (full access) and <strong>Viewer</strong> (read-only live view, playback search, and intercom video).</td></tr>
          <tr><td><strong>System → Services → Backup</strong></td><td>Export and restore CATvision configuration snapshots (with optional event database).</td></tr>
        </tbody>
      </table>
    `,
  },
  {
    slug: "troubleshooting",
    group: "Help",
    title: "Troubleshooting, Logs & Security",
    summary: "Quick fixes for common issues, exporting redacted logs, and LAN security checklist.",
    keywords: "troubleshooting help logs export redact password port 554 auth failed blank video h265 security",
    render: () => html`
      <p class="wk-lead">Most setup issues can be solved in a couple of minutes using the built-in status indicators and redacted log exporter.</p>
      <h2>Common issues & quick fixes</h2>
      <table class="wk-tbl">
        <thead><tr><th>Symptom</th><th>Likely cause</th><th>How to fix</th></tr></thead>
        <tbody>
          <tr><td><strong>Container fails to start (port 554)</strong></td><td>Another service on the host already uses RTSP port 554.</td><td>Change <code>"554:7681"</code> in <code>docker-compose.yml</code> to a free host port (e.g. <code>"8554:7681"</code>) or remove that line.</td></tr>
          <tr><td><strong>Camera shows "Auth failed"</strong></td><td>Wrong camera username or password (repeated failures pause retries temporarily).</td><td>Edit the camera credentials under <strong>Camera management → Cameras → ✎</strong>. CATvision retries automatically after the cooldown.</td></tr>
          <tr><td><strong>Blank live video in browser</strong></td><td>Browser cannot decode H.265 in native passthrough mode.</td><td>Turn off native passthrough under <strong>System → Services → Settings</strong> and press <strong>F5</strong>.</td></tr>
          <tr><td><strong>No microphone or Push in PWA</strong></td><td>Opened over plain HTTP instead of HTTPS.</td><td>Open <code>https://&lt;host&gt;:8443/app/</code> and verify your certificate under <strong>System → SSL</strong>.</td></tr>
          <tr><td><strong>SADP finds no cameras</strong></td><td>Container is isolated behind Docker bridge NAT.</td><td>Use a <strong>macvlan</strong> network (own LAN IP) so multicast UDP <code>37020</code> reaches your cameras.</td></tr>
          <tr><td><strong>Camera drops streams randomly</strong></td><td>Camera hit its concurrent RTSP session limit.</td><td>Disable extra external RTSP viewers and let clients read from CATvision instead.</td></tr>
        </tbody>
      </table>
      <h2>Exporting logs for bug reports</h2>
      <ol class="wk-steps">
        <li>Reproduce the issue so it is captured in the latest log lines.</li>
        <li>Open <strong>System → Services → Logs</strong>.</li>
        <li>Filter by service or keyword if helpful, then click <strong>Export logs</strong> to download <code>catvision-logs-&lt;date&gt;.txt</code>.</li>
        <li>For camera problems (a missing detection type, motion grid, events, streams) click <strong>Export debug ZIP</strong> instead and attach it to your report. It can take up to a minute.</li>
        <li>Review the file before sharing publicly — passwords, tokens, cookies, and PEM keys are <strong>automatically masked</strong>, but <strong>LAN IP addresses are kept</strong>.</li>
      </ol>
      <h2>What is in the debug ZIP</h2>
      <table class="wk-tbl">
        <thead><tr><th>File</th><th>Contents</th></tr></thead>
        <tbody>
          <tr><td><code>logs.txt</code></td><td>Container log.</td></tr>
          <tr><td><code>config.txt</code></td><td>CATvision settings, camera models and codecs, disks, how they are mounted and how many recordings each holds.</td></tr>
          <tr><td><code>cameras/cam&lt;N&gt;/</code></td><td>Raw ISAPI (XML) or ONVIF answers of every enabled camera, one file per resource; <code>index.txt</code> lists the response codes. CATvision only reads from the cameras.</td></tr>
          <tr><td><code>alerts.txt</code></td><td>The latest sample of each kind of camera event received since the container started. Trigger the event first (e.g. walk past the camera).</td></tr>
        </tbody>
      </table>
      <p>Passwords, keys, tokens, user names and card holder data are masked. Network, Wi-Fi, e-mail and account settings are not requested. Serial numbers, MAC and IP addresses remain.</p>
      <${Callout} kind="sec" title="LAN security checklist">
        <ul>
          <li>Run CATvision on a trusted LAN or VLAN — do not expose its ports directly to the internet.</li>
          <li>Video WebSocket port <code>7681</code> has no authentication; restrict access via firewall or reverse proxy.</li>
          <li>Protect <code>/data/nvr.db</code> and backups — camera passwords are stored inside for RTSP/ISAPI logins.</li>
          <li>Use strong, unique passwords for Administrator accounts and give Viewer accounts to read-only users.</li>
        </ul>
      <//>
    `,
  },
];

const GROUPS = [...new Set(PAGES.map(p => p.group))];

export function Manual({slug = "home"}) {
  const [q, setQ] = useState("");
  const current = PAGES.find(p => p.slug === slug) || PAGES[0];
  const idx = PAGES.findIndex(p => p.slug === current.slug);
  const prev = idx > 0 ? PAGES[idx - 1] : null;
  const next = idx < PAGES.length - 1 ? PAGES[idx + 1] : null;

  useEffect(() => {
    window.scrollTo({top: 0, behavior: "auto"});
  }, [current.slug]);

  const go = (e, target) => {
    if (e) e.preventDefault();
    location.hash = "#/manual" + (target === "home" ? "" : "/" + target);
  };

  const filtered = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s) return PAGES;
    return PAGES.filter(p =>
      p.title.toLowerCase().includes(s) ||
      p.summary.toLowerCase().includes(s) ||
      p.group.toLowerCase().includes(s) ||
      p.keywords.toLowerCase().includes(s)
    );
  }, [q]);

  const groupsToShow = GROUPS.filter(g => filtered.some(p => p.group === g));

  return html`<div class="wk-wrap">
    <aside class="wk-toc">
      <div class="wk-toc-title">CATvision Wiki Manual</div>
      <input class="wk-search" type="search" placeholder="Search manual…" value=${q} onInput=${e => setQ(e.target.value)}/>
      <nav aria-label="Manual table of contents">
        ${groupsToShow.map(g => html`<div class="wk-grp" key=${g}>
          <div class="wk-gh">${g}</div>
          ${filtered.filter(p => p.group === g).map(p => html`<a
            key=${p.slug}
            class=${"wk-link " + (p.slug === current.slug ? "on" : "")}
            href=${"#/manual" + (p.slug === "home" ? "" : "/" + p.slug)}
            onClick=${e => go(e, p.slug)}
          >${p.title}</a>`)}
        </div>`)}
        ${!groupsToShow.length && html`<div class="s" style="padding:8px 4px">No matching pages.</div>`}
      </nav>
      <div style="margin-top:14px;padding-top:10px;border-top:1px solid var(--line);font-size:13px">
        <a class="wk-link" href="https://buymeacoffee.com/elgatho" target="_blank" rel="noopener noreferrer">☕ Buy Me a Coffee</a>
        <a class="wk-link" href="https://revolut.me/krzyszr1v6" target="_blank" rel="noopener noreferrer">💳 Revolut</a>
      </div>
    </aside>
    <article class="wk-body">
      <div class="wk-crumb">
        <a href="#/manual" onClick=${e => go(e, "home")}>Manual</a>
        <span> › </span>
        <span>${current.group}</span>
        <span> › </span>
        <strong>${current.title}</strong>
      </div>
      <h1>${current.title}</h1>
      <p class="wk-sub">${current.summary}</p>
      <div class="wk-content">
        ${current.render({go})}
      </div>
      <div class="wk-pager">
        ${prev ? html`<a class="wk-pg-btn" href=${"#/manual" + (prev.slug === "home" ? "" : "/" + prev.slug)} onClick=${e => go(e, prev.slug)}>
          <small>← Previous</small><b>${prev.title}</b>
        </a>` : html`<span></span>`}
        ${next ? html`<a class="wk-pg-btn wk-pg-next" href=${"#/manual/" + next.slug} onClick=${e => go(e, next.slug)}>
          <small>Next →</small><b>${next.title}</b>
        </a>` : html`<span></span>`}
      </div>
    </article>
  </div>`;
}
