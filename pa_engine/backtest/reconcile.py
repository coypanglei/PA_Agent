"""Live vs backtest reconciliation over the window the live engine actually ran.

Signal ids are deterministic (setup, side, bar time, zone), so both sides must
produce the same set. For trades that exist on both sides the page shows
entry slippage, exit difference, R and money side by side.
"""
from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from pa_engine.backtest.html_report import SIDE, _cls, _num, cards, fmt_ts, line_chart, page, table
from pa_engine.backtest.money import MoneyConfig, simulate_money
from pa_engine.backtest.runner import run_backtest
from pa_engine.config import Params
from pa_engine.core.types import BarFrame
from pa_engine.data.store import SymbolSpec, load_frame, try_load_frame


@dataclass
class LiveLog:
    bars: list[int] = field(default_factory=list)
    signals: dict[str, dict] = field(default_factory=dict)  # placed / blocked by the engine
    trades: dict[str, dict] = field(default_factory=dict)  # closed trades (Trade as dict)
    send_fail: int = 0


def load_live(events: Path, version: str, start_ms: int, end_ms: int | None = None) -> LiveLog:
    log = LiveLog()
    if not events.exists():
        return log
    with open(events, encoding="utf-8") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("params") != version or e.get("dry"):
                continue
            ts = int(e.get("ts", 0))
            if ts < start_ms or (end_ms is not None and ts >= end_ms):
                continue
            kind = e.get("kind")
            if kind == "bar":
                log.bars.append(int(e["bar_ts"]))
            elif e.get("src") == "engine" and kind in ("placed", "blocked"):
                log.signals[e["id"]] = e
            elif kind == "place_skip" and e.get("id"):
                # The broker refused at sizing (min-lot overshoot, no account) and the engine
                # logged nothing: to the account that is a block, so compare it as one.
                why = str(e.get("why") or "")
                log.signals[e["id"]] = {**e, "kind": "blocked", "reason": why.split(" ")[0], "detail": why}
            elif kind == "closed" and e.get("trade"):
                log.trades[e["id"]] = e["trade"]
            elif kind == "order_send" and not e.get("ok"):
                log.send_fail += 1
    return log


