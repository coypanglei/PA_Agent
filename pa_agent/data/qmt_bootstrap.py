"""Ensure ``import xtquant`` resolves to xtquant-big-convert, not official MiniQMT."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _candidate_src_dirs() -> list[Path]:
    out: list[Path] = []
    env = (os.environ.get("XTQUANT_BIG_CONVERT_SRC") or "").strip()
    if env:
        out.append(Path(env))
    # PA_Agent/pa_agent/data -> workspace sibling xtquant_big_convert/src
    pa_agent_root = Path(__file__).resolve().parents[2]
    out.append(pa_agent_root.parent.parent / "xtquant_big_convert" / "src")
    return out


def ensure_xtquant_big_convert_on_path() -> None:
    for src in _candidate_src_dirs():
        shim = src / "xtquant" / "xtdata.py"
        if not shim.is_file():
            continue
        text = shim.read_text(encoding="utf-8", errors="ignore")[:400]
        if "bigqmt_signal_trader" not in text:
            continue
        key = str(src.resolve())
        if key not in sys.path:
            sys.path.insert(0, key)
        return


def assert_big_convert_xtdata(xtdata_module: object) -> None:
    path = str(getattr(xtdata_module, "__file__", "") or "")
    if not path:
        return
    norm = path.replace("\\", "/").lower()
    if "xtquant_big_convert" in norm:
        return
    try:
        head = Path(path).read_text(encoding="utf-8", errors="ignore")[:400]
    except OSError:
        head = ""
    if "bigqmt_signal_trader" in head:
        return
    raise RuntimeError(
        "当前加载的是官方 MiniQMT 的 xtquant，不是 xtquant-big-convert。"
        "请卸载 pip 包 xtquant，或设置环境变量 XTQUANT_BIG_CONVERT_SRC 指向 "
        "xtquant_big_convert/src，并把它放在 PYTHONPATH 最前。"
    )
