#!/usr/bin/env python3
"""
Cloudflare Tunnel Manager - TUI App
Verwalte deine Cloudflare Tunnels wie ein Pro!
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import yaml
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Log,
    Select,
    Static,
    Switch,
    TabbedContent,
    TabPane,
)
from textual.reactive import reactive
from textual import on, work
from rich.text import Text

from config import ConfigManager
from tunnel_manager import TunnelManager, TunnelInfo

CONFIG_PATH = Path.home() / ".cf_tunnel_manager" / "config.yaml"


# ─────────────────────────── MODAL SCREENS ───────────────────────────

class MessageModal(ModalScreen):
    """Generic message / error modal."""

    DEFAULT_CSS = """
    MessageModal {
        align: center middle;
    }
    MessageModal > Container {
        background: $surface;
        border: thick $primary;
        padding: 2 4;
        width: 60;
        height: auto;
    }
    MessageModal Label {
        width: 100%;
        text-align: center;
        margin-bottom: 1;
    }
    MessageModal Button {
        width: 100%;
    }
    """

    def __init__(self, title: str, message: str, variant: str = "primary"):
        super().__init__()
        self._title = title
        self._message = message
        self._variant = variant

    def compose(self) -> ComposeResult:
        with Container():
            yield Label(f"[bold]{self._title}[/bold]")
            yield Static(self._message)
            yield Button("OK", variant=self._variant, id="ok_btn")

    @on(Button.Pressed, "#ok_btn")
    def close_modal(self):
        self.dismiss()


class CreateTunnelModal(ModalScreen):
    """Modal für neue Tunnel-Erstellung mit DNS-Setup."""

    DEFAULT_CSS = """
    CreateTunnelModal {
        align: center middle;
    }
    CreateTunnelModal > Container {
        background: $surface;
        border: thick $accent;
        padding: 2 4;
        width: 70;
        height: auto;
    }
    CreateTunnelModal Label {
        margin-top: 1;
        color: $text-muted;
    }
    CreateTunnelModal Input {
        margin-bottom: 1;
    }
    CreateTunnelModal .row {
        layout: horizontal;
        height: auto;
        margin-top: 1;
    }
    CreateTunnelModal Button {
        width: 1fr;
        margin: 0 1;
    }
    CreateTunnelModal .section-title {
        color: $accent;
        text-style: bold;
        margin-top: 1;
        margin-bottom: 0;
    }
    CreateTunnelModal .hint {
        color: $text-muted;
        text-style: italic;
        margin-bottom: 1;
    }
    """

    def compose(self) -> ComposeResult:
        with Container():
            yield Label("[bold cyan]🚇 Neuen Tunnel erstellen[/bold cyan]")
            yield Static("", classes="hint")

            yield Label("Tunnel Name *")
            yield Input(placeholder="z.B. my-app-tunnel", id="tunnel_name")

            yield Label("[bold]── DNS & Hostname Setup ──[/bold]", classes="section-title")
            yield Label("Hostname (öffentlich erreichbar) *")
            yield Input(placeholder="z.B. app.meinedomain.com", id="hostname")

            yield Label("Lokaler Service (wohin der Tunnel zeigt) *")
            yield Input(placeholder="z.B. http://localhost:3000", id="local_service")

            yield Label("Zone ID (Cloudflare) *")
            yield Input(placeholder="32-stellige Zone ID aus CF Dashboard", id="zone_id")

            yield Label("[bold]── Optionen ──[/bold]", classes="section-title")
            yield Label("Autostart beim Systemstart?")
            with Horizontal(classes="row"):
                yield Switch(value=False, id="autostart_switch")
                yield Static("  Autostart aktivieren", id="autostart_label")

            yield Static("", classes="hint")
            with Horizontal(classes="row"):
                yield Button("Abbrechen", variant="error", id="cancel_btn")
                yield Button("🚀 Tunnel erstellen!", variant="success", id="create_btn")

    @on(Button.Pressed, "#cancel_btn")
    def cancel(self):
        self.dismiss(None)

    @on(Button.Pressed, "#create_btn")
    def create(self):
        name = self.query_one("#tunnel_name", Input).value.strip()
        hostname = self.query_one("#hostname", Input).value.strip()
        local_service = self.query_one("#local_service", Input).value.strip()
        zone_id = self.query_one("#zone_id", Input).value.strip()
        autostart = self.query_one("#autostart_switch", Switch).value

        if not all([name, hostname, local_service, zone_id]):
            self.app.push_screen(MessageModal(
                "Fehler", "Bitte alle Pflichtfelder (*) ausfüllen!", "error"
            ))
            return

        self.dismiss({
            "name": name,
            "hostname": hostname,
            "local_service": local_service,
            "zone_id": zone_id,
            "autostart": autostart,
        })


class SetupModal(ModalScreen):
    """Erstes Setup: Cloudflare API Token eingeben."""

    DEFAULT_CSS = """
    SetupModal {
        align: center middle;
    }
    SetupModal > Container {
        background: $surface;
        border: thick $warning;
        padding: 2 4;
        width: 70;
        height: auto;
    }
    SetupModal Label {
        margin-top: 1;
        color: $text-muted;
    }
    SetupModal Input {
        margin-bottom: 1;
    }
    SetupModal .info {
        color: $warning;
        text-style: bold;
    }
    SetupModal Button {
        width: 100%;
        margin-top: 1;
    }
    """

    def compose(self) -> ComposeResult:
        with Container():
            yield Label("[bold yellow]⚙️  Erstes Setup – Cloudflare Credentials[/bold yellow]")
            yield Static(
                "\nDu brauchst:\n"
                "  • Cloudflare API Token (mit Tunnel + DNS Rechten)\n"
                "  • Cloudflare Account ID\n\n"
                "[dim]Alles wird lokal in ~/.cf_tunnel_manager/config.yaml gespeichert.[/dim]",
                classes="info"
            )

            yield Label("Cloudflare API Token *")
            yield Input(placeholder="dein API Token", id="api_token", password=True)

            yield Label("Account ID *")
            yield Input(placeholder="32-stellige Account ID", id="account_id")

            yield Button("💾 Speichern & starten!", variant="success", id="save_btn")

    @on(Button.Pressed, "#save_btn")
    def save(self):
        token = self.query_one("#api_token", Input).value.strip()
        account_id = self.query_one("#account_id", Input).value.strip()

        if not token or not account_id:
            self.app.push_screen(MessageModal(
                "Fehler", "Beide Felder sind Pflicht!", "error"
            ))
            return

        self.dismiss({"api_token": token, "account_id": account_id})


class TunnelDetailModal(ModalScreen):
    """Zeigt Details eines Tunnels."""

    DEFAULT_CSS = """
    TunnelDetailModal {
        align: center middle;
    }
    TunnelDetailModal > Container {
        background: $surface;
        border: thick $primary;
        padding: 2 4;
        width: 70;
        height: auto;
    }
    TunnelDetailModal .detail-row {
        layout: horizontal;
        height: auto;
        margin-bottom: 0;
    }
    TunnelDetailModal .label-col {
        width: 20;
        color: $text-muted;
    }
    TunnelDetailModal Button {
        width: 100%;
        margin-top: 1;
    }
    """

    def __init__(self, tunnel: TunnelInfo):
        super().__init__()
        self._tunnel = tunnel

    def compose(self) -> ComposeResult:
        t = self._tunnel
        with Container():
            yield Label(f"[bold]📋 Tunnel Details: {t.name}[/bold]")
            yield Static("─" * 50)

            with Horizontal(classes="detail-row"):
                yield Static("ID:", classes="label-col")
                yield Static(t.tunnel_id or "–")
            with Horizontal(classes="detail-row"):
                yield Static("Status:", classes="label-col")
                status_text = "[green]● Aktiv[/green]" if t.is_running else "[red]● Gestoppt[/red]"
                yield Static(status_text)
            with Horizontal(classes="detail-row"):
                yield Static("Hostname:", classes="label-col")
                yield Static(t.hostname or "–")
            with Horizontal(classes="detail-row"):
                yield Static("Lokaler Service:", classes="label-col")
                yield Static(t.local_service or "–")
            with Horizontal(classes="detail-row"):
                yield Static("Autostart:", classes="label-col")
                yield Static("✅ Ja" if t.autostart else "❌ Nein")
            with Horizontal(classes="detail-row"):
                yield Static("Config:", classes="label-col")
                yield Static(str(t.config_path or "–"))

            yield Static("")
            yield Button("Schließen", variant="primary", id="close_btn")

    @on(Button.Pressed, "#close_btn")
    def close_modal(self):
        self.dismiss()


# ─────────────────────────── MAIN SCREEN ─────────────────────────────

class MainScreen(Screen):
    """Hauptscreen mit Tunnel-Übersicht und Aktionen."""

    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("n", "new_tunnel", "Neuer Tunnel"),
        Binding("s", "toggle_selected", "Start/Stop"),
        Binding("d", "detail_selected", "Details"),
        Binding("q", "quit", "Beenden"),
    ]

    DEFAULT_CSS = """
    MainScreen {
        background: $background;
    }
    .toolbar {
        height: 3;
        background: $surface;
        layout: horizontal;
        padding: 0 2;
        border-bottom: solid $primary;
    }
    .toolbar Button {
        margin: 0 1;
        min-width: 18;
    }
    .status-bar {
        height: 1;
        background: $surface-darken-1;
        padding: 0 2;
        color: $text-muted;
    }
    DataTable {
        height: 1fr;
    }
    #log_pane {
        height: 10;
        border-top: solid $primary;
        background: $surface-darken-2;
    }
    #log_widget {
        height: 100%;
        padding: 0 1;
    }
    .active-row {
        color: $success;
    }
    """

    def __init__(self, tunnel_manager: TunnelManager, config: ConfigManager):
        super().__init__()
        self.tunnel_manager = tunnel_manager
        self.config = config
        self._tunnels: list[TunnelInfo] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(classes="toolbar"):
            yield Button("🔄 Refresh [R]", id="btn_refresh", variant="default")
            yield Button("➕ Neuer Tunnel [N]", id="btn_new", variant="success")
            yield Button("▶/■ Start/Stop [S]", id="btn_toggle", variant="warning")
            yield Button("📋 Details [D]", id="btn_detail", variant="primary")
            yield Button("🔁 Autostart", id="btn_autostart", variant="default")
        yield Static("Lade Tunnels...", id="status_bar", classes="status-bar")

        with TabbedContent():
            with TabPane("🌐 Alle Tunnel", id="tab_all"):
                yield DataTable(id="table_all", cursor_type="row")
            with TabPane("✅ Aktive Tunnel", id="tab_active"):
                yield DataTable(id="table_active", cursor_type="row")
            with TabPane("⛔ Inaktive Tunnel", id="tab_inactive"):
                yield DataTable(id="table_inactive", cursor_type="row")

        with Container(id="log_pane"):
            yield Log(id="log_widget", highlight=True, markup=True)

        yield Footer()

    def on_mount(self):
        self._setup_tables()
        self.log_msg("🚀 CF Tunnel Manager gestartet! Lade Tunnels...")
        self.action_refresh()

    def _setup_tables(self):
        for table_id in ["table_all", "table_active", "table_inactive"]:
            table = self.query_one(f"#{table_id}", DataTable)
            table.add_columns("Status", "Name", "Hostname", "Lokaler Service", "Autostart", "ID")

    def _fill_tables(self, tunnels: list[TunnelInfo]):
        for table_id in ["table_all", "table_active", "table_inactive"]:
            table = self.query_one(f"#{table_id}", DataTable)
            table.clear()

        for t in tunnels:
            status = Text("● Aktiv", style="green bold") if t.is_running else Text("● Gestoppt", style="red")
            autostart_txt = Text("✅", style="green") if t.autostart else Text("❌", style="dim")
            row = (
                status,
                t.name,
                t.hostname or "–",
                t.local_service or "–",
                autostart_txt,
                (t.tunnel_id or "–")[:12] + "...",
            )

            self.query_one("#table_all", DataTable).add_row(*row, key=t.tunnel_id or t.name)
            if t.is_running:
                self.query_one("#table_active", DataTable).add_row(*row, key=t.tunnel_id or t.name)
            else:
                self.query_one("#table_inactive", DataTable).add_row(*row, key=t.tunnel_id or t.name)

    def _update_status(self):
        active = sum(1 for t in self._tunnels if t.is_running)
        total = len(self._tunnels)
        self.query_one("#status_bar", Static).update(
            f"  📊 {total} Tunnels gesamt | {active} aktiv | {total - active} inaktiv  "
            f"| Account: {self.config.account_id[:8]}..."
        )

    def log_msg(self, msg: str):
        log = self.query_one("#log_widget", Log)
        ts = time.strftime("%H:%M:%S")
        log.write_line(f"[dim]{ts}[/dim] {msg}")

    def _get_selected_tunnel(self) -> Optional[TunnelInfo]:
        """Gibt den aktuell ausgewählten Tunnel zurück."""
        try:
            tab_map = {
                "tab_all": "#table_all",
                "tab_active": "#table_active",
                "tab_inactive": "#table_inactive",
            }
            tabbed = self.query_one(TabbedContent)
            active_tab = tabbed.active
            table_id = tab_map.get(active_tab, "#table_all")
            table = self.query_one(table_id, DataTable)
            row_key = table.get_row_at(table.cursor_row)
            # Match by name or ID
            cursor_row = table.cursor_row
            row_data = table.get_row_at(cursor_row)
            name = str(row_data[1])
            for t in self._tunnels:
                if t.name == name:
                    return t
        except Exception:
            pass
        return None

    # ── Actions ──

    @work(thread=True)
    def action_refresh(self):
        self.app.call_from_thread(self.log_msg, "🔄 Lade Tunnels von Cloudflare...")
        tunnels = self.tunnel_manager.list_tunnels()
        self._tunnels = tunnels
        self.app.call_from_thread(self._fill_tables, tunnels)
        self.app.call_from_thread(self._update_status)
        self.app.call_from_thread(self.log_msg, f"✅ {len(tunnels)} Tunnels geladen!")

    def action_new_tunnel(self):
        def handle_result(result):
            if result:
                self._do_create_tunnel(result)
        self.app.push_screen(CreateTunnelModal(), handle_result)

    @work(thread=True)
    def _do_create_tunnel(self, data: dict):
        self.app.call_from_thread(
            self.log_msg, f"🚇 Erstelle Tunnel '{data['name']}'..."
        )
        ok, msg = self.tunnel_manager.create_tunnel(data)
        if ok:
            self.app.call_from_thread(self.log_msg, f"✅ {msg}")
            self.app.call_from_thread(
                self.app.push_screen,
                MessageModal("Erfolg! 🎉", msg, "success")
            )
            self.action_refresh()
        else:
            self.app.call_from_thread(self.log_msg, f"❌ Fehler: {msg}")
            self.app.call_from_thread(
                self.app.push_screen,
                MessageModal("Fehler", msg, "error")
            )

    def action_toggle_selected(self):
        t = self._get_selected_tunnel()
        if not t:
            self.push_screen(MessageModal("Info", "Kein Tunnel ausgewählt!", "warning"))
            return
        self._do_toggle_tunnel(t)

    @work(thread=True)
    def _do_toggle_tunnel(self, t: TunnelInfo):
        if t.is_running:
            self.app.call_from_thread(self.log_msg, f"⏹️  Stoppe Tunnel '{t.name}'...")
            ok, msg = self.tunnel_manager.stop_tunnel(t)
        else:
            self.app.call_from_thread(self.log_msg, f"▶️  Starte Tunnel '{t.name}'...")
            ok, msg = self.tunnel_manager.start_tunnel(t)

        self.app.call_from_thread(self.log_msg, f"{'✅' if ok else '❌'} {msg}")
        self.action_refresh()

    def action_detail_selected(self):
        t = self._get_selected_tunnel()
        if not t:
            self.push_screen(MessageModal("Info", "Kein Tunnel ausgewählt!", "warning"))
            return
        self.push_screen(TunnelDetailModal(t))

    def action_toggle_autostart(self):
        t = self._get_selected_tunnel()
        if not t:
            self.push_screen(MessageModal("Info", "Kein Tunnel ausgewählt!", "warning"))
            return
        self._do_toggle_autostart(t)

    @work(thread=True)
    def _do_toggle_autostart(self, t: TunnelInfo):
        new_state = not t.autostart
        ok, msg = self.tunnel_manager.set_autostart(t, new_state)
        self.app.call_from_thread(self.log_msg, f"{'✅' if ok else '❌'} {msg}")
        self.action_refresh()

    # ── Button Events ──

    @on(Button.Pressed, "#btn_refresh")
    def on_refresh(self): self.action_refresh()

    @on(Button.Pressed, "#btn_new")
    def on_new(self): self.action_new_tunnel()

    @on(Button.Pressed, "#btn_toggle")
    def on_toggle(self): self.action_toggle_selected()

    @on(Button.Pressed, "#btn_detail")
    def on_detail(self): self.action_detail_selected()

    @on(Button.Pressed, "#btn_autostart")
    def on_autostart(self): self.action_toggle_autostart()


# ─────────────────────────── APP ─────────────────────────────────────

class CFTunnelManagerApp(App):
    """Cloudflare Tunnel Manager TUI."""

    TITLE = "☁️  CF Tunnel Manager"
    SUB_TITLE = "by Julius | powered by cloudflared"

    CSS = """
    App {
        background: $background;
    }
    """

    BINDINGS = [
        Binding("ctrl+c", "quit", "Beenden", show=True),
    ]

    def on_mount(self):
        self.config = ConfigManager(CONFIG_PATH)

        if not self.config.is_configured():
            def handle_setup(result):
                if result:
                    self.config.save(result["api_token"], result["account_id"])
                    self._launch_main()
                else:
                    self.exit()
            self.push_screen(SetupModal(), handle_setup)
        else:
            self._launch_main()

    def _launch_main(self):
        manager = TunnelManager(self.config)
        self.push_screen(MainScreen(manager, self.config))


def main():
    app = CFTunnelManagerApp()
    app.run()


if __name__ == "__main__":
    main()
