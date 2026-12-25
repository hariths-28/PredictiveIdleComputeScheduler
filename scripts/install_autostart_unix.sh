#!/bin/bash
# ========================================================
# Start IdleGrid at login (macOS / Linux). Run with the project's virtual environment activated.
#   install_autostart_unix.sh            only log usage, no jobs
#   install_autostart_unix.sh run        share this laptop (after: idlegrid-agent connect)
# Rows go to ~/.idlegrid/usage/YYYY-MM-DD.csv
# ========================================================
set -e

MODE="${1:-log-only}"
if [ "$MODE" != "log-only" ] && [ "$MODE" != "run" ]; then
    echo "[ERROR] Use log-only or run, not $MODE"
    exit 1
fi

# Full path of the active Python, because the login session does not activate the venv.
PYTHON="$(python3 -c 'import sys; print(sys.executable)')"
if ! (cd / && "$PYTHON" -c 'import psutil, idlegrid.agent'); then
    echo "[ERROR] $PYTHON cannot import idlegrid. Activate the venv and run: pip install -e . --no-deps"
    exit 1
fi

case "$(uname -s)" in
Darwin)
    PLIST_PATH="$HOME/Library/LaunchAgents/in.idlegrid.logger.plist"
    echo "Configuring macOS LaunchAgent in $PLIST_PATH..."
    mkdir -p "$HOME/Library/LaunchAgents"
    cat <<EOF > "$PLIST_PATH"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>in.idlegrid.logger</string>
    <key>ProgramArguments</key>
    <array>
        <string>$PYTHON</string>
        <string>-m</string>
        <string>idlegrid.agent</string>
        <string>$MODE</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
</dict>
</plist>
EOF
    launchctl unload "$PLIST_PATH" 2>/dev/null || true
    launchctl load "$PLIST_PATH"
    echo "[SUCCESS] macOS LaunchAgent installed and started."
    ;;
Linux)
    DESKTOP_FILE="$HOME/.config/autostart/idlegrid_logger.desktop"
    mkdir -p "$(dirname "$DESKTOP_FILE")"
    cat <<EOF > "$DESKTOP_FILE"
[Desktop Entry]
Type=Application
Exec="$PYTHON" -m idlegrid.agent $MODE
Hidden=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
Name=IdleGrid
Comment=IdleGrid agent ($MODE)
EOF
    echo "[SUCCESS] Autostart entry created at $DESKTOP_FILE. It starts at your next login."
    ;;
*)
    echo "[ERROR] Unsupported OS. On Windows use install_autostart_windows.bat"
    exit 1
    ;;
esac
