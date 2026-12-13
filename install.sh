#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod +x "${ROOT}/chumpy" "${ROOT}/chumpyctl"

mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/applications"
ln -sf "${ROOT}/chumpy" "${HOME}/.local/bin/chumpy"
ln -sf "${ROOT}/chumpyctl" "${HOME}/.local/bin/chumpyctl"

sed "s|__CHUMPY_DIR__|${ROOT}|g" "${ROOT}/integrations/dev.chumpy.Client.desktop" \
    > "${HOME}/.local/share/applications/dev.chumpy.Client.desktop"

if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default dev.chumpy.Client.desktop x-scheme-handler/chumpy || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" || true
fi

echo "Installed chumpy & chumpyctl to ~/.local/bin and desktop entry + chumpy:// handler."
echo ""
echo "Optional: To run TUN/Mixed mode without Polkit password prompts on every connect,"
echo "install the systemd daemon (requires sudo):"
echo "  sed -e 's|__CHUMPY_DIR__|${ROOT}|g' -e 's|__CHUMPY_UID__|$(id -u)|g' '${ROOT}/integrations/chumpyd.service' | sudo tee /etc/systemd/system/chumpyd.service >/dev/null"
echo "  sudo systemctl daemon-reload && sudo systemctl enable --now chumpyd"
