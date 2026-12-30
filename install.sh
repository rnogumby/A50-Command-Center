#!/usr/bin/env bash
set -euo pipefail
APP_DIR="${HOME}/.local/share/a50-command-center"
BIN_DIR="${HOME}/.local/bin"
DESKTOP_DIR="${HOME}/.local/share/applications"
mkdir -p "$APP_DIR" "$BIN_DIR" "$DESKTOP_DIR"
cp -r a50cc assets main.py "$APP_DIR/"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install PyQt6 pyusb eh-fifty
cat > "$BIN_DIR/a50-command-center" <<EOF
#!/usr/bin/env bash
cd "$APP_DIR"
exec "$APP_DIR/.venv/bin/python" "$APP_DIR/main.py" "\$@"
EOF
chmod +x "$BIN_DIR/a50-command-center"
cat > "$DESKTOP_DIR/a50-command-center.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Logitech + ASTRO Device Center
Comment=Logitech peripherals and ASTRO A50 control center
Exec=$BIN_DIR/a50-command-center
Icon=$APP_DIR/assets/a50-command-center.svg
Terminal=false
Categories=AudioVideo;Audio;
StartupNotify=true
EOF
chmod +x "$DESKTOP_DIR/a50-command-center.desktop"
echo
echo "Installed. Launch from the KDE application menu or run:"
echo "  $BIN_DIR/a50-command-center"
echo
echo "No system-wide driver or udev rule was changed."
if ! command -v ratbagctl >/dev/null 2>&1; then
  echo "For Logitech mouse DPI/buttons on Nobara or Fedora, install: sudo dnf install libratbag-ratbagd"
fi
