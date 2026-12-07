# Security

CATvision is intended for use on a trusted local network. **Do not expose it directly to the internet.**

- There are no built-in default credentials. On first start the web UI shows a *Setup* screen where you create the administrator account.
- Camera, SMTP and MQTT passwords are stored in the data volume (`/data`: `nvr.db`, `auth.json`, `mqtt.json`) – protect and back up that volume accordingly.
- Use the *System → SSL* page or put the service behind a reverse proxy with a certificate you trust.

Report vulnerabilities privately via GitHub Security Advisories on this repository.
