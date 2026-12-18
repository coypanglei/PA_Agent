"""Which live events reach the phone, and how they read.

P0: needs a human now (order/SL failure, engine down or erroring, unmanaged or
    unprotected position, risk halt).
P1: trade lifecycle (fill, TP1 -> breakeven, close) and engine start/recovery.
P2: one digest per trading day after the session flat time.
Pending placement, cancels and expiries are deliberately silent.
"""
from __future__ import annotations

from collections import Counter
from typing import Iterable

from pa_engine.notify.pushplus import Message

SIDE = {1: "多", -1: "空"}
RISK_HALT = {"daily_loss_limit": "当日亏损达上限", "consecutive_losses": "连续亏损达上限"}
EXIT_REASON = {"sl": "止损", "tp": "止盈", "tp1+be": "TP1 后保本出场", "tp1+trail": "TP1 后追踪止损",
               "tp1+tp": "TP1 后远端止盈", "tp1+other": "TP1 后其他平仓", "pre_be": "TP1 前保本出场",
               "other": "其他(手动/时间/收盘平仓)"}


def _side(e: dict) -> str:
    return SIDE.get(int(e.get("side") or 0), "?")


def event_alert(e: dict, *, day_r: float | None = None) -> Message | None:
    kind = e.get("kind")
    if kind == "order_send" and not e.get("ok"):
        what = str(e.get("what") or "")
        op = what.split(" ")[0]
        protect = op in ("modify_sl", "close", "partial_tp1")
        lines = [f"操作: {what}", f"retcode={e.get('retcode')} {e.get('comment') or ''}".strip(),
                 f"订单备注: {e.get('req_comment') or '-'}"]
        lines.append("持仓的止损/平仓没执行，请立刻检查 MT5" if protect else "信号可能只下成部分腿")
        return Message("P0", f"{'保护单' if protect else '下单'}失败", lines, key=f"fail:{op}:{e.get('req_comment')}")
    if kind == "close_unresolved":
        return Message("P0", "平仓结果待确认", [f"信号 {e.get('id')}，平仓订单 {e.get('order')}",
                       "保留持仓记录与止损，等待成交对账"],
                       key=f"close_unresolved:{e.get('id')}", cooldown_s=600)
    if kind == "tp1_unresolved":
        return Message("P0", "TP1 平仓结果待确认",
                       [f"信号 {e.get('id')}", f"当前手数 {e.get('current_volume')}，目标余量 {e.get('target_volume')}",
                        "保留原始止损，等待成交对账后再处理剩余量"],
                       key=f"tp1_unresolved:{e.get('id')}", cooldown_s=600)
    if kind == "filled":
        lines = [f"{e.get('setup')} {_side(e)} 成交价 {e.get('price'):.2f}",
                 f"止损 {e.get('sl')}  TP1 {e.get('tp1')}  远端 {e.get('tp_remote')}",
                 f"手数 {e.get('lots')}(TP1 平 {e.get('partial_lots') or '不拆'})  信号 {e.get('id')}"]
        return Message("P1", f"成交 {e.get('setup')} {_side(e)}", lines)
    if kind == "tp1":
        sl = e.get("new_sl")
        lines = [f"{e.get('setup')} {_side(e)} 到 TP1,平掉 {e.get('closed_lots') or 0} 手",
                 f"剩余仓位止损移到 {sl}" if sl is not None else "未能计算保本价",
                 f"信号 {e.get('id')}"]
        return Message("P0" if sl is None else "P1", f"TP1 {e.get('setup')}", lines)
    if kind == "pre_be":
        return Message("P1", f"保本 {e.get('setup')} {_side(e)}",
                       [f"未到 TP1,止损已移到 {e.get('new_sl')}", f"信号 {e.get('id')}"])
    if kind == "closed":
        r = float(e.get("r") or 0.0)
        tr = e.get("trade") or {}
        meta = tr.get("meta") or {}
        lines = [f"{tr.get('setup')} {SIDE.get(int(tr.get('side') or 0), '?')} {r:+.2f}R  "
                 f"盈亏 {meta.get('money', '?')}",
                 f"出场: {EXIT_REASON.get(str(e.get('reason')), e.get('reason'))}",
                 f"入场 {tr.get('entry', 0):.2f} → 出场 {tr.get('exit_price', 0):.2f}"]
        if day_r is not None:
            lines.append(f"当日累计 {day_r:+.2f}R")
        return Message("P1", f"平仓 {r:+.2f}R", lines)
    if kind == "closed_untracked":
        return Message("P0", "平仓但查不到成交记录", [f"信号 {e.get('id')}", "当日 R 和连亏计数没有更新，请核对 MT5 历史"])
    if kind == "unmanaged":
        return Message("P0", "发现引擎不认识的持仓", [f"ticket {e.get('ticket')} 手数 {e.get('volume')}",
                                                f"备注 {e.get('comment') or '-'}", "引擎不会管理它，请手动处理"],
                       key=f"unmanaged:{e.get('ticket')}", cooldown_s=86400)
    if kind == "no_sl":
        return Message("P0", "持仓没有止损", [f"ticket {e.get('ticket')} 信号 {e.get('id')}", "请立刻在 MT5 补止损或平仓"],
                       key=f"no_sl:{e.get('ticket')}", cooldown_s=3600)
    if kind == "blocked" and e.get("reason") in RISK_HALT:
        return Message("P0", "风控暂停开仓", [RISK_HALT[str(e.get("reason"))], "当日不再开新仓，已有持仓照常管理"],
                       key=f"halt:{e.get('reason')}", cooldown_s=12 * 3600)
    return None


