"""Self-contained HTML pages (inline SVG, no external assets): backtest report and live reconcile."""
from __future__ import annotations

import datetime as dt
import html
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

CSS = """
body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:24px;color:#1f2328;background:#fff}
h1{font-size:20px;margin:0 0 4px} h2{font-size:16px;margin:28px 0 8px;border-bottom:1px solid #d0d7de;padding-bottom:4px}
.sub{color:#656d76;font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:12px}
.card{border:1px solid #d0d7de;border-radius:6px;padding:8px 10px}
.card .k{font-size:12px;color:#656d76} .card .v{font-size:18px;font-weight:600;margin-top:2px}
.pos{color:#1a7f37} .neg{color:#cf222e}
table{border-collapse:collapse;font-size:12px;margin-top:6px} th,td{border:1px solid #d0d7de;padding:3px 6px;text-align:right;white-space:nowrap}
th{background:#f6f8fa;position:sticky;top:0} td.l,th.l{text-align:left}
.scroll{max-height:560px;overflow:auto;border:1px solid #d0d7de;display:inline-block;max-width:100%}
.note{font-size:12px;color:#57606a;line-height:1.7} .note li{margin:2px 0}
svg text{font-size:11px;fill:#57606a}
"""


def fmt_ts(ms, tz_hours: float = 8.0) -> str:
    if ms is None or (isinstance(ms, float) and np.isnan(ms)):
        return ""
    return (dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc) + dt.timedelta(hours=tz_hours)).strftime("%Y-%m-%d %H:%M")


def _num(v, digits: int = 2, signed: bool = False) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    if isinstance(v, (int, np.integer)) and not signed:
        return str(v)
    s = f"{float(v):+,.{digits}f}" if signed else f"{float(v):,.{digits}f}"
    return s


def _cls(v) -> str:
    try:
        return "pos" if float(v) > 0 else ("neg" if float(v) < 0 else "")
    except (TypeError, ValueError):
        return ""


def cards(items: Iterable[tuple[str, str, str]]) -> str:
    """items: (label, value_text, css_class)."""
    return '<div class="cards">' + "".join(
        f'<div class="card"><div class="k">{html.escape(k)}</div><div class="v {c}">{html.escape(v)}</div></div>'
        for k, v, c in items) + "</div>"


def table(df: pd.DataFrame, *, left: Sequence[str] = (), signed: Sequence[str] = (), digits: dict | None = None,
          scroll: bool = False) -> str:
    digits = digits or {}
    head = "".join(f'<th class="{"l" if c in left else ""}">{html.escape(str(c))}</th>' for c in df.columns)
    rows = []
    for rec in df.itertuples(index=False):
        tds = []
        for c, v in zip(df.columns, rec):
            if c in left or isinstance(v, str):
                tds.append(f'<td class="l">{html.escape("" if v is None else str(v))}</td>')
            else:
                txt = _num(v, digits.get(c, 2), signed=c in signed)
                tds.append(f'<td class="{_cls(v) if c in signed else ""}">{txt}</td>')
        rows.append("<tr>" + "".join(tds) + "</tr>")
    body = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    return f'<div class="scroll">{body}</div>' if scroll else body