def reconcile(p: Params, live: LiveLog, spec: SymbolSpec, money: MoneyConfig, bars: BarFrame | None = None,
              m1: BarFrame | None = None, *, use_m1: bool = True) -> dict:
    """Replay the live window with the same filters, M1 fills and sizing as ``api.backtest``.

    M1 is loaded from the store only together with the bars; callers passing ``bars`` pass ``m1`` too.
    """
    from pa_engine.llm.bundle import build_llm

    if bars is None:
        bars = load_frame(p.symbol, p.timeframe)
        if m1 is None and use_m1:
            m1 = try_load_frame(p.symbol, "M1")
    first, end = min(live.bars), max(live.bars) + bars.tf_ms
    bundle = build_llm(p)
    sizing = {}
    if p.risk.risk_basis == "money":
        sizing = {"spec": spec, "equity": money.start_equity, "compound": money.compound}
    res = run_backtest(p, bars, start_ms=first, end_ms=end, m1=m1, filters=bundle.filters,
                       tp1_hook=bundle.tp1_hook, keep_events=True, **sizing)
    bt_sig = {e["id"]: e for e in res.events if e["kind"] in ("placed", "blocked")}
    bt_trades = simulate_money(res.trades, spec, money) if len(res.trades) else res.trades
    bt_by_id = {r.signal_id: r for r in bt_trades.itertuples(index=False)} if len(bt_trades) else {}
    ids = sorted(set(live.signals) | set(bt_sig), key=lambda k: (live.signals.get(k) or bt_sig.get(k)).get("ts", 0))
    sig_rows = []
    for k in ids:
        lv, bt = live.signals.get(k), bt_sig.get(k)
        src = lv or bt
        status = "一致" if lv and bt and lv["kind"] == bt["kind"] else ("只在实盘" if not bt else ("只在回测" if not lv else "处理不同"))
        sig_rows.append({"信号": k, "setup": src.get("setup"), "方向": SIDE.get(int(src.get("side") or 0), ""),
                         "入场": src.get("entry"), "止损": src.get("stop"),
                         "实盘": lv["kind"] + (f"({lv.get('reason')})" if lv.get("reason") else "") if lv else "",
                         "回测": bt["kind"] + (f"({bt.get('reason')})" if bt.get("reason") else "") if bt else "",
                         "状态": status})
    trade_rows = []
    for k in sorted(set(live.trades) | set(bt_by_id)):
        lt, bt = live.trades.get(k), bt_by_id.get(k)
        risk = abs(float((lt or {}).get("entry", 0) or (bt.entry if bt else 0)) - float((lt or {}).get("init_sl", 0) or (bt.init_sl if bt else 0))) or 1.0
        side = int((lt or {}).get("side") or (bt.side if bt else 1))
        row = {"信号": k, "setup": (lt or {}).get("setup") or (bt.setup if bt else ""), "方向": SIDE.get(side, ""),
               "成交时间": fmt_ts((lt or {}).get("entry_ts") or (bt.entry_ts if bt else None), p.session.tz_offset_hours),
               "回测入场": bt.entry if bt else None, "实盘入场": lt.get("entry") if lt else None,
               "入场滑点R": None, "回测出场": bt.exit_price if bt else None, "实盘出场": lt.get("exit_price") if lt else None,
               "回测原因": bt.exit_reason if bt else "", "实盘原因": lt.get("exit_reason") if lt else "",
               "回测R": round(float(bt.r), 3) if bt else None, "实盘R": round(float(lt["r"]), 3) if lt else None, "R差": None,
               "回测$": float(bt.pnl) if bt else None, "实盘$": (lt.get("meta") or {}).get("money") if lt else None,
               "状态": "两边都有" if lt and bt else ("只在实盘" if lt else "只在回测")}
        if lt and bt:
            row["入场滑点R"] = round(-side * (float(lt["entry"]) - float(bt.entry)) / risk, 3)
            row["R差"] = round(float(lt["r"]) - float(bt.r), 3)
        trade_rows.append(row)
    sig_df, tr_df = pd.DataFrame(sig_rows), pd.DataFrame(trade_rows)
    both = tr_df[tr_df["状态"] == "两边都有"] if len(tr_df) else tr_df
    return {
        "window": [first, end], "live_bars": len(live.bars), "send_fail": live.send_fail,
        "signals": sig_df, "trades": tr_df,
        "signals_ok": bool(len(sig_df) == 0 or (sig_df["状态"] == "一致").all()),
        "live_r": round(sum(float(t["r"]) for t in live.trades.values()), 3),
        "bt_r": round(float(bt_trades["r"].sum()), 3) if len(bt_trades) else 0.0,
        "live_money": round(sum(float((t.get("meta") or {}).get("money", 0)) for t in live.trades.values()), 2),
        "bt_money": round(float(bt_trades["pnl"].sum()), 2) if len(bt_trades) else 0.0,
        "avg_slip_r": round(float(both["入场滑点R"].mean()), 3) if len(both) else None,
        "avg_r_diff": round(float(both["R差"].mean()), 3) if len(both) else None,
        "live_trades_list": live.trades, "bt_trades": bt_trades,
    }


