# CATvision

Lekki, **samodzielnie hostowany rejestrator wideo (NVR) napisany w Pythonie**. Łączy się z kamerami IP (RTSP/ONVIF), nagrywa je, a na zewnątrz udaje rejestrator w stylu Hikvision. Dzięki temu aplikacja mobilna Hik-Connect i integracja Home Assistant `hikvision_next` działają także z kamerami bez własnej chmury.

*(English version: [README.md](README.md))*

> **Zastrzeżenie.** CATvision jest niezależnym projektem, **niepowiązanym z firmami** Hangzhou Hikvision Digital Technology, Annke, EZVIZ, Dahua ani żadnym innym producentem i przez nie niewspieranym. Hikvision, Hik-Connect, ISAPI, Annke, EZVIZ i Dahua są znakami towarowymi ich właścicieli i występują tu wyłącznie opisowo, w celu wskazania zgodności. Protokoły zaimplementowano w celu zapewnienia interoperacyjności. Repozytorium nie zawiera firmware'u ani kodu producentów.

![Przegląd](docs/screenshots/02-overview.png)

## Funkcje

- **Podgląd na żywo** – siatka 1/4/9/16, wybór kamer i układ zapamiętywane w przeglądarce, pełny ekran (strumień główny), zrzuty JPEG, strumieniowanie przez WebSocket o niskim opóźnieniu.
- **Nagrywanie i odtwarzanie** – nagrywanie ciągłe lub tylko po ruchu, odtwarzanie z osią czasu i przewijaniem, retencja per kamera i per dysk.
- **Wiele dysków** – każdy katalog w `/disks/<nazwa>` to osobny dysk; limit, minimalne wolne miejsce, nadpisywanie najstarszych, przypisanie kamery do dysku, „retencja ciągła” (pełne nagrania przez N godzin, potem tylko fragmenty ze zdarzeniami).
- **Zdarzenia** – detekcja ruchu, alarmy z kamer, dziennik zdarzeń, obrazy ostatniego zdarzenia, powiadomienia e-mail (SMTP), harmonogramy i święta.
- **Ustawienia obrazu** – parametry strumienia, OSD, maski prywatności, PTZ.
- **Domofon** – integracja stacji drzwiowej przez SIP i [aplikacja PWA](#pwa-domofonu) (odbieranie, rozmowa, otwarcie drzwi).
- **Home Assistant** – auto-discovery MQTT (sensory, kamery, obrazy zdarzeń, pomocnik powiadomień w `ha/event_push.yaml`) oraz endpoint ISAPI zgodny z `hikvision_next`.
- **Wykrywanie Hikvision SADP** – skanowanie lokalnej podsieci L2 (UDP multicast `239.255.255.250:37020`) w poszukiwaniu kamer, szybkie dodawanie jako urządzenia ISAPI, aktywacja nieaktywnych urządzeń, zmiana ustawień sieciowych (IP/maska/brama/DHCP) oraz restart. Dostępne dla administratora w: **Camera management → Cameras → ＋ (*Add camera*) → SADP (Discovery)**.
- **Zgodność z Hik-Connect** – emulacja protokołów ISAPI, ONVIF i SDK (port 8000), więc aplikacja mobilna widzi podgląd i nagrania.
- **PWA na telefon** – instalowalna aplikacja z powiadomieniami Web Push.
- **Wszystko konfiguruje się w panelu WWW** – konta, kamery, dyski, SMTP, MQTT, certyfikat TLS. W plikach i kodzie nie ma żadnych haseł.
- **Kopie zapasowe** konfiguracji.
- UI bez kroku budowania (Preact + htm w repozytorium, bez CDN – działa offline).

## Szybki start

```bash
git clone https://github.com/elgatho/catvision.git
cd catvision
docker compose -f deploy/docker-compose.yml up -d --build
```

Albo użyj gotowego obrazu (publikowanego do GHCR przy każdym tagu `v*`):

```bash
docker compose -f deploy/docker-compose.ghcr.yml up -d
```

Otwórz `http://<host>:8080/ui/`. Przy pierwszym uruchomieniu CATvision poprosi o **utworzenie konta administratora** – nie ma haseł domyślnych:

![Konfiguracja pierwszego uruchomienia](docs/screenshots/01-first-run-setup.png)

Następnie dodaj kamery w *Camera management* (adresy RTSP strumienia głównego i dodatkowego, protokół ONVIF lub ISAPI), a resztę ustaw w panelu. Nagrania trafiają do wolumenu `./data`, dodatkowe dyski montuj jako `/disks/<nazwa>`.

Opcjonalne zmienne środowiskowe (patrz `deploy/docker-compose.yml`): `TZ`, `NVR_USER`/`NVR_PASSWORD` (jednorazowe utworzenie pierwszego konta bez UI), `REC_SEG`, `KEEP_DAYS`, `MOTION_ONLY`.

Porty: `8080` HTTP (UI, ISAPI), `8443` HTTPS, `7681/7682` WebSocket, `8000` SDK, `5060/udp` SIP.

## PWA domofonu

Mała, instalowalna aplikacja webowa do stacji drzwiowej jest pod adresem `https://<host>:8443/app/` (użyj HTTPS – przeglądarki pozwalają na mikrofon, dodanie do ekranu głównego i Web Push tylko w bezpiecznym kontekście; certyfikat ustawia się w panelu: *System → SSL*). Przeznaczona na ekran główny telefonu:

- **Ekran połączenia** – podgląd z kamery domofonu. Powiadomienia Web Push otwierają go bezpośrednio po dzwonku (`/app/?cam=<id>`).
- **Talk** – odebranie połączenia i rozmowa przez mikrofon telefonu (do stacji drzwiowej idzie G.711 µ-law) z podsłuchem na żywo; zakończenie rozmowy rozłącza połączenie.
- **Furtka / kurier** – przycisk otwarcia furtki oraz „kurier” (odtwarza komunikat, po nim otwiera furtkę) – polecenia dla stacji drzwiowej.
- **Otwarcie zamka przez Home Assistanta** – opcjonalny przycisk publikuje wiadomość MQTT (`catvision/pwa_lock/open`), którą podpinasz pod automatyzację HA (np. inteligentny zamek); CATvision nie przechowuje tokenu HA.
- **Web Push** – powiadomienia o dzwonku z zapisem/wypisaniem i testem w aplikacji (klucze VAPID powstają przy pierwszym użyciu; `cryptography` jest w obrazie).
- Logowanie kontem CATvision. Konto „viewer” widzi tylko podgląd; rozmawiać i otwierać drzwi/furtkę może tylko administrator.

Samą stację drzwiową (SIP, zdarzenia ISAPI, polecenia `VideoIntercom`) konfiguruje się w panelu, zakładka *Intercom*.

## Zrzuty ekranu

Zobacz tabelę w [README.md](README.md#screenshots) oraz katalog `docs/screenshots/`.

## Zgłaszanie błędów i przesyłanie logów

Kamera nie działa albo coś zachowuje się źle? [Załóż issue](https://github.com/elgatho/catvision/issues/new) i dołącz logi – to najszybszy sposób, bym dodał obsługę innych modeli kamer.

1. Otwórz panel → **System → Services → Logs** (najpierw odtwórz problem, żeby trafił do logu).
2. Kliknij **Export logs** – pobierzesz plik `catvision-logs-<data>.txt`.
3. Plik ma zamaskowane hasła, tokeny i cookies, ale **adresy IP zostają** – otwórz go i sprawdź przed publikacją.
4. Załóż [nowe issue](https://github.com/elgatho/catvision/issues/new), opisz co się stało (marka/model kamery, firmware, RTSP/ONVIF/ISAPI) i przeciągnij plik `.txt` do zgłoszenia.

## Bezpieczeństwo

Zobacz [SECURITY.md](SECURITY.md). Uruchamiaj w zaufanej sieci lokalnej i nie wystawiaj do internetu.

## Wsparcie projektu

Jeśli CATvision Ci się przydaje, możesz wesprzeć rozwój projektu na [Buy Me a Coffee](https://buymeacoffee.com/elgatho) lub przez [Revolut](https://revolut.me/krzyszr1v6).

## Licencja

[MIT](LICENSE). Komponenty zewnętrzne: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
