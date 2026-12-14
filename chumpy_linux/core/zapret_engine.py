"""Built-in Zapret (nfqws) binary resolver and strategy argument builder."""

from __future__ import annotations

import os
from pathlib import Path

ZAPRET_QNUM = 221
ZAPRET_FWMARK = 0x40000000
ZAPRET_TCP_PORTS = "80,443,2053,2083,2087,2096,8443"
ZAPRET_UDP_PORTS = "443,19294-19344,50000-50100"
ZAPRET_STRATEGIES: tuple[str, ...] = ("general_alt9", "general", "simple_fake")


def _trusted_nfqws_candidates() -> list[Path]:
    candidates: list[Path] = []
    env_bin = os.environ.get("CHUMPY_NFQWS_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    project_bin = Path(__file__).resolve().parent.parent.parent / "bin" / "nfqws"
    candidates.append(project_bin)
    return candidates


def resolve_nfqws_binary(explicit: str | None = None) -> Path:
    """Resolve ONLY Chumpy's bundled bin/nfqws (or explicit test override), never external system zapret."""
    trusted = [c for c in _trusted_nfqws_candidates() if c.is_file() and os.access(c, os.X_OK)]
    if explicit:
        exp_path = Path(explicit)
        if not exp_path.is_file() or not os.access(exp_path, os.X_OK):
            raise ValueError("Requested nfqws binary does not exist or is not executable")
        if exp_path.resolve() not in {c.resolve() for c in trusted}:
            raise ValueError("Untrusted nfqws binary path")
        return exp_path
    if trusted:
        return trusted[0]
    raise FileNotFoundError("Bundled Zapret binary (bin/nfqws) not found — run ./install.sh")


def nfqws_available() -> bool:
    try:
        resolve_nfqws_binary()
        return True
    except (FileNotFoundError, ValueError):
        return False


def bundled_zapret_assets_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "assets" / "zapret"


def normalize_zapret_strategy(strategy: str | None) -> str:
    val = (strategy or "").strip().lower()
    return val if val in ZAPRET_STRATEGIES else "general_alt9"


def build_nfqws_args(
    assets_dir: Path,
    strategy: str = "general_alt9",
    *,
    qnum: int = ZAPRET_QNUM,
    fwmark: int = ZAPRET_FWMARK,
) -> list[str]:
    """Build nfqws CLI arguments for built-in Zapret DPI bypass strategies."""
    strat = normalize_zapret_strategy(strategy)
    base_args = [
        f"--qnum={qnum}",
        f"--dpi-desync-fwmark={hex(fwmark)}",
    ]

    quic_google = assets_dir / "quic_initial_www_google_com.bin"
    quic_dbank = assets_dir / "quic_initial_dbankcloud_ru.bin"
    stun_bin = assets_dir / "stun.bin"
    tls_google = assets_dir / "tls_clienthello_www_google_com.bin"
    tls_4pda = assets_dir / "tls_clienthello_4pda_to.bin"
    tls_max = assets_dir / "tls_clienthello_max_ru.bin"

    list_general = assets_dir / "list-general.txt"
    list_google = assets_dir / "list-google.txt"
    list_exclude = assets_dir / "list-exclude.txt"
    ipset_exclude = assets_dir / "ipset-exclude.txt"

    excludes: list[str] = []
    if list_exclude.is_file():
        excludes.append(f"--hostlist-exclude={list_exclude}")
    if ipset_exclude.is_file():
        excludes.append(f"--ipset-exclude={ipset_exclude}")

    profiles: list[list[str]] = []

    # 1. QUIC (UDP 443) for listed services + general HTTPS/QUIC fallback (excluding RU/private lists).
    p_quic = ["--filter-udp=443"]
    if list_general.is_file():
        p_quic.append(f"--hostlist={list_general}")
    p_quic.extend(excludes)
    p_quic.extend(["--dpi-desync=fake", "--dpi-desync-repeats=6"])
    if quic_google.is_file():
        p_quic.append(f"--dpi-desync-fake-quic={quic_google}")
    profiles.append(p_quic)

    # 2. Discord Voice / STUN UDP.
    p_voice = ["--filter-udp=19294-19344,50000-50100", "--filter-l7=discord,stun", "--dpi-desync=fake", "--dpi-desync-repeats=6"]
    if quic_dbank.is_file():
        p_voice.append(f"--dpi-desync-fake-discord={quic_dbank}")
        p_voice.append(f"--dpi-desync-fake-stun={quic_dbank}")
    profiles.append(p_voice)

    # 3. Google / YouTube TCP 443.
    p_google = ["--filter-tcp=443"]
    if list_google.is_file():
        p_google.append(f"--hostlist={list_google}")
    p_google.append("--ip-id=zero")
    if strat == "general_alt9":
        p_google.extend(
            [
                "--dpi-desync=hostfakesplit",
                "--dpi-desync-repeats=4",
                "--dpi-desync-fooling=ts",
                "--dpi-desync-hostfakesplit-mod=host=www.google.com",
            ]
        )
    elif strat == "general":
        p_google.extend(["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=681", "--dpi-desync-split-pos=1"])
        if tls_google.is_file():
            p_google.append(f"--dpi-desync-split-seqovl-pattern={tls_google}")
    else:
        p_google.extend(["--dpi-desync=fake", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts"])
        if tls_google.is_file():
            p_google.append(f"--dpi-desync-fake-tls={tls_google}")
    profiles.append(p_google)

    # 4. Catch-all direct/per-app TCP (excluding list-exclude & ipset-exclude) so split-tunneled apps also bypass DPI.
    p_tcp = [f"--filter-tcp={ZAPRET_TCP_PORTS}", *excludes]
    if strat == "general_alt9":
        p_tcp.extend(
            [
                "--dpi-desync=hostfakesplit",
                "--dpi-desync-repeats=4",
                "--dpi-desync-fooling=ts",
                "--dpi-desync-hostfakesplit-mod=host=ozon.ru",
            ]
        )
    elif strat == "general":
        p_tcp.extend(["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=568", "--dpi-desync-split-pos=1"])
        if tls_4pda.is_file():
            p_tcp.append(f"--dpi-desync-split-seqovl-pattern={tls_4pda}")
    else:
        p_tcp.extend(["--dpi-desync=fake", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts"])
        if stun_bin.is_file():
            p_tcp.append(f"--dpi-desync-fake-tls={stun_bin}")
        if tls_google.is_file():
            p_tcp.append(f"--dpi-desync-fake-tls={tls_google}")
        if tls_max.is_file():
            p_tcp.append(f"--dpi-desync-fake-http={tls_max}")
    profiles.append(p_tcp)

    # 5. Catch-all direct UDP 443 fallback (excluding private/RU lists).
    p_udp_all = ["--filter-udp=443", *excludes, "--dpi-desync=fake", "--dpi-desync-repeats=6"]
    if quic_google.is_file():
        p_udp_all.append(f"--dpi-desync-fake-quic={quic_google}")
    profiles.append(p_udp_all)

    args = list(base_args)
    for idx, prof in enumerate(profiles):
        if idx > 0:
            args.append("--new")
        args.extend(prof)
    return args
