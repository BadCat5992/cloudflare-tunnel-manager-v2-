#!/bin/bash
# ─────────────────────────────────────────────────────────────────
# CF Tunnel Manager – Setup Script
# Für Debian/Ubuntu mit conda-Umgebung
# ─────────────────────────────────────────────────────────────────

set -e

CONDA_ENV="cf-tunnel-manager"
INSTALL_DIR="$HOME/.cf_tunnel_manager"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo ""
echo "☁️  CF Tunnel Manager – Setup"
echo "══════════════════════════════════════"

# 1. Prüfe conda
if ! command -v conda &>/dev/null; then
    echo "❌ conda nicht gefunden! Bitte Miniconda/Anaconda installieren."
    exit 1
fi
echo "✅ conda gefunden"

# 2. Conda-Env erstellen (falls noch nicht vorhanden)
if conda env list | grep -q "^$CONDA_ENV "; then
    echo "✅ Conda-Env '$CONDA_ENV' existiert bereits"
else
    echo "📦 Erstelle Conda-Env '$CONDA_ENV' (Python 3.11)..."
    conda create -y -n "$CONDA_ENV" python=3.11
    echo "✅ Conda-Env erstellt"
fi

# 3. Dependencies installieren
echo "📥 Installiere Python-Dependencies..."
conda run -n "$CONDA_ENV" pip install -r "$SCRIPT_DIR/requirements.txt" -q
echo "✅ Dependencies installiert"

# 4. cloudflared prüfen / installieren
if command -v cloudflared &>/dev/null; then
    echo "✅ cloudflared $(cloudflared --version 2>&1 | head -1) gefunden"
else
    echo "📥 Installiere cloudflared..."
    ARCH=$(uname -m)
    if [ "$ARCH" = "x86_64" ]; then
        CF_ARCH="amd64"
    elif [ "$ARCH" = "aarch64" ]; then
        CF_ARCH="arm64"
    else
        CF_ARCH="amd64"
    fi
    curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$CF_ARCH" \
        -o /tmp/cloudflared
    sudo mv /tmp/cloudflared /usr/local/bin/cloudflared
    sudo chmod +x /usr/local/bin/cloudflared
    echo "✅ cloudflared installiert: $(cloudflared --version 2>&1 | head -1)"
fi

# 5. Config-Verzeichnis anlegen
mkdir -p "$INSTALL_DIR/tunnels"
echo "✅ Config-Verzeichnis: $INSTALL_DIR"

# 6. Launcher-Script erstellen
LAUNCHER="$HOME/.local/bin/cf-tunnels"
mkdir -p "$HOME/.local/bin"
cat > "$LAUNCHER" <<EOF
#!/bin/bash
conda run -n $CONDA_ENV python "$SCRIPT_DIR/cf_tunnel_manager.py" "\$@"
EOF
chmod +x "$LAUNCHER"
echo "✅ Launcher: $LAUNCHER"

# PATH-Hinweis
if ! echo "$PATH" | grep -q "$HOME/.local/bin"; then
    echo ""
    echo "⚠️  Füge das zu deiner ~/.bashrc hinzu:"
    echo "   export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

echo ""
echo "══════════════════════════════════════"
echo "🎉 Setup abgeschlossen!"
echo ""
echo "Starten mit:"
echo "  cf-tunnels"
echo "oder direkt:"
echo "  conda run -n $CONDA_ENV python $SCRIPT_DIR/cf_tunnel_manager.py"
echo ""
echo "⚡ Tipp: Vorher cloudflared einloggen:"
echo "  cloudflared tunnel login"
echo ""
