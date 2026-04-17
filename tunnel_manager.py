"""
Tunnel Manager – Kommuniziert mit cloudflared CLI und Cloudflare API
"""

import json
import os
import subprocess
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Tuple

import requests
import yaml

from config import ConfigManager

TUNNEL_CONFIG_DIR = Path.home() / ".cf_tunnel_manager" / "tunnels"
CLOUDFLARED_BIN = shutil.which("cloudflared") or "/usr/local/bin/cloudflared"


@dataclass
class TunnelInfo:
    name: str
    tunnel_id: Optional[str] = None
    hostname: Optional[str] = None
    local_service: Optional[str] = None
    zone_id: Optional[str] = None
    autostart: bool = False
    is_running: bool = False
    config_path: Optional[Path] = None
    pid: Optional[int] = None


class TunnelManager:
    """Verwaltet Cloudflare Tunnels via cloudflared CLI + CF API."""

    def __init__(self, config: ConfigManager):
        self.config = config
        TUNNEL_CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    # ──────────────── CF API Helpers ────────────────

    def _cf_headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.config.api_token}",
            "Content-Type": "application/json",
        }

    def _api_get(self, path: str) -> dict:
        url = f"https://api.cloudflare.com/client/v4{path}"
        r = requests.get(url, headers=self._cf_headers(), timeout=15)
        return r.json()

    def _api_post(self, path: str, data: dict) -> dict:
        url = f"https://api.cloudflare.com/client/v4{path}"
        r = requests.post(url, headers=self._cf_headers(), json=data, timeout=15)
        return r.json()

    def _api_put(self, path: str, data: dict) -> dict:
        url = f"https://api.cloudflare.com/client/v4{path}"
        r = requests.put(url, headers=self._cf_headers(), json=data, timeout=15)
        return r.json()

    # ──────────────── Running Process Check ────────────────

    def _get_running_tunnels(self) -> dict[str, int]:
        """Gibt {tunnel_name: pid} zurück für laufende cloudflared-Prozesse."""
        running = {}
        try:
            result = subprocess.run(
                ["pgrep", "-a", "cloudflared"],
                capture_output=True, text=True
            )
            for line in result.stdout.strip().splitlines():
                parts = line.split(None, 1)
                if len(parts) == 2:
                    pid, cmd = parts
                    # Suche tunnel-name in der Commandline
                    if "tunnel" in cmd and "run" in cmd:
                        # Extrahiere Tunnel-Namen aus cmd
                        words = cmd.split()
                        for i, w in enumerate(words):
                            if w == "run" and i + 1 < len(words):
                                tname = words[i + 1]
                                running[tname] = int(pid)
        except Exception:
            pass
        return running

    def _get_pid_file(self, tunnel_name: str) -> Path:
        return TUNNEL_CONFIG_DIR / f"{tunnel_name}.pid"

    def _is_tunnel_running(self, tunnel_name: str) -> Tuple[bool, Optional[int]]:
        """Prüft ob Tunnel läuft via PID-File."""
        pid_file = self._get_pid_file(tunnel_name)
        if pid_file.exists():
            try:
                pid = int(pid_file.read_text().strip())
                # Prüfe ob Prozess noch läuft
                os.kill(pid, 0)
                return True, pid
            except (ProcessLookupError, ValueError, PermissionError):
                pid_file.unlink(missing_ok=True)
        return False, None

    # ──────────────── List Tunnels ────────────────

    def list_tunnels(self) -> list[TunnelInfo]:
        """Holt alle Tunnels (API + lokale Config) und merged sie."""
        tunnels: list[TunnelInfo] = []
        local_configs = {t["name"]: t for t in self.config.get_tunnels_config()}

        # 1. Cloudflare API
        try:
            resp = self._api_get(f"/accounts/{self.config.account_id}/cfd_tunnel")
            if resp.get("success"):
                for t in resp.get("result", []):
                    if t.get("deleted_at"):
                        continue
                    name = t["name"]
                    local = local_configs.get(name, {})
                    is_running, pid = self._is_tunnel_running(name)

                    config_path = TUNNEL_CONFIG_DIR / f"{name}.yaml"
                    info = TunnelInfo(
                        name=name,
                        tunnel_id=t["id"],
                        hostname=local.get("hostname") or self._get_hostname_from_config(config_path),
                        local_service=local.get("local_service") or self._get_service_from_config(config_path),
                        zone_id=local.get("zone_id"),
                        autostart=local.get("autostart", False),
                        is_running=is_running,
                        pid=pid,
                        config_path=config_path if config_path.exists() else None,
                    )
                    tunnels.append(info)
                    local_configs.pop(name, None)
        except Exception as e:
            # Fallback: nur lokale Configs
            pass

        # 2. Nur lokal bekannte Tunnels (noch nicht auf CF oder API nicht erreichbar)
        for name, local in local_configs.items():
            is_running, pid = self._is_tunnel_running(name)
            config_path = TUNNEL_CONFIG_DIR / f"{name}.yaml"
            tunnels.append(TunnelInfo(
                name=name,
                tunnel_id=local.get("tunnel_id"),
                hostname=local.get("hostname"),
                local_service=local.get("local_service"),
                zone_id=local.get("zone_id"),
                autostart=local.get("autostart", False),
                is_running=is_running,
                pid=pid,
                config_path=config_path if config_path.exists() else None,
            ))

        return tunnels

    def _get_hostname_from_config(self, config_path: Path) -> Optional[str]:
        if not config_path.exists():
            return None
        try:
            with open(config_path) as f:
                cfg = yaml.safe_load(f)
            ingress = cfg.get("ingress", [])
            for rule in ingress:
                if rule.get("hostname"):
                    return rule["hostname"]
        except Exception:
            pass
        return None

    def _get_service_from_config(self, config_path: Path) -> Optional[str]:
        if not config_path.exists():
            return None
        try:
            with open(config_path) as f:
                cfg = yaml.safe_load(f)
            ingress = cfg.get("ingress", [])
            for rule in ingress:
                if rule.get("hostname") and rule.get("service"):
                    return rule["service"]
        except Exception:
            pass
        return None

    # ──────────────── Create Tunnel ────────────────

    def create_tunnel(self, data: dict) -> Tuple[bool, str]:
        """Erstellt einen neuen Tunnel komplett: CF API + Config + DNS + Autostart."""
        name = data["name"]
        hostname = data["hostname"]
        local_service = data["local_service"]
        zone_id = data["zone_id"]
        autostart = data.get("autostart", False)

        # 1. Tunnel via cloudflared erstellen
        creds_path = TUNNEL_CONFIG_DIR / f"{name}.json"
        try:
            result = subprocess.run(
                [
                    CLOUDFLARED_BIN, "tunnel",
                    "--origincert", str(Path.home() / ".cloudflared" / "cert.pem"),
                    "create", name,
                    "--output", "json",
                    "--credentials-file", str(creds_path),
                ],
                capture_output=True, text=True, timeout=30
            )
        except FileNotFoundError:
            return False, (
                "cloudflared nicht gefunden! Bitte installieren:\n"
                "curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 "
                "-o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared"
            )
        except subprocess.TimeoutExpired:
            return False, "Timeout beim Erstellen des Tunnels."

        tunnel_id = None

        # Tunnel-ID aus JSON-Output oder Credentials-File
        if result.returncode == 0:
            try:
                out = json.loads(result.stdout)
                tunnel_id = out.get("id") or out.get("TunnelID")
            except Exception:
                pass

        if not tunnel_id and creds_path.exists():
            try:
                with open(creds_path) as f:
                    creds = json.load(f)
                tunnel_id = creds.get("TunnelID") or creds.get("tunnel_id")
            except Exception:
                pass

        # Fallback: über API nachfragen
        if not tunnel_id:
            try:
                resp = self._api_get(f"/accounts/{self.config.account_id}/cfd_tunnel")
                if resp.get("success"):
                    for t in resp.get("result", []):
                        if t["name"] == name and not t.get("deleted_at"):
                            tunnel_id = t["id"]
                            break
            except Exception:
                pass

        if not tunnel_id and result.returncode != 0:
            err = result.stderr or result.stdout
            return False, f"Fehler beim Erstellen: {err[:300]}"

        # 2. Config-File schreiben
        config_path = TUNNEL_CONFIG_DIR / f"{name}.yaml"
        tunnel_config = {
            "tunnel": tunnel_id or name,
            "credentials-file": str(creds_path),
            "ingress": [
                {"hostname": hostname, "service": local_service},
                {"service": "http_status:404"},
            ],
        }
        with open(config_path, "w") as f:
            yaml.dump(tunnel_config, f, default_flow_style=False)

        # 3. DNS Route erstellen
        dns_ok = self._create_dns_route(name, hostname, zone_id)

        # 4. Lokale Config speichern
        self.config.save_tunnel_config({
            "name": name,
            "tunnel_id": tunnel_id,
            "hostname": hostname,
            "local_service": local_service,
            "zone_id": zone_id,
            "autostart": autostart,
            "config_path": str(config_path),
        })

        # 5. Autostart via systemd (wenn gewünscht)
        if autostart:
            self._create_systemd_service(name, config_path)

        msg_parts = [f"Tunnel '{name}' erfolgreich erstellt!"]
        if tunnel_id:
            msg_parts.append(f"ID: {tunnel_id[:12]}...")
        msg_parts.append(f"DNS {'verknüpft ✅' if dns_ok else 'muss manuell gesetzt werden ⚠️'}")
        if autostart:
            msg_parts.append("Autostart aktiviert ✅")

        return True, "\n".join(msg_parts)

    def _create_dns_route(self, tunnel_name: str, hostname: str, zone_id: str) -> bool:
        """Erstellt DNS-CNAME für den Tunnel."""
        try:
            result = subprocess.run(
                [
                    CLOUDFLARED_BIN, "tunnel",
                    "route", "dns",
                    tunnel_name, hostname,
                ],
                capture_output=True, text=True, timeout=30
            )
            return result.returncode == 0
        except Exception:
            # Fallback: CF API direkt
            try:
                # Tunnel-ID holen
                resp = self._api_get(f"/accounts/{self.config.account_id}/cfd_tunnel")
                tunnel_id = None
                if resp.get("success"):
                    for t in resp.get("result", []):
                        if t["name"] == tunnel_name:
                            tunnel_id = t["id"]
                            break

                if tunnel_id:
                    # CNAME DNS Record erstellen
                    name_part = hostname.split(".")[0]
                    self._api_post(
                        f"/zones/{zone_id}/dns_records",
                        {
                            "type": "CNAME",
                            "name": name_part,
                            "content": f"{tunnel_id}.cfargotunnel.com",
                            "proxied": True,
                        }
                    )
                    return True
            except Exception:
                pass
        return False

    def _create_systemd_service(self, tunnel_name: str, config_path: Path) -> bool:
        """Erstellt einen systemd User-Service für Autostart."""
        service_dir = Path.home() / ".config" / "systemd" / "user"
        service_dir.mkdir(parents=True, exist_ok=True)

        service_content = f"""[Unit]
Description=Cloudflare Tunnel: {tunnel_name}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart={CLOUDFLARED_BIN} tunnel --config {config_path} run
Restart=on-failure
RestartSec=5s
Environment=HOME={Path.home()}

[Install]
WantedBy=default.target
"""
        service_file = service_dir / f"cf-tunnel-{tunnel_name}.service"
        service_file.write_text(service_content)

        try:
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, capture_output=True)
            subprocess.run(
                ["systemctl", "--user", "enable", f"cf-tunnel-{tunnel_name}.service"],
                check=True, capture_output=True
            )
            return True
        except Exception:
            return False

    # ──────────────── Start / Stop ────────────────

    def start_tunnel(self, tunnel: TunnelInfo) -> Tuple[bool, str]:
        """Startet einen Tunnel als Hintergrundprozess."""
        is_running, _ = self._is_tunnel_running(tunnel.name)
        if is_running:
            return False, f"Tunnel '{tunnel.name}' läuft bereits!"

        config_path = tunnel.config_path or (TUNNEL_CONFIG_DIR / f"{tunnel.name}.yaml")
        if not config_path.exists():
            return False, f"Keine Config für '{tunnel.name}' gefunden!"

        try:
            log_file = open(TUNNEL_CONFIG_DIR / f"{tunnel.name}.log", "a")
            proc = subprocess.Popen(
                [CLOUDFLARED_BIN, "tunnel", "--config", str(config_path), "run"],
                stdout=log_file,
                stderr=log_file,
                start_new_session=True,
            )
            # PID speichern
            self._get_pid_file(tunnel.name).write_text(str(proc.pid))
            time.sleep(1.5)

            # Prüfen ob noch läuft
            if proc.poll() is None:
                return True, f"Tunnel '{tunnel.name}' gestartet! PID: {proc.pid}"
            else:
                return False, f"Tunnel '{tunnel.name}' direkt nach Start abgestürzt. Log prüfen."
        except Exception as e:
            return False, f"Fehler beim Starten: {e}"

    def stop_tunnel(self, tunnel: TunnelInfo) -> Tuple[bool, str]:
        """Stoppt einen laufenden Tunnel."""
        is_running, pid = self._is_tunnel_running(tunnel.name)
        if not is_running:
            return False, f"Tunnel '{tunnel.name}' läuft nicht."

        try:
            import signal
            os.kill(pid, signal.SIGTERM)
            time.sleep(1)

            # Force kill falls nötig
            try:
                os.kill(pid, 0)
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass  # Schon tot, alles gut

            self._get_pid_file(tunnel.name).unlink(missing_ok=True)
            return True, f"Tunnel '{tunnel.name}' gestoppt!"
        except Exception as e:
            return False, f"Fehler beim Stoppen: {e}"

    # ──────────────── Autostart ────────────────

    def set_autostart(self, tunnel: TunnelInfo, enabled: bool) -> Tuple[bool, str]:
        """Aktiviert oder deaktiviert Autostart via systemd."""
        service_name = f"cf-tunnel-{tunnel.name}.service"
        action = "enable" if enabled else "disable"
        state_text = "aktiviert" if enabled else "deaktiviert"

        config_path = tunnel.config_path or (TUNNEL_CONFIG_DIR / f"{tunnel.name}.yaml")

        if enabled and not config_path.exists():
            return False, f"Keine Config für '{tunnel.name}' gefunden!"

        if enabled:
            self._create_systemd_service(tunnel.name, config_path)

        try:
            result = subprocess.run(
                ["systemctl", "--user", action, service_name],
                capture_output=True, text=True
            )
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)

            # Config speichern
            self.config.update_tunnel_autostart(tunnel.name, enabled)

            if result.returncode == 0:
                return True, f"Autostart für '{tunnel.name}' {state_text}!"
            else:
                # Auch ohne systemd Config aktualisieren
                self.config.update_tunnel_autostart(tunnel.name, enabled)
                return True, f"Autostart für '{tunnel.name}' {state_text} (Config gespeichert)."
        except Exception as e:
            self.config.update_tunnel_autostart(tunnel.name, enabled)
            return True, f"Autostart-Config gespeichert (systemd: {e})"
