#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKIP_DEPS=0
if [ "${1:-}" = "--skip-deps" ]; then
    SKIP_DEPS=1
fi

active_python() {
    if [ -x "${ROOT}/.venv/bin/python3" ]; then
        printf '%s\n' "${ROOT}/.venv/bin/python3"
    else
        printf '%s\n' "python3"
    fi
}

run_as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    else
        sudo "$@"
    fi
}

detect_pkg_manager() {
    local os_id="" os_like=""
    if [ -r /etc/os-release ]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        os_id="${ID:-}"
        os_like="${ID_LIKE:-}"
    fi
    case " ${os_id} ${os_like} " in
        *" arch "*|*" cachyos "*|*" endeavouros "*|*" manjaro "*)
            command -v pacman >/dev/null 2>&1 && { echo "pacman"; return 0; }
            ;;
        *" debian "*|*" ubuntu "*|*" linuxmint "*|*" pop "*)
            command -v apt-get >/dev/null 2>&1 && { echo "apt"; return 0; }
            ;;
        *" fedora "*|*" rhel "*|*" centos "*|*" rocky "*|*" almalinux "*)
            command -v dnf >/dev/null 2>&1 && { echo "dnf"; return 0; }
            ;;
        *" suse "*|*" opensuse "*)
            command -v zypper >/dev/null 2>&1 && { echo "zypper"; return 0; }
            ;;
    esac
    for pm in pacman apt-get dnf zypper; do
        if command -v "${pm}" >/dev/null 2>&1; then
            echo "${pm/apt-get/apt}"
            return 0
        fi
    done
    echo "unknown"
}

has_qt_wayland_plugin() {
    local py="$1"
    "${py}" - << 'PY' >/dev/null 2>&1
import importlib.util
from pathlib import Path
import sys

for root in (
    Path("/usr/lib/qt6/plugins/platforms"),
    Path("/usr/lib64/qt6/plugins/platforms"),
    Path("/usr/lib/x86_64-linux-gnu/qt6/plugins/platforms"),
    Path("/usr/lib/aarch64-linux-gnu/qt6/plugins/platforms"),
):
    if root.is_dir() and any(root.glob("*wayland*")):
        sys.exit(0)

spec = importlib.util.find_spec("PySide6")
if spec and spec.origin:
    pdir = Path(spec.origin).resolve().parent
    if any(pdir.rglob("*qwayland*")):
        sys.exit(0)

sys.exit(1)
PY
}

# Print missing dependencies as "pip_spec:arch_pkg" lines (only those not currently importable).
missing_python_deps() {
    local py="$1"
    command -v "${py}" >/dev/null 2>&1 || return 0
    "${py}" - << 'PY'
import importlib.util

checks = [
    ("PySide6.QtWidgets", "PySide6>=6.8", "python-pyside6"),
    ("PySide6.QtQml", "PySide6>=6.8", "python-pyside6"),
    ("aiohttp", "aiohttp>=3.9", "python-aiohttp"),
    ("socks", "PySocks>=1.7", "python-pysocks"),
    ("PIL", "Pillow>=10.0", "python-pillow"),
    ("yaml", "PyYAML>=6.0", "python-yaml"),
    ("qrcode", "qrcode>=7.4", "python-qrcode"),
    ("requests", "requests>=2.31", "python-requests"),
]
seen = set()
for mod, pip_spec, arch_pkg in checks:
    try:
        found = importlib.util.find_spec(mod) is not None
    except ModuleNotFoundError:
        found = False
    if not found and pip_spec not in seen:
        seen.add(pip_spec)
        print(f"{pip_spec}|{arch_pkg}")
PY
}

install_pkg() {
    local pm="$1"
    shift
    [ "$#" -gt 0 ] || return 0
    case "${pm}" in
        pacman)
            run_as_root pacman -S --needed --noconfirm "$@"
            ;;
        apt)
            run_as_root apt-get update
            run_as_root apt-get install -y "$@"
            ;;
        dnf)
            run_as_root dnf install -y "$@"
            ;;
        zypper)
            run_as_root zypper --non-interactive install --no-recommends "$@"
            ;;
        *)
            return 1
            ;;
    esac
}