def render_reconcile(p: Params, rec: dict) -> str:
    tz = p.session.tz_offset_hours
    sig, tr = rec["signals"], rec["trades"]
    n_sig_bad = int((sig["状态"] != "一致").sum()) if len(sig) else 0
    n_both = int((tr["状态"] == "两边都有").sum()) if len(tr) else 0
    body = [
        f"<h1>实盘 vs 回测对账 {html.escape(p.version)}</h1>",
        f"<div class='sub'>{fmt_ts(rec['window'][0], tz)} .. {fmt_ts(rec['window'][1], tz)}（北京时间），实盘处理 K 线 {rec['live_bars']} 根</div>",
        cards([
            ("信号一致", "是" if rec["signals_ok"] else f"否（{n_sig_bad} 个不一致）", "pos" if rec["signals_ok"] else "neg"),
            ("信号数", str(len(sig)), ""),
            ("成交笔数 两边/实盘/回测", f"{n_both} / {len(rec['live_trades_list'])} / {len(rec['bt_trades'])}", ""),
            ("实盘 R / 回测 R", f"{rec['live_r']:+.2f} / {rec['bt_r']:+.2f}", _cls(rec["live_r"] - rec["bt_r"])),
            ("实盘 $ / 回测 $", f"{rec['live_money']:+,.2f} / {rec['bt_money']:+,.2f}", _cls(rec["live_money"] - rec["bt_money"])),
            ("平均入场滑点", f"{rec['avg_slip_r']:+.3f}R" if rec["avg_slip_r"] is not None else "-", _cls(rec["avg_slip_r"] or 0)),
            ("平均 R 差(实盘-回测)", f"{rec['avg_r_diff']:+.3f}R" if rec["avg_r_diff"] is not None else "-", _cls(rec["avg_r_diff"] or 0)),
            ("下单失败", str(rec["send_fail"]), "neg" if rec["send_fail"] else ""),
        ]),
    ]
    lt = sorted(rec["live_trades_list"].values(), key=lambda t: t.get("exit_ts", 0))
    bt = rec["bt_trades"].sort_values("exit_ts") if len(rec["bt_trades"]) else rec["bt_trades"]
    series = []
    if len(bt):
        series.append(("回测 $", "#8250df", np.concatenate(([rec["window"][0]], bt["exit_ts"].to_numpy(float))),
                       np.concatenate(([0.0], bt["pnl"].cumsum().to_numpy(float)))))
    if lt:
        series.append(("实盘 $", "#0969da", np.array([rec["window"][0]] + [t["exit_ts"] for t in lt], float),
                       np.concatenate(([0.0], np.cumsum([float((t.get("meta") or {}).get("money", 0)) for t in lt])))))
    body += ["<h2>累计盈亏</h2>", line_chart(series, tz_hours=tz, zero_line=True) if series else "<p class='sub'>窗口内还没有平仓</p>"]
    body += ["<h2>逐笔对照</h2>",
             table(tr, left=["信号", "setup", "方向", "成交时间", "回测原因", "实盘原因", "状态"],
                   signed=["入场滑点R", "R差", "回测$", "实盘$", "回测R", "实盘R"], digits={"入场滑点R": 3, "R差": 3, "回测R": 3, "实盘R": 3},
                   scroll=True) if len(tr) else "<p class='sub'>窗口内没有成交</p>"]
    body += ["<h2>信号对照</h2>",
             table(sig, left=["信号", "setup", "方向", "实盘", "回测", "状态"], scroll=True) if len(sig) else "<p class='sub'>窗口内没有信号</p>"]
    body += ["<h2>怎么看</h2><ul class='note'>",
             "<li><b>信号对照必须全部“一致”</b>：同样的 K 线、同样的参数，程序必须给出同样的信号和同样的处理（下单或被风控拦截）。不一致说明实盘和回测的代码路径或数据不同，要先查清楚。</li>",
             "<li><b>入场滑点R</b>：实盘成交价比回测差多少，以 R 计，负数表示实盘更差。长期均值明显低于 -0.05R 时，要调大回测的滑点假设。</li>",
             "<li><b>R差</b>：同一信号的实盘 R 减回测 R。来源：滑点、TP1 由引擎按 tick 平仓（回测按 TP1 价）、手数取整、点差变化。</li>",
             "<li>“只在实盘/只在回测”的成交：多半是挂单在边界价位附近，一边成交另一边没成交；数量多就要检查成交判定。</li>",
             "<li>回测金额按窗口开始时的设定资金和实盘同一套手数规则计算，只用于对比方向和量级。</li></ul>"]
    return page(f"对账 {p.version}", "".join(body))
