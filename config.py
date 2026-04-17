"""
Config Manager – liest und schreibt die YAML-Config
"""

import os
from pathlib import Path
from typing import Optional

import yaml


class ConfigManager:
    """Verwaltet die App-Konfiguration in ~/.cf_tunnel_manager/config.yaml"""

    def __init__(self, config_path: Path):
        self.config_path = config_path
        self._data: dict = {}
        self._load()

    def _load(self):
        if self.config_path.exists():
            with open(self.config_path, "r") as f:
                self._data = yaml.safe_load(f) or {}

    def save(self, api_token: str, account_id: str):
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self._data["api_token"] = api_token
        self._data["account_id"] = account_id
        self._write()

    def _write(self):
        with open(self.config_path, "w") as f:
            yaml.dump(self._data, f, default_flow_style=False, allow_unicode=True)
        # Nur Owner darf lesen (Token-Sicherheit!)
        os.chmod(self.config_path, 0o600)

    def is_configured(self) -> bool:
        return bool(self._data.get("api_token") and self._data.get("account_id"))

    @property
    def api_token(self) -> str:
        return self._data.get("api_token", "")

    @property
    def account_id(self) -> str:
        return self._data.get("account_id", "")

    def get_tunnels_config(self) -> list[dict]:
        return self._data.get("tunnels", [])

    def save_tunnel_config(self, tunnel_data: dict):
        """Speichert einen Tunnel in der Config."""
        tunnels = self._data.get("tunnels", [])
        # Update wenn schon vorhanden
        existing = next((t for t in tunnels if t.get("name") == tunnel_data["name"]), None)
        if existing:
            existing.update(tunnel_data)
        else:
            tunnels.append(tunnel_data)
        self._data["tunnels"] = tunnels
        self._write()

    def update_tunnel_autostart(self, tunnel_name: str, autostart: bool):
        tunnels = self._data.get("tunnels", [])
        for t in tunnels:
            if t.get("name") == tunnel_name:
                t["autostart"] = autostart
                break
        self._data["tunnels"] = tunnels
        self._write()
