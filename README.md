# OpenRolle

Open-Source-Steuerung für Indoor-Trainer: Lade eine GPX-Strecke, verbinde deinen Smart-Trainer
per Bluetooth – und der Widerstand folgt der Steigung der Strecke. Die Anzeige läuft im Browser.

> **Status:** frühe Entwicklung (v0.1). Rechne mit Ecken und Kanten.

## Funktionen

- **Bluetooth-Trainer (FTMS):** liest Leistung, Kadenz und Geschwindigkeit und sendet die
  aktuelle Steigung an den Trainer (Simulationsmodus).
- **GPX-Strecken:** Höhenprofil, Distanz und geglättete Steigung; eine erfundene Demo-Runde
  (~5 km, bis 10 %) ist dabei.
- **Live-Anzeige im Browser:** Werte, Höhenprofil mit Positionsmarker, Karte, Herzfrequenzzonen.
- **Auto-Pause:** pausiert, wenn du aufhörst zu treten, und fährt weiter, sobald du wieder trittst.
- **Geräte merken:** verbindet sich beim Start automatisch mit dem zuletzt genutzten Trainer.
- **Simulator:** alles lässt sich auch ganz ohne Hardware ausprobieren.

## Voraussetzungen

- Python 3.12 oder neuer und [uv](https://docs.astral.sh/uv/)
- Für echte Trainer: Bluetooth Low Energy (macOS, Linux oder Windows) und ein Trainer mit FTMS
  (die meisten aktuellen Smart-Trainer)

## Installation

```
git clone https://github.com/pauscht/openrolle.git
cd openrolle
uv sync
```

## Benutzung

```
uv run openrolle                            # Bluetooth-Trainer suchen und verbinden
uv run openrolle --trainer sim              # ohne Hardware: simulierter Trainer
uv run openrolle --gpx ~/Touren/runde.gpx   # eigene GPX-Strecke fahren
uv run openrolle --trainer scan             # Bluetooth-Geräte in der Nähe auflisten
```

Danach <http://127.0.0.1:8000> im Browser öffnen.

| Option | Bedeutung | Standard |
| --- | --- | --- |
| `--trainer` | `ftms` (Bluetooth), `sim` (simuliert), `mock` (für Tests), `scan` (Geräte auflisten) | `ftms` |
| `--gpx DATEI` | GPX-Strecke, die gefahren wird | Demo-Runde |
| `--zeitraffer FAKTOR` | Simulation schneller als Echtzeit, z. B. `5` | `1` |
| `--host` / `--port` | Adresse des Webservers | `127.0.0.1` / `8000` |

**Tipp:** Viele Trainer erlauben nur eine Bluetooth-Verbindung gleichzeitig. Trenne vorher
Zwift, Garmin oder die Hersteller-App.

## Datenschutz

OpenRolle läuft komplett lokal: kein Konto, keine Cloud, keine Telemetrie.
Gespeichert wird nur eine kleine Liste deiner Bluetooth-Geräte (Name, Adresse, letzte Verbindung)
in `~/.openrolle/devices.db`, damit die automatische Verbindung klappt. Löschen ist jederzeit
möglich.

## Sicherheit

Der Server lauscht standardmäßig nur auf `127.0.0.1` und nimmt Steuerbefehle nur von der eigenen
Seite an. Mit `--host 0.0.0.0` ist er im ganzen Netzwerk erreichbar – es gibt keine Anmeldung,
jeder im Netz kann dann den Trainer steuern.

Sicherheitslücken bitte nicht als öffentliches Issue melden, sondern über
[GitHub Security Advisories](https://github.com/pauscht/openrolle/security/advisories/new).

## Entwicklung

```
uv run pytest
```

Der Kern (`core/`) kennt kein Bluetooth; Trainer, GPX und Gerätespeicher sind austauschbare
Adapter (`adapters/`). Beiträge sind willkommen – am besten zuerst ein Issue aufmachen.

## Lizenz

[MIT](LICENSE)
