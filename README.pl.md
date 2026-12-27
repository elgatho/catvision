<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="ui/logo-light.svg">
    <img src="ui/logo.svg" alt="CATvision" height="58">
  </picture>
</p>

<h3 align="center">Prosty, prywatny i lokalny rejestrator kamer do domu</h3>

<p align="center">
  Oglądaj kamery, odbieraj domofon, przeglądaj nagrania i łącz z Home Assistant —<br>
  wszystko w jednym lekkim kontenerze Docker. Bez chmury. Bez abonamentów.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Licencja: MIT" src="https://img.shields.io/badge/license-MIT-0d9488?style=flat-square"></a>
  <a href="https://github.com/elgatho/catvision/pkgs/container/catvision"><img alt="Obraz Docker" src="https://img.shields.io/badge/docker-GHCR-0f766e?style=flat-square&logo=docker&logoColor=white"></a>
  <img alt="Self-hosted" src="https://img.shields.io/badge/self--hosted-100%25_lokalnie-14b8a6?style=flat-square">
  <a href="https://buymeacoffee.com/elgatho"><img alt="Buy Me a Coffee" src="https://img.shields.io/badge/wsparcie-Buy_Me_a_Coffee-ffdd00?style=flat-square&logo=buymeacoffee&logoColor=000"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Polski</b> · <a href="#szybki-start">Szybki start</a> · <a href="#zrzuty-ekranu">Zrzuty ekranu</a> · <a href="#specyfikacja-techniczna">Specyfikacja techniczna</a>
</p>

---

<p align="center">
  <img src="docs/screenshots/live.png" alt="Podgląd na żywo CATvision" width="100%">
  <br><sub><i>Podgląd na żywo z alarmami ruchu, zrzutami ekranu, dźwiękiem oraz jasnym i ciemnym motywem (obraz z kamer rozmyty dla prywatności).</i></sub>
</p>

## Dlaczego CATvision?

Większość systemów kamer zmusza do wyboru między toporną aplikacją producenta a płatną chmurą. **CATvision** zatrzymuje wszystko na Twoim serwerze:

- **Nagrania zostają u Ciebie** — zapis trafia wprost na Twoje dyski, nigdy na obce serwery.
- **Działa z kamerami, które już masz** — Hikvision, Annke oraz standardowe kamery sieciowe (ONVIF/RTSP) współpracują obok siebie.
- **Wygodne dla każdego domownika** — przejrzysty interfejs na komputer, tablet i telefon bez zawiłego żargonu.
- **Jeden lekki kontener** — uruchamiasz szybko przez `docker compose` na domowym serwerze lub mini PC.

---

## Co potrafi CATvision?