def line_chart(series: list[tuple[str, str, np.ndarray, np.ndarray]], *, width: int = 1100, height: int = 300,
               tz_hours: float = 8.0, y_label: str = "", zero_line: bool = False, area_below: bool = False) -> str:
    """series: (name, color, x_ms, y). Step-free polyline; x is time."""
    series = [s for s in series if len(s[2])]
    if not series:
        return "<p class='sub'>无数据</p>"
    pad_l, pad_r, pad_t, pad_b = 70, 20, 14, 30
    xs = np.concatenate([s[2] for s in series]).astype(float)
    ys = np.concatenate([s[3] for s in series]).astype(float)
    x0, x1 = xs.min(), xs.max() if xs.max() > xs.min() else xs.min() + 1
    y0, y1 = float(ys.min()), float(ys.max())
    if zero_line:
        y0, y1 = min(y0, 0.0), max(y1, 0.0)
    if y1 == y0:
        y1 = y0 + 1
    span = y1 - y0
    y0, y1 = y0 - span * 0.05, y1 + span * 0.05
    W, H = width - pad_l - pad_r, height - pad_t - pad_b

    def X(v):
        return pad_l + (v - x0) / (x1 - x0) * W

    def Y(v):
        return pad_t + (y1 - v) / (y1 - y0) * H

    parts = [f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;height:auto">']
    for k in range(6):
        v = y0 + (y1 - y0) * k / 5
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#eaeef2"/>')
        parts.append(f'<text x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:,.1f}</text>')
    for k in range(7):
        v = x0 + (x1 - x0) * k / 6
        label = fmt_ts(v, tz_hours)[:10]
        parts.append(f'<text x="{X(v):.1f}" y="{height - 10}" text-anchor="middle">{label}</text>')
    if zero_line and y0 < 0 < y1:
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#8c959f" stroke-dasharray="4 3"/>')
    for name, color, x, y in series:
        pts = " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in zip(x.astype(float), y.astype(float)))
        if area_below:
            base = Y(max(y0, 0.0)) if y0 < 0 else Y(y0)
            parts.append(f'<polygon points="{X(float(x[0])):.1f},{base:.1f} {pts} {X(float(x[-1])):.1f},{base:.1f}" fill="{color}" opacity="0.18"/>')
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1.6"/>')
    lx = width - pad_r - 12 - sum(14 + 12 * len(s[0]) + 16 for s in series)
    for name, color, _, _ in series:
        parts.append(f'<rect x="{lx}" y="{pad_t + 2}" width="10" height="10" fill="{color}"/>'
                     f'<text x="{lx + 14}" y="{pad_t + 11}">{html.escape(name)}</text>')
        lx += 14 + 12 * len(name) + 16
    parts.append("</svg>")
    if y_label:
        return f"<div class='sub'>{html.escape(y_label)}</div>" + "".join(parts)
    return "".join(parts)


def bar_chart(labels: Sequence[str], values: Sequence[float], *, width: int = 1100, height: int = 220) -> str:
    if not len(values):
        return "<p class='sub'>无数据</p>"
    pad_l, pad_r, pad_t, pad_b = 70, 20, 10, 40
    W, H = width - pad_l - pad_r, height - pad_t - pad_b
    vmax = max(max(values), 0.0)
    vmin = min(min(values), 0.0)
    if vmax == vmin:
        vmax = vmin + 1

    def Y(v):
        return pad_t + (vmax - v) / (vmax - vmin) * H

    bw = W / len(values)
    parts = [f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;height:auto">',
             f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#8c959f"/>']
    for k in range(5):
        v = vmin + (vmax - vmin) * k / 4
        parts.append(f'<text x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>')
    step = max(1, len(labels) // 14)
    for k, (lab, v) in enumerate(zip(labels, values)):
        x = pad_l + k * bw + bw * 0.15
        y, h = (Y(v), Y(0) - Y(v)) if v >= 0 else (Y(0), Y(v) - Y(0))
        color = "#1a7f37" if v >= 0 else "#cf222e"
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw * 0.7:.1f}" height="{max(h, 0.5):.1f}" fill="{color}">'
                     f'<title>{html.escape(lab)}: {v:,.2f}</title></rect>')
        if k % step == 0:
            parts.append(f'<text x="{x + bw * 0.35:.1f}" y="{height - 22}" text-anchor="middle">{html.escape(lab)}</text>')
    parts.append("</svg>")
    return "".join(parts)


SIDE = {1: "多", -1: "空"}


def drawdown_series(equity: np.ndarray) -> np.ndarray:
    return equity - np.maximum.accumulate(equity)


def trade_rows(m: pd.DataFrame, tz_hours: float) -> pd.DataFrame:
    # Sort by exit time so 平仓后净值 is sequential: row_i ≈ row_{i-1} + 盈亏$
    # (entry-time order breaks this when positions overlap).
    t = m.sort_values(["exit_ts", "signal_id"]).reset_index(drop=True)
    # Numeric columns can come back as object dtype when the frame was concatenated
    # across symbols/timeframes; coerce so .round() works.
    for col in t.columns:
        if col in ("signal_ts", "exit_ts", "entry_ts", "trade_id", "signal_id", "setup", "side",
                   "exit_reason", "regime", "zone_id"):
            continue
        t[col] = pd.to_numeric(t[col], errors="ignore") if t[col].dtype != object else t[col]
    for col in ("entry", "init_sl", "tp1", "tp_remote", "lots", "partial_lots", "risk_money",
                "risk_pct_actual", "notional", "margin", "pnl", "equity_after", "r", "mae_r",
                "mfe_r", "bars_held", "tp1_frac", "tp1_exit", "runner_exit", "equity_before"):
        if col in t.columns:
            t[col] = pd.to_numeric(t[col], errors="coerce")
    return pd.DataFrame({
        "#": np.arange(1, len(t) + 1),
        "信号时间": [fmt_ts(x, tz_hours) for x in t["signal_ts"]],
        "成交时间": [fmt_ts(x, tz_hours) for x in t["entry_ts"]],
        "平仓时间": [fmt_ts(x, tz_hours) for x in t["exit_ts"]],
        "setup": t["setup"],
        "方向": [SIDE.get(int(s), "?") for s in t["side"]],
        "入场": t["entry"].round(2),
        "止损": t["init_sl"].round(2),
        "TP1": t["tp1"].astype(float).round(2),
        "远端": t["tp_remote"].astype(float).round(2),
        "手数": t["lots"],
        "TP1平": t["partial_lots"],
        "风险$": t["risk_money"],
        "风险%": t["risk_pct_actual"],
        "名义金额": t["notional"].round(0),
        "保证金": t["margin"],
        "实际杠杆": t["eff_leverage"],
        "出场": t["exit_reason"],
        "TP1部分出场": t["tp1_exit"].astype(float).round(2),
        "剩余出场": t["runner_exit"].astype(float).round(2),
        "盈亏$": t["pnl"],
        "R": t["r"].round(3),
        "平仓后净值": t["equity_after"],
        "跳过": t["skipped"],
    })


def _downsample(x: np.ndarray, y: np.ndarray, max_n: int = 1800) -> tuple[np.ndarray, np.ndarray]:
    n = len(x)
    if n <= max_n:
        return x.astype(float), y.astype(float)
    idx = np.linspace(0, n - 1, max_n).astype(int)
    return x.astype(float)[idx], y.astype(float)[idx]


def render_backtest(summary: dict, m: pd.DataFrame, metrics: dict, month: pd.DataFrame, *, cfg, tz_hours: float,
                    params_note: str = "", price_ms: np.ndarray | None = None,
                    price_close: np.ndarray | None = None, price_symbol: str = "XAUUSD") -> str:
    o = summary["overall"]
    per = summary["period"]
    taken = m[m["skipped"] == ""].sort_values("exit_ts")
    x = np.concatenate(([taken["entry_ts"].min() if len(taken) else 0], taken["exit_ts"].to_numpy(float)))
    eq = cfg.start_equity + np.concatenate(([0.0], taken["pnl"].cumsum().to_numpy(float)))
    cum_r = np.concatenate(([0.0], taken["r"].cumsum().to_numpy(float)))
    mt = metrics
    pf = mt["profit_factor"]
    body = [
        f"<h1>回测报告 {html.escape(summary['params_version'])} <span class='sub'>({summary['params_sha']})</span></h1>",
        f"<div class='sub'>{per['start']} .. {per['end']}，{per['weeks']} 周，{per['bars']} 根 M15；"
        f"初始资金 {cfg.start_equity:,.0f}，每单风险 {cfg.risk_pct}% {'复利' if cfg.compound else '固定'}；"
        f"M1 子 K 覆盖 {summary['m1_coverage']:.0%}；{html.escape(params_note)}</div>",
        cards([
            ("净利润", _num(mt["net_profit"], signed=True), _cls(mt["net_profit"])),
            ("收益率", f"{mt['return_pct']:+.2f}%", _cls(mt["return_pct"])),
            ("期末净值", _num(mt["end_equity"]), ""),
            ("最大回撤", f"{mt['max_dd_money']:,.2f} ({mt['max_dd_pct']:.1f}%)", "neg" if mt["max_dd_money"] else ""),
            ("胜率", f"{(mt['win_rate'] or 0) * 100:.1f}%", ""),
            ("盈亏比(均盈/均亏)", _num(mt["payoff_ratio"], 3), ""),
            ("利润因子", _num(pf, 3), _cls((pf or 1) - 1)),
            ("每笔期望", f"{o['expectancy_r']:+.3f}R" if o["expectancy_r"] is not None else "", _cls(o["expectancy_r"])),
            ("平均盈利 / 亏损", f"{_num(mt['avg_win'])} / {_num(mt['avg_loss'])}", ""),
            ("最大单笔盈 / 亏", f"{_num(mt['largest_win'])} / {_num(mt['largest_loss'])}", ""),
            ("交易笔数", f"{mt['trades']}（跳过 {mt['skipped']}）", ""),
            ("每周利润", _num(mt["profit_per_week"], signed=True), _cls(mt["profit_per_week"])),
            ("平均手数", _num(mt["avg_lots"], 3), ""),
            ("平均风险金额", f"{_num(mt['avg_risk_money'])}（{_num(mt['avg_risk_pct'], 2)}%）", ""),
            ("能拆 TP1 的比例", f"{(mt['split_share'] or 0) * 100:.0f}%", ""),
            ("最大连亏", str(mt["max_consecutive_losses"]), ""),
            ("单笔实际风险 p99 / 最高", f"{_num(mt.get('risk_pct_p99'), 2)}% / {_num(mt.get('risk_pct_max'), 2)}%",
             "neg" if (mt.get("risk_pct_max") or 0) > 1.5 * cfg.risk_pct else ""),
            ("最高同时在场初始风险（含已保本）", f"{_num(mt.get('max_open_risk_pct'), 2)}%", ""),
        ]),
        cards([
            ("账户杠杆", f"1:{mt['leverage']:.0f}", ""),
            ("平均单笔名义金额", _num(mt["avg_notional"], 0), ""),
            ("平均单笔保证金", _num(mt["avg_margin"]), ""),
            ("最高保证金占用", f"{_num(mt['max_margin_used'])}（{_num(mt['max_margin_pct'], 1)}%）", ""),
            ("最低保证金比例", f"{_num(mt['min_margin_level'], 0)}%", "neg" if (mt["min_margin_level"] or 1e9) < 300 else ""),
            ("实际杠杆 平均/最高", f"{_num(mt['avg_eff_leverage'])}x / {_num(mt['max_eff_leverage'])}x", ""),
            ("因保证金不足跳过", str(mt["skipped_margin"]), "neg" if mt["skipped_margin"] else ""),
        ]),
        "<h2>净值曲线</h2>",
        line_chart([("净值", "#0969da", x, eq)], tz_hours=tz_hours, y_label="账户货币"),
        line_chart([("回撤", "#cf222e", x, drawdown_series(eq))], height=160, tz_hours=tz_hours, area_below=True),
    ]
    if price_ms is not None and price_close is not None and len(price_ms) and len(price_close):
        px, py = _downsample(np.asarray(price_ms, float), np.asarray(price_close, float))
        body += [
            f"<h2>{html.escape(price_symbol)} 价格（M15 收盘）</h2>",
            line_chart([(price_symbol, "#bf8700", px, py)], tz_hours=tz_hours, y_label="价格"),
        ]
        if len(taken) and eq[0] != 0 and py[0] != 0:
            # Align equity steps with price window; normalize both to 100 at first overlapping point.
            t0 = float(max(x[0], px[0]))
            eq_mask = x.astype(float) >= t0
            px_mask = px >= t0
            if eq_mask.any() and px_mask.any():
                xn, yn = x.astype(float)[eq_mask], eq[eq_mask]
                pxn, pyn = px[px_mask], py[px_mask]
                body += [
                    "<h2>净值 vs 黄金（起点=100）</h2>",
                    "<div class='sub'>便于对照账户曲线与金价走势（各自除以窗口起点后 ×100）</div>",
                    line_chart([
                        ("净值", "#0969da", xn, yn / yn[0] * 100.0),
                        (price_symbol, "#bf8700", pxn, pyn / pyn[0] * 100.0),
                    ], tz_hours=tz_hours, y_label="指数（起点=100）"),
                ]
    body += [
        "<h2>累计 R</h2>",
        line_chart([("累计 R", "#8250df", x, cum_r)], height=220, tz_hours=tz_hours, zero_line=True),
        "<h2>月度盈亏</h2>",
        bar_chart(list(month["month"]), list(month["pnl"].astype(float))),
        table(month.rename(columns={"month": "月份", "trades": "笔数", "win_rate": "胜率", "pnl": "盈亏$", "r": "R"}),
              left=["月份"], signed=["盈亏$", "R"], digits={"胜率": 3}),
    ]
    if len(taken):
        g = taken.groupby("setup")
        by_setup = pd.DataFrame({"笔数": g.size(), "胜率": g["pnl"].apply(lambda s: (s > 0).mean()).round(3),
                                 "盈亏$": g["pnl"].sum().round(2), "R": g["r"].sum().round(2),
                                 "每笔R": g["r"].mean().round(3), "平均手数": g["lots"].mean().round(3)}).reset_index()
        body += ["<h2>按 setup</h2>", table(by_setup, left=["setup"], signed=["盈亏$", "R", "每笔R"], digits={"胜率": 3, "每笔R": 3, "平均手数": 3})]
        g = taken.groupby("exit_reason")
        by_exit = pd.DataFrame({"笔数": g.size(), "盈亏$": g["pnl"].sum().round(2), "每笔R": g["r"].mean().round(3)}).reset_index()
        body += ["<h2>按出场原因</h2>", table(by_exit, left=["exit_reason"], signed=["盈亏$", "每笔R"], digits={"每笔R": 3})]
    body += ["<h2>逐笔明细（北京时间，按平仓时间）</h2>",
             "<div class='sub'>按平仓先后排列，使「平仓后净值」= 上一笔平仓后净值 + 本笔盈亏$（允许重叠持仓）</div>",
             table(trade_rows(m, tz_hours), left=["信号时间", "成交时间", "平仓时间", "setup", "方向", "出场", "跳过"],
                   signed=["盈亏$", "R"], digits={"R": 3, "风险%": 2}, scroll=True)]
    body += ["<h2>口径说明</h2><ul class='note'>",
             "<li>价格是券商 bid K 线，多单按 ask = bid + 点差成交；止损单成交另加 0.02 ATR 滑点；跳空穿过止损按开盘价成交。</li>",
             "<li>同一根 K 线内先后顺序未知时按最坏情况：成交那根只检查止损；止损和止盈在同一根里都碰到算止损。有 M1 数据的区间按 M1 逐根回放。</li>",
             f"<li>手数用实盘同一个函数：按开仓前已实现净值的 {cfg.risk_pct}% 算，向下取整到 0.01；"
             f"不够拆时在 {cfg.max_overshoot} 倍风险内补到 0.02 手，补不了就整单不拆；最小手数风险超标的信号记为“跳过”，不计盈亏。</li>",
             "<li>TP1 部分按 TP1 价格平，剩余部分按其实际出场价（保本、追踪、远端止盈、21:00 收盘平仓）计算。</li>",
             f"<li>R = 盈亏 ÷ 初始风险；表里的 R 来自回测（按 {int(cfg.tp1_frac * 100)}% 比例），金额按实际手数比例计算，两者在手数取整时会有小差。"
             f"佣金 {cfg.commission_per_lot}/手；隔夜利息未计（21:00 前全部平仓）。</li>",
             "<li>风控（并发 3 单、总敞口 3R、日亏 4R、连亏 4 笔）在回测里按 R 执行，被拦截的信号不出现在明细里。</li>",
             f"<li>杠杆 1:{cfg.leverage:.0f}：保证金 = 手数 × 合约 100 盎司 × 入场价 ÷ 杠杆。手数按止损风险算，杠杆不改变每笔盈亏，"
             "只决定占用多少保证金；同时持仓的保证金超过可用净值时该笔记为“跳过”。实际杠杆 = 同时持仓的名义金额合计 ÷ 净值。"
             "保证金比例只按已实现净值计算，未计浮亏（每笔止损 1%、总敞口 3%，浮亏影响很小）。</li></ul>"]
    return page(f"回测 {summary['params_version']} {per['start']}..{per['end']}", "".join(body))


def page(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f"<style>{CSS}</style></head><body>{body}</body></html>")
