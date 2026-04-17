# ☁️ CF Tunnel Manager

Eine TUI-App (Terminal User Interface) zum Verwalten von Cloudflare Tunnels.
Gebaut mit Python & Textual. Plug & Play, alles automatisch!

---

## Features

- 📋 **Alle Tunnels anzeigen** – aktive, inaktive, alle auf einen Blick
- ➕ **Neue Tunnels erstellen** – mit DNS-Verknüpfung, Hostname & Local-Service
- ▶️ **Start / Stop** – Tunnels on-demand starten und stoppen
- 🔁 **Autostart** – systemd User-Services für automatischen Start
- 📄 **Config-Files** – automatisch generiert unter `~/.cf_tunnel_manager/`
- 🔐 **Sicherer Token-Speicher** – nur du kannst die Config lesen (chmod 600)

---

## Voraussetzungen

- Debian/Ubuntu Linux
- conda (Miniconda oder Anaconda)
- Cloudflare Account mit API Token (Tunnel + DNS Edit Permissions)

---

## Installation

### 1. cloudflared einloggen (einmalig!)
```bash
cloudflared tunnel login
```
Dieser Befehl öffnet den Browser – Cloudflare-Login, Zone auswählen, fertig.
Das erstellt `~/.cloudflared/cert.pem` – wird für Tunnel-Erstellung gebraucht.

### 2. Setup-Script ausführen
```bash
chmod +x setup.sh
./setup.sh
```

Das Script macht automatisch:
- Conda-Env `cf-tunnel-manager` mit Python 3.11 erstellen
- Alle Python-Dependencies installieren
- cloudflared installieren (falls nicht vorhanden)
- Launcher unter `~/.local/bin/cf-tunnels` anlegen

### 3. Starten
```bash
cf-tunnels
```

---

## Erster Start – Setup

Beim ersten Start wirst du nach deinen Cloudflare-Credentials gefragt:

1. **API Token** – Im Cloudflare Dashboard unter:
   `Mein Profil → API Tokens → Token erstellen`
   
   Benötigte Permissions:
   - `Account > Cloudflare Tunnel > Edit`
   - `Zone > DNS > Edit`
   - `Zone > Zone > Read`

2. **Account ID** – Im Cloudflare Dashboard rechts in der Sidebar

Alles wird in `~/.cf_tunnel_manager/config.yaml` gespeichert (nur du kannst lesen).

---

## Neuen Tunnel erstellen

Drücke **N** oder klicke "➕ Neuer Tunnel":

| Feld | Beschreibung | Beispiel |
|------|-------------|---------|
| Tunnel Name | Eindeutiger Name | `my-app` |
| Hostname | Öffentliche Domain | `app.meinedomain.com` |
| Lokaler Service | Wohin der Tunnel zeigt | `http://localhost:3000` |
| Zone ID | CF Zone ID der Domain | `abc123...` |
| Autostart | systemd-Service aktivieren? | ✅/❌ |

Die App macht dann automatisch:
1. Tunnel via `cloudflared tunnel create` erstellen
2. Credentials-File speichern
3. Config-YAML generieren
4. DNS-CNAME via CF API setzen
5. (Optional) systemd User-Service erstellen & aktivieren

---

## Tastenkürzel

| Taste | Aktion |
|-------|--------|
| `N` | Neuen Tunnel erstellen |
| `S` | Ausgewählten Tunnel Start/Stop |
| `D` | Details anzeigen |
| `R` | Liste aktualisieren |
| `Q` | Beenden |

---

## Config-Struktur

```
~/.cf_tunnel_manager/
├── config.yaml          # API Token, Account ID, Tunnel-Configs
└── tunnels/
    ├── my-app.yaml      # cloudflared Config für my-app
    ├── my-app.json      # Tunnel-Credentials
    ├── my-app.pid       # PID wenn der Tunnel läuft
    └── my-app.log       # Log-Output des Tunnels
```

### Beispiel config.yaml
```yaml
api_token: "dein_api_token"
account_id: "deine_account_id"
tunnels:
  - name: my-app
    tunnel_id: "abc-123-..."
    hostname: app.meinedomain.com
    local_service: http://localhost:3000
    zone_id: "zone_id_hier"
    autostart: true
```

---

## Troubleshooting

**cloudflared nicht gefunden?**
```bash
sudo curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
  -o /usr/local/bin/cloudflared && sudo chmod +x /usr/local/bin/cloudflared
```

**Tunnel startet nicht?**  
Log checken: `cat ~/.cf_tunnel_manager/tunnels/<name>.log`

**DNS wird nicht gesetzt?**  
Stelle sicher, dass dein API Token die `Zone > DNS > Edit` Permission hat.  
Dann manuell:
```bash
cloudflared tunnel route dns <tunnel-name> <hostname>
```

**cert.pem fehlt?**  
```bash
cloudflared tunnel login
```