| Funkcja | Co zyskujesz |
|---|---|
| **Podgląd na żywo** | Oglądaj 1, 4, 9 lub 16 kamer naraz, filtruj i układaj kolejność przeciąganiem, powiększaj dowolną kamerę na cały ekran z dźwiękiem i szybkim zrzutem zdjęcia. |
| **Odtwarzanie i oś czasu** | Wybierz kamerę i dzień, kliknij w zielony pasek nagrań, zatrzymuj/wznawiaj, przyspieszaj (2× / 4×), przeskakuj do kolejnego zdarzenia albo zapisz fragment jako plik MP4. |
| **Zdarzenia i zdjęcia twarzy** | Przejrzysta lista ruchu, dzwonków i alertów z nazwą kamery i czasem trwania. Kliknięcie przenosi od razu do odpowiedniego momentu nagrania. |
| **Automatyczne wykrywanie kamer** | Skanuj domową sieć, żeby znaleźć zgodne kamery Hikvision bez szukania adresów IP. Ustawiaj hasła, sieć, restart i dodawaj kamery prosto z przeglądarki. |
| **Wiele dysków nagrań** | Używaj jednego dysku lub kilku. Ustaw liczbę dni przechowywania, rezerwę wolnego miejsca, automatyczne nadpisywanie najstarszych nagrań i przypisuj kamery do wybranych dysków. |
| **Domofon i aplikacja na telefon** | Odbieraj połączenia z wideodomofonu na telefonie, rozmawiaj dwukierunkowo, otwieraj furtkę, używaj **trybu kurier** (komunikat + otwarcie) i odbieraj powiadomienia push. |
| **Sterowanie obrotowe (PTZ)** | Przytrzymaj strzałkę, aby obracać kamerę, puść, aby zatrzymać. Reguluj prędkość i zapisuj ulubione ujęcia. |
| **Home Assistant i aplikacje mobilne** | Łatwa integracja z Home Assistant (automatyczne sensory, kamery i obrazy zdarzeń) oraz zgodność z Hik-Connect (aplikacja mobilna Hikvision). |
| **Maski prywatności i strefy** | Zasłaniaj okna sąsiadów lub ulicę myszką albo palcem na telefonie. Ustawiaj siatkę ruchu, linie przekroczenia i harmonogramy. |
| **Wbudowana instrukcja (wiki)** | 10-rozdziałowy poradnik po angielsku z wyszukiwarką, diagramami i gotowymi przykładami konfiguracji dostępny w samym panelu. |
| **Jasny i ciemny motyw** | Wygodne przełączanie trybu jasnego i ciemnego w menu oraz na ekranie logowania, pełne menu mobilne i dolny pasek nawigacji. |
| **Kopie zapasowe i alerty** | Eksport i przywracanie ustawień jednym kliknięciem, synchronizacja zegarów kamer, powiadomienia e-mail ze zdjęciem oraz opcjonalne HTTPS. |

---

## Zrzuty ekranu

*(Podglądy z kamer zostały rozmyte ze względów prywatności.)*

| Przegląd systemu | Odtwarzanie i oś czasu |
| :---: | :---: |
| ![Przegląd systemu](docs/screenshots/overview.png) | ![Odtwarzanie](docs/screenshots/playback.png) |
| Stan systemu, CPU/RAM, dyski i tabela kamer | Kolorowa oś czasu, zdarzenia, prędkość i eksport MP4 |

| Lista zdarzeń | Zarządzanie kamerami |
| :---: | :---: |
| ![Zdarzenia](docs/screenshots/events.png) | ![Kamery](docs/screenshots/cameras.png) |
| Odświeżanie na żywo — kliknij, aby odtworzyć nagranie | Statusy, funkcje kamer oraz szybka edycja i pauza |

| Wbudowany podręcznik | Wersja mobilna |
| :---: | :---: |
| ![Manual](docs/screenshots/manual.png) | <img src="docs/screenshots/mobile.png" alt="Widok mobilny" width="160"> |
| Dokumentacja offline i przykłady prosto w panelu | Wygodny widok 1 kolumny z dolnym paskiem zakładek |

---

## Szybki start

Wystarczy serwer z Linuxem (lub mini PC / NAS) z zainstalowanym **Dockerem** i **Docker Compose**.

### 1. Uruchom CATvision

Skopiuj poniższy plik jako `compose.yaml` (działa w Dockhand, Portainerze, Dockge i zwykłym Docker Compose — bez `git clone`):

```yaml
services:
  catvision:
    image: ghcr.io/elgatho/catvision:latest
    restart: unless-stopped
    environment:
      TZ: Europe/Warsaw   # zmień na swoją strefę czasową
      DEVICE_TZ: Europe/Warsaw
    ports:
      - "8080:8080"       # Panel WWW i API
      - "554:7681"        # RTSP dla Home Assistant (zmień lewą stronę, jeśli 554 jest zajęty)
      - "7681:7681"       # Strumieniowanie na żywo i nagrania
      - "8000:8000"       # Zgodność z aplikacją Hik-Connect
      # Odkomentuj dla HTTPS i aplikacji domofonu (/app/):
      # - "8443:8443"
      # - "7682:7682"
      # - "5060:5060/udp"
    volumes:
      - ${DATA_DIR:-./data}:/data
      # Opcjonalne dodatkowe dyski nagrań (pojawią się w System -> Storage):
      # - /sciezka/do/dysku:/disks/hdd1
```

Następnie uruchom:

```bash
docker compose up -d
```