ensure_python_base() {
    local pm="$1"
    command -v python3 >/dev/null 2>&1 && return 0
    echo "[install] Installing python3..."
    case "${pm}" in
        pacman) install_pkg pacman python ;;
        apt|dnf|zypper) install_pkg "${pm}" python3 ;;
        *)
            echo "[install] Please install Python 3.11+ manually and re-run install.sh." >&2
            exit 1
            ;;
    esac
}

ensure_required_deps() {
    local pm="$1"
    ensure_python_base "${pm}"

    local py
    py="$(active_python)"

    # 1. Install only missing Python dependencies (native Arch packages first when available).
    local missing_raw=""
    missing_raw="$(missing_python_deps "${py}")"
    local missing_lines=()
    while IFS= read -r line; do
        [ -n "${line}" ] && missing_lines+=("${line}")
    done <<< "${missing_raw}"

    if [ "${#missing_lines[@]}" -gt 0 ] && [ "${pm}" = "pacman" ]; then
        local arch_pkgs=()
        for line in "${missing_lines[@]}"; do
            arch_pkgs+=("${line#*|}")
        done
        echo "[install] Installing missing Arch Python packages: ${arch_pkgs[*]}"
        install_pkg pacman "${arch_pkgs[@]}" || true
        missing_raw="$(missing_python_deps "${py}")"
        missing_lines=()
        while IFS= read -r line; do
            [ -n "${line}" ] && missing_lines+=("${line}")
        done <<< "${missing_raw}"
    fi

    # Fallback: install only remaining missing Python packages into a --system-site-packages venv
    # so existing system packages are inherited and never re-downloaded.
    if [ "${#missing_lines[@]}" -gt 0 ]; then
        if ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
            case "${pm}" in
                apt) install_pkg apt python3-venv python3-pip ;;
                dnf) install_pkg dnf python3-pip ;;
                zypper) install_pkg zypper python3-pip ;;
                pacman) install_pkg pacman python-pip ;;
            esac
        fi
        if [ ! -x "${ROOT}/.venv/bin/python3" ]; then
            python3 -m venv --system-site-packages "${ROOT}/.venv"
        elif ! "${ROOT}/.venv/bin/python3" -m pip --version >/dev/null 2>&1; then
            if ! "${ROOT}/.venv/bin/python3" -m ensurepip >/dev/null 2>&1; then
                python3 -m venv --clear --system-site-packages "${ROOT}/.venv"
            fi
        fi
        py="${ROOT}/.venv/bin/python3"
        local pip_specs=()
        for line in "${missing_lines[@]}"; do
            pip_specs+=("${line%%|*}")
        done
        echo "[install] Installing only missing Python packages into .venv: ${pip_specs[*]}"
        "${py}" -m pip install "${pip_specs[@]}"
    fi

    # 2. Ensure Qt Wayland platform plugin only when running under Wayland and plugin is absent.
    if [ -n "${WAYLAND_DISPLAY:-}" ] && ! has_qt_wayland_plugin "${py}"; then
        echo "[install] Installing Qt6 Wayland plugin..."
        case "${pm}" in
            pacman) install_pkg pacman qt6-wayland ;;
            apt) install_pkg apt qt6-wayland libegl1 libxkbcommon0 || true ;;
            dnf) install_pkg dnf qt6-qtwayland mesa-libEGL libxkbcommon || true ;;
            zypper) install_pkg zypper qt6-wayland || true ;;
        esac
    fi

    # 3. Ensure Xray-core only if neither bin/xray nor xray in PATH exists.
    if [ ! -x "${ROOT}/bin/xray" ] && ! command -v xray >/dev/null 2>&1; then
        if [ "${pm}" = "pacman" ] && pacman -Si xray >/dev/null 2>&1; then
            echo "[install] Installing xray via pacman..."
            install_pkg pacman xray
        fi
    fi

    if [ ! -x "${ROOT}/bin/xray" ] && ! command -v xray >/dev/null 2>&1; then
        local arch zip_name
        arch="$(uname -m)"
        case "${arch}" in
            x86_64|amd64) zip_name="Xray-linux-64.zip" ;;
            aarch64|arm64) zip_name="Xray-linux-arm64-v8a.zip" ;;
            *)
                echo "[install] Unsupported arch '${arch}'; place xray manually at ${ROOT}/bin/xray or in PATH."
                zip_name=""
                ;;
        esac
        if [ -n "${zip_name}" ]; then
            local fetch_pkgs=()
            command -v curl >/dev/null 2>&1 || fetch_pkgs+=(curl)
            command -v unzip >/dev/null 2>&1 || fetch_pkgs+=(unzip)
            if [ "${#fetch_pkgs[@]}" -gt 0 ]; then
                echo "[install] Installing tools needed to download Xray: ${fetch_pkgs[*]}"
                install_pkg "${pm}" "${fetch_pkgs[@]}" || true
            fi
            if command -v curl >/dev/null 2>&1 && command -v unzip >/dev/null 2>&1; then
                echo "[install] Downloading Xray-core (${zip_name}) into ${ROOT}/bin/xray..."
                local tmp_dir
                tmp_dir="$(mktemp -d)"
                if curl -fsSL "https://github.com/XTLS/Xray-core/releases/latest/download/${zip_name}" -o "${tmp_dir}/xray.zip"; then
                    mkdir -p "${ROOT}/bin"
                    unzip -oq "${tmp_dir}/xray.zip" xray -d "${ROOT}/bin"
                    chmod +x "${ROOT}/bin/xray"
                else
                    echo "[install] Failed to download Xray-core; place xray manually at ${ROOT}/bin/xray or in PATH."
                fi
                rm -rf "${tmp_dir}"
            fi
        fi
    fi

    # 4. Ensure bundled Zapret nfqws binary only if bin/nfqws is not present yet.
    if [ ! -x "${ROOT}/bin/nfqws" ]; then
        local z_plat=""
        case "$(uname -m)" in
            x86_64|amd64) z_plat="linux-x86_64" ;;
            i686|i386) z_plat="linux-x86" ;;
            aarch64|arm64) z_plat="linux-arm64" ;;
            armv7*|armv6*) z_plat="linux-arm" ;;
            *)
                echo "[install] Unsupported arch '$(uname -m)' for built-in nfqws; skipping."
                ;;
        esac
        if [ -n "${z_plat}" ]; then
            local z_pkgs=()
            command -v curl >/dev/null 2>&1 || z_pkgs+=(curl)
            command -v tar >/dev/null 2>&1 || z_pkgs+=(tar)
            if [ "${#z_pkgs[@]}" -gt 0 ]; then
                echo "[install] Installing tools needed to download nfqws: ${z_pkgs[*]}"
                install_pkg "${pm}" "${z_pkgs[@]}" || true
            fi
            if command -v curl >/dev/null 2>&1 && command -v tar >/dev/null 2>&1; then
                local z_tag=""
                z_tag="$(curl -fsSL "https://api.github.com/repos/bol-van/zapret/releases/latest" \
                    | "${py}" -c "import json,sys; print(json.load(sys.stdin).get('tag_name',''))" 2>/dev/null || true)"
                if [ -n "${z_tag}" ]; then
                    echo "[install] Downloading built-in Zapret nfqws (${z_tag}, ${z_plat}) into ${ROOT}/bin/nfqws..."
                    local z_tmp
                    z_tmp="$(mktemp -d)"
                    if curl -fsSL "https://github.com/bol-van/zapret/releases/download/${z_tag}/zapret-${z_tag}.tar.gz" -o "${z_tmp}/zapret.tar.gz"; then
                        if tar -xzf "${z_tmp}/zapret.tar.gz" -C "${z_tmp}"; then
                            local nfqws_found=""
                            nfqws_found="$(find "${z_tmp}" -type f -path "*/binaries/${z_plat}/nfqws" | head -n1 || true)"
                            if [ -n "${nfqws_found}" ]; then
                                mkdir -p "${ROOT}/bin"
                                cp "${nfqws_found}" "${ROOT}/bin/nfqws"
                                chmod +x "${ROOT}/bin/nfqws"
                            else
                                echo "[install] nfqws binary for ${z_plat} not found inside archive."
                            fi
                        else
                            echo "[install] Failed to extract zapret archive; place nfqws manually at ${ROOT}/bin/nfqws."
                        fi
                    else
                        echo "[install] Failed to download built-in nfqws; place it manually at ${ROOT}/bin/nfqws."
                    fi
                    rm -rf "${z_tmp}"
                else
                    echo "[install] Failed to resolve latest bol-van/zapret release; place nfqws manually at ${ROOT}/bin/nfqws."
                fi
            fi
        fi
    fi
}

if [ "${SKIP_DEPS}" -eq 0 ]; then
    pm="$(detect_pkg_manager)"
    ensure_required_deps "${pm}"
fi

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