def errors_alert(n: int, last_error: str | None) -> Message:
    return Message("P0", f"引擎连续报错 {n} 次", [last_error or "-", "已断开 MT5 重连；持续报错请检查终端和网络"], key="errors")


def data_gap_alert(tf: str) -> Message:
    return Message("P1", f"本地 {tf} K 线有补不回的缺口",
                   ["MT5 已不保留停机期间的 K 线，回测在这段会缺数据", "可用 tools/eng_import_m1_csv.py 导入外部数据补齐"],
                   key=f"gap_{tf}", cooldown_s=86_400)


def recovered_alert(n: int) -> Message:
    return Message("P1", "引擎已恢复", [f"此前连续报错 {n} 次"], key="recovered", cooldown_s=600)


def start_alert(version: str, dry: bool, equity: float | None, open_trades: int) -> Message:
    lines = [f"参数 {version}{' (dry，不下真单)' if dry else ''}", f"在途信号/持仓 {open_trades}"]
    if equity is not None:
        lines.append(f"净值 {equity:.2f}")
    return Message("P1", "引擎启动", lines, key="start", cooldown_s=600)


def daily_digest(rows: Iterable[dict], *, day_label: str, equity: float | None) -> Message | None:
    """Digest of one local day's events.jsonl rows; None when the market was shut (no bars)."""
    c: Counter = Counter()
    rs: list[float] = []
    by_setup: dict[str, list[float]] = {}
    cancels: Counter = Counter()
    for e in rows:
        kind = e.get("kind")
        c[kind] += 1
        if kind == "closed":
            r = float(e.get("r") or 0.0)
            rs.append(r)
            by_setup.setdefault(str((e.get("trade") or {}).get("setup")), []).append(r)
        elif kind == "order_send" and str(e.get("what", "")).startswith("cancel") and e.get("ok"):
            cancels[str(e["what"]).split(" ", 1)[-1]] += 1
        elif kind == "order_send" and not e.get("ok"):
            c["send_fail"] += 1
    if not c["bar"]:
        return None
    wins = sum(1 for r in rs if r > 0)
    lines = [f"K 线 {c['bar']} 根  挂单 {c['placed']}  成交 {c['filled']}  平仓 {len(rs)}",
             f"合计 {sum(rs):+.2f}R  胜 {wins}/{len(rs)}" if rs else "今日无平仓"]
    for setup, vals in sorted(by_setup.items()):
        lines.append(f"  {setup}: {len(vals)} 笔 {sum(vals):+.2f}R")
    if cancels:
        lines.append("撤单: " + "  ".join(f"{k} {v}" for k, v in cancels.most_common()))
    # ``veto`` is every SignalFilter rejection (htf / vol / vr / dw / LLM…), not LLM alone.
    veto_reasons: Counter = Counter(str(e.get("reason") or "?") for e in rows if e.get("kind") == "veto")
    extra = [f"{name} {c[k]}" for k, name in (("blocked", "风控拦截"), ("send_fail", "下单失败")) if c[k]]
    if veto_reasons:
        extra.append("信号否决 " + " ".join(f"{r}×{n}" for r, n in veto_reasons.most_common()))
    if extra:
        lines.append("  ".join(extra))
    if equity is not None:
        lines.append(f"净值 {equity:.2f}")
    return Message("P2", f"日报 {day_label} {sum(rs):+.2f}R", lines, key=f"digest:{day_label}", cooldown_s=86400)