> **Uwaga:** Masz już Frigate, go2rtc albo inną usługę na porcie `554`? Zmień `"554:7681"` na wolny port (albo usuń tę linię).
>
> **Wolisz sklonować repozytorium?** Użyj `git clone https://github.com/elgatho/catvision.git && cd catvision && docker compose -f deploy/docker-compose.ghcr.yml up -d` (albo z `--build` i `deploy/docker-compose.yml`).
>
> **Aktualizacja:** `docker compose pull && docker compose up -d`

### 2. Utwórz konto administratora

Otwórz w przeglądarce **`http://<ip-twojego-serwera>:8080/ui/`**.

Nie ma **żadnych domyślnych haseł**. Przy pierwszym uruchomieniu kreator przeprowadzi Cię przez utworzenie konta administratora.

### 3. Dodaj kamery

1. Wejdź w **Cameras & rules → All cameras** i kliknij **+ Add camera**.
2. Wybierz **Find on my network**, aby automatycznie wykryć zgodne kamery (albo wpisz adres IP ręcznie).
3. Zapisz — podgląd i nagrywanie ruszą od razu.

Nagrania trafiają do katalogu `./data` (lub do lokalizacji wskazanej w `DATA_DIR`). Chcesz zapisywać wideo na osobnym dysku lub udziale NAS? Podmontuj dowolny katalog jako `/disks/<nazwa>` w pliku `compose.yaml` — pojawi się automatycznie w **System → Storage**.

> **Wskazówka:** Aby odciążyć procesor na słabszym sprzęcie, możesz włączyć bezpośrednie przekazywanie obrazu w **System → Services → Settings** (bez ponownego kodowania, z automatycznym powrotem do konwersji, gdy przeglądarka tego potrzebuje).

---

## Aplikacja domofonu na telefon

Jeśli masz obsługiwany wideodomofon, pod adresem **`https://<ip-twojego-serwera>:8443/app/`** dostępna jest lekka aplikacja, którą możesz dodać do ekranu głównego telefonu.

> **Zanim otworzysz `/app/`:** odkomentuj porty `8443`, `7682` oraz `5060/udp` w `compose.yaml` (minimalny plik `deploy/docker-compose.ghcr.yml` domyślnie ich nie wystawia). Przeglądarki wymagają HTTPS dla mikrofonu, instalacji na ekranie głównym i powiadomień push. W sieci domowej możesz jednorazowo zaakceptować wbudowany certyfikat self-signed albo wgrać własny w **System → Secure access**.

- **Powiadomienia o dzwonku** otwierające się od razu na kamerze domofonu.
- **Rozmowa dwukierunkowa** prosto z przeglądarki telefonu.
- **Przyciski furtki i kuriera** — otwarcie furtki lub komunikat głosowy z otwarciem.
- **Opcjonalne otwieranie zamka przez Home Assistant** (bez zapisywania tokenu HA w CATvision).
- **Konta dla rodziny:** konto podglądu może oglądać obraz; otwierać drzwi i zmieniać ustawienia może tylko administrator.

---

## Pomoc i zgłaszanie błędów

Kamera nie działa tak jak powinna? Logi to najszybszy sposób na rozwiązanie problemu:

