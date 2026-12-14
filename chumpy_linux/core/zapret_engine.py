"""Built-in Zapret (nfqws) binary resolver and strategy argument builder."""

from __future__ import annotations

import os
from pathlib import Path

ZAPRET_QNUM = 221
ZAPRET_FWMARK = 0x40000000
ZAPRET_TCP_PORTS = "80,443,2053,2083,2087,2096,8443"
ZAPRET_UDP_PORTS = "443,19294-19344,50000-50100"
ZAPRET_STRATEGIES: tuple[str, ...] = (
    "general_alt9",
    "general",
    "general_alt",
    "general_alt4",
    "multidisorder",
    "simple_fake",
)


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


def _build_tcp_desync_args(
    strat: str,
    *,
    is_google: bool,
    tls_google: Path,
    tls_4pda: Path,
    tls_max: Path,
    stun_bin: Path,
) -> list[str]:
    """Return TCP desync flags for the selected strategy and profile target."""
    if strat == "general_alt9":
        host = "www.google.com" if is_google else "ozon.ru"
        return [
            "--dpi-desync=hostfakesplit",
            "--dpi-desync-repeats=4",
            "--dpi-desync-fooling=ts",
            f"--dpi-desync-hostfakesplit-mod=host={host}",
        ]
    if strat == "general":
        seqovl = 681 if is_google else 568
        pat = tls_google if is_google else tls_4pda
        args = ["--dpi-desync=multisplit", f"--dpi-desync-split-seqovl={seqovl}", "--dpi-desync-split-pos=1"]
        if pat.is_file():
            args.append(f"--dpi-desync-split-seqovl-pattern={pat}")
        return args
    if strat == "general_alt":
        seqovl = 652 if is_google else 568
        pos = 2 if is_google else 1
        pat = tls_google if is_google else tls_4pda
        fake_tls = tls_google if is_google else tls_max
        args = [
            "--dpi-desync=fake,multisplit",
            "--dpi-desync-repeats=6",
            "--dpi-desync-fooling=ts",
            f"--dpi-desync-split-seqovl={seqovl}",
            f"--dpi-desync-split-pos={pos}",
        ]
        if pat.is_file():
            args.append(f"--dpi-desync-split-seqovl-pattern={pat}")
        if fake_tls.is_file():
            args.append(f"--dpi-desync-fake-tls={fake_tls}")
        if not is_google and tls_max.is_file():
            args.append(f"--dpi-desync-fake-http={tls_max}")
        return args
    if strat == "general_alt4":
        args = [
            "--dpi-desync=fake,fakedsplit",
            "--dpi-desync-repeats=6",
            "--dpi-desync-fooling=badseq",
            "--dpi-desync-badseq-increment=1000",
            "--dpi-desync-split-pos=1",
        ]
        fake_tls = tls_google if is_google else (tls_max if tls_max.is_file() else tls_google)
        if fake_tls.is_file():
            args.append(f"--dpi-desync-fake-tls={fake_tls}")
        if not is_google and tls_max.is_file():
            args.append(f"--dpi-desync-fake-http={tls_max}")
        return args
    if strat == "multidisorder":
        args = [
            "--dpi-desync=fake,multidisorder",
            "--dpi-desync-split-pos=1,midsld",
            "--dpi-desync-repeats=8",
            "--dpi-desync-fooling=ts,badseq",
        ]
        fake_tls = tls_google if is_google else (tls_4pda if tls_4pda.is_file() else tls_google)
        if fake_tls.is_file():
            args.append(f"--dpi-desync-fake-tls={fake_tls}")
        if not is_google and tls_max.is_file():
            args.append(f"--dpi-desync-fake-http={tls_max}")
        return args

    # Fallback: simple_fake
    args = ["--dpi-desync=fake", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts"]
    if is_google:
        if tls_google.is_file():
            args.append(f"--dpi-desync-fake-tls={tls_google}")
        return args
    if stun_bin.is_file():
        args.append(f"--dpi-desync-fake-tls={stun_bin}")
    if tls_google.is_file():
        args.append(f"--dpi-desync-fake-tls={tls_google}")
    if tls_max.is_file():
        args.append(f"--dpi-desync-fake-http={tls_max}")
    return args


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
    p_google.extend(
        _build_tcp_desync_args(
            strat,
            is_google=True,
            tls_google=tls_google,
            tls_4pda=tls_4pda,
            tls_max=tls_max,
            stun_bin=stun_bin,
        )
    )
    profiles.append(p_google)

    # 4. Catch-all direct/per-app TCP (excluding list-exclude & ipset-exclude) so split-tunneled apps also bypass DPI.
    p_tcp = [
        f"--filter-tcp={ZAPRET_TCP_PORTS}",
        *excludes,
        *_build_tcp_desync_args(
            strat,
            is_google=False,
            tls_google=tls_google,
            tls_4pda=tls_4pda,
            tls_max=tls_max,
            stun_bin=stun_bin,
        ),
    ]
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