1. Odtwórz problem, żeby zapisał się w logu.
2. Otwórz **System → Services → Logs**.
3. Kliknij **Export debug ZIP** (hasła, tokeny i ciasteczka są automatycznie ukryte — paczka zawiera surowe odpowiedzi kamer; przed publikacją sprawdź adresy IP i MAC oraz numery seryjne).
4. [Załóż zgłoszenie na GitHubie](https://github.com/elgatho/catvision/issues/new), podaj markę/model kamery i dołącz plik ZIP.

---

## Bezpieczeństwo i zastrzeżenie

- **Używaj lokalnie:** CATvision jest przeznaczony do zaufanej sieci domowej (lub VPN). Nie wystawiaj go bezpośrednio do internetu. Więcej informacji: [SECURITY.md](SECURITY.md).
- **Niezależny projekt:** CATvision nie jest powiązany z firmami Hangzhou Hikvision Digital Technology, Annke, EZVIZ, Dahua ani żadnym innym producentem. Nazwy marek i protokołów służą wyłącznie do opisu zgodności.

---

## Wsparcie projektu

Jeśli CATvision Ci się przydaje, możesz wesprzeć rozwój na [Buy Me a Coffee](https://buymeacoffee.com/elgatho) lub przez [Revolut](https://revolut.me/krzyszr1v6).

---

## Specyfikacja techniczna

<details>
<summary><b>Kliknij, aby rozwinąć: porty, zmienne środowiskowe i architektura</b></summary>

### Platforma

- Gotowy obraz GHCR (`ghcr.io/elgatho/catvision:latest`) jest budowany dla **`linux/amd64`**.

### Porty

| Port | Zastosowanie |
|---|---|
| `8080/tcp` | Panel WWW i HTTP ISAPI |
| `8443/tcp` | Panel WWW po HTTPS i aplikacja domofonu PWA (`/app/`) |
| `554/tcp` | RTSP (przekierowane do portu `7681` kontenera pod Home Assistant) |
| `7681/tcp` | Strumieniowanie WebSocket live i playback (HTTP) |
| `7682/tcp` | Strumieniowanie WebSocket live i playback (HTTPS/WSS) |
| `8000/tcp` | Port SDK zgodny z Hik-Connect |
| `5060/udp` | Domofon SIP |
| `123/udp` | Wbudowany serwer czasu NTP dla kamer |

> Jeśli port `554` jest już zajęty na Twoim hoście, zmień lewą stronę mapowania `"554:7681"` w pliku Compose na wolny port lub usuń tę linię.

### Zmienne środowiskowe

Wszystkie główne opcje (kamery, użytkownicy, dyski, SMTP, MQTT, TLS, passthrough) konfiguruje się w panelu WWW. Opcjonalne wartości startowe w Compose:

| Zmienna | Opis |
|---|---|
| `TZ` / `DEVICE_TZ` | Strefa czasowa kontenera i urządzenia (np. `Europe/Warsaw`) |
| `NVR_USER` / `NVR_PASSWORD` | Jednorazowe utworzenie pierwszego konta administratora bez UI |
| `HTTPS_PORT` | Zewnętrzny port HTTPS używany przy przekierowaniach i PWA |
| `REC_SEG` | Długość segmentu nagrania w sekundach |
| `KEEP_DAYS` | Domyślny czas przechowywania nagrań w dniach |
| `MOTION_ONLY` | `1` = nagrywanie po ruchu/zdarzeniach, `0` = nagrywanie ciągłe |
| `BROWSER_NATIVE_PASSTHROUGH` | Domyślne przekazywanie H.264/H.265 do przeglądarki (przełączane w UI) |
| `SDK_H264_PASSTHROUGH` | Eksperymentalne H.264 dla klientów SDK Hik-Connect (przełączane w UI) |

### Architektura i protokoły

- **Środowisko:** biblioteka standardowa Python 3.11 + `cryptography` (Web Push / VAPID) + `ffmpeg` (opcjonalne transkodowanie i nagrywanie).
- **Frontend:** lokalny Preact + htm + inline SVG — bez procesu budowania, bez zewnętrznych CDN, działa w pełni offline.
- **Punkt startowy:** `aio.py` nadzoruje moduły usług (`relay`, `isapi_server`, `ws_stream`, `sdk_server`, `recorder`, `motion`).
- **Zgodność:**
  - Kamery: RTSP, ONVIF, ISAPI, wykrywanie Hikvision SADP (UDP multicast `239.255.255.250:37020`).
  - Integracje: Home Assistant `hikvision_next` (ISAPI + `alertStream`), MQTT auto-discovery (szablon w `ha/event_push.yaml`), Hik-Connect SDK (`:8000`).
  - Domofon: SIP, ISAPI `VideoIntercom`, powiadomienia Web Push, dwukierunkowe audio G.711 µ-law.
- **Smoke test:** `python3 tests/smoke.py http://<host>:8080`
- **Licencja:** [MIT](LICENSE) · Komponenty zewnętrzne: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

</details>
