"""Rule-ledger evaluation for price-action pattern features.

The pattern features are not reported as bare numbers: every feature is a named
rule with an id, a condition, a status and the evidence (bars, prices) that
supports it.  This is the "explain by rules" layer for the deterministic
detectors in `patterns.py`.

Status vocabulary
-----------------
satisfied       rule condition is currently true
violated        the structure formed but its invalidation condition occurred
pending         the structure exists and is waiting for confirmation
not_applicable  no such structure in the lookback window

All evaluations are causal (only bars up to the last one are used).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from pa_engine.features.compute import _wilder_atr
from pa_engine.features.patterns import (
    detect_breakout_tests,
    detect_double_patterns,
    wedge_triangle_proxy,
)

STATUS_ZH = {
    "satisfied": "满足",
    "violated": "已失效",
    "pending": "待确认",
    "not_applicable": "不适用",
}

RULES: dict[str, dict[str, str]] = {
    "R-DT-01": {"family": "double_top", "name": "双顶结构",
                "condition": "两个确认摆动高点价差 ≤ tol×ATR，中间有反向摆动低点（颈线）",
                "source": "E32 双顶和双底 §定义放宽"},
    "R-DT-02": {"family": "double_top", "name": "颈线确认",
                "condition": "收盘跌破两高点之间的回调低点（颈线）", "source": "E32"},
    "R-DT-03": {"family": "double_top", "name": "形态失效",
                "condition": "收盘站上第二个高点", "source": "E32 §失效"},
    "R-DT-04": {"family": "double_top", "name": "等距目标",
                "condition": "目标 = 颈线 −（最高点 − 颈线）", "source": "E32 / E13"},
    "R-DT-05": {"family": "double_top", "name": "背景判定",
                "condition": "趋势中为双顶熊旗（顺势 H2/L2）；趋势末端为反转候选（仅诊断）",
                "source": "E32 §小的是旗形 / E31"},
    "R-DB-01": {"family": "double_bottom", "name": "双底结构",
                "condition": "两个确认摆动低点价差 ≤ tol×ATR，中间有反向摆动高点（颈线）",
                "source": "E32 双顶和双底 §定义放宽"},
    "R-DB-02": {"family": "double_bottom", "name": "颈线确认",
                "condition": "收盘升破两低点之间的反弹高点（颈线）", "source": "E32"},
    "R-DB-03": {"family": "double_bottom", "name": "形态失效",
                "condition": "收盘跌破第二个低点", "source": "E32 §失效"},
    "R-DB-04": {"family": "double_bottom", "name": "等距目标",
                "condition": "目标 = 颈线 +（颈线 − 最低点）", "source": "E32 / E13"},
    "R-DB-05": {"family": "double_bottom", "name": "背景判定",
                "condition": "趋势中为双底牛旗（顺势 H2/L2）；趋势末端为反转候选（仅诊断）",
                "source": "E32 §小的是旗形 / E31"},
    "R-BT-01": {"family": "breakout_test", "name": "突破测试",
                "condition": "收盘突破前20根极值后，价格回到突破位（±tol×ATR）",
                "source": "E13 突破测试和等距目标"},
    "R-WG-01": {"family": "wedge", "name": "楔形/三角代理",
                "condition": "最近三个摆动高点/低点同向推进且边界收敛（三推代理）",
                "source": "E28/E29 楔形 / E16 三角形"},
}


@dataclass(frozen=True)
class PatternRule:
    id: str
    family: str
    name: str
    condition: str
    status: str
    detail: str
    source: str = ""
    evidence: tuple[tuple[str, object], ...] = ()

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "family": self.family,
            "name": self.name,
            "condition": self.condition,
            "status": self.status,
            "detail": self.detail,
            "source": self.source,
            "evidence": {k: v for k, v in self.evidence},
        }


def _k(i: int, n: int) -> str:
    """Chronological index -> K label (newest bar is K1)."""
    return "K%d" % (n - i)


def _rule(rule_id: str, status: str, detail: str, evidence: dict | None = None) -> PatternRule:
    meta = RULES.get(rule_id, {})
    return PatternRule(
        id=rule_id,
        family=meta.get("family", ""),
        name=meta.get("name", rule_id),
        condition=meta.get("condition", ""),
        status=status,
        detail=detail,
        source=meta.get("source", ""),
        evidence=tuple((k, v) for k, v in (evidence or {}).items()),
    )


def _ctx_rule(rule_id: str, kind: str, trend: int, n: int, ev) -> PatternRule:
    """R-DT-05 / R-DB-05 background rule: flag inside a trend vs reversal candidate."""
    is_top = kind == "double_top"
    if trend == 0:
        return _rule(rule_id, "pending",
                     "方向不明（区间/过渡）：按区间边界处理，等收盘确认方向",
                     {"trend": trend})
    with_trend = (is_top and trend < 0) or ((not is_top) and trend > 0)
    if with_trend:
        flag = "双顶熊旗" if is_top else "双底牛旗"
        return _rule(rule_id, "satisfied",
                     "趋势中为%s：按顺势 H2/L2 处理（不是主要反转）；回调浅且两个极点都在均线附近时更可信" % flag,
                     {"trend": trend, "kind": kind})
    return _rule(rule_id, "satisfied",
                 "趋势末端反转候选：需趋势线突破 + 前极点测试失败（MTR 组件）才升级；当前仅诊断",
                 {"trend": trend, "kind": kind})


def _double_rules(h, l, c, atr, *, swing_n, tol_atr, lookback, max_wait, always_in):
    n = len(c)
    events = detect_double_patterns(
        h, l, c, atr=atr, swing_n=swing_n, tol_atr=tol_atr, max_wait=max_wait,
        always_in=always_in,
    )
    rules: list[PatternRule] = []
    for kind, prefix in (("double_top", "DT"), ("double_bottom", "DB")):
        evs = [e for e in events if e.kind == kind]
        recent = [
            e for e in evs
            if e.second_conf_idx >= n - 1 - lookback
            or (e.break_idx is not None and e.break_idx >= n - 1 - lookback)
        ]
        if not recent:
            for i in (1, 2, 3, 4, 5):
                rules.append(_rule("R-%s-%02d" % (prefix, i), "not_applicable",
                                   "近%d根内无该结构" % lookback))
            continue
        ev = max(recent, key=lambda e: e.second_conf_idx)
        top = kind == "double_top"
        diff_atr = abs(ev.second_price - ev.first_price) / atr[ev.second_idx] if atr[ev.second_idx] > 0 else 0.0
        # R-01 structure
        rules.append(_rule(
            "R-%s-01" % prefix, "satisfied",
            "两%s %s=%.4f / %s=%.4f（差 %.2f×ATR ≤ %.1f）；颈线 %s=%.4f" % (
                "高点" if top else "低点", _k(ev.first_idx, n), ev.first_price,
                _k(ev.second_idx, n), ev.second_price, diff_atr, tol_atr,
                _k(ev.neckline_idx, n), ev.neckline),
            {"first_idx": ev.first_idx, "second_idx": ev.second_idx,
             "first_price": ev.first_price, "second_price": ev.second_price,
             "diff_atr": round(float(diff_atr), 3), "neckline_idx": ev.neckline_idx,
             "neckline": ev.neckline},
        ))
        # R-02 neckline confirmation
        if ev.break_idx is not None:
            rules.append(_rule(
                "R-%s-02" % prefix, "satisfied",
                "收盘%s颈线 %.4f @ %s（收盘 %.4f）" % (
                    "跌破" if top else "升破", ev.neckline, _k(ev.break_idx, n), c[ev.break_idx]),
                {"break_idx": ev.break_idx, "break_close": float(c[ev.break_idx])},
            ))
        elif ev.invalidated:
            rules.append(_rule(
                "R-%s-02" % prefix, "violated",
                "先收盘突破第二%s %.4f，未等颈线确认即失效" % (
                    "高点" if top else "低点", ev.second_price),
                {"invalidated": True},
            ))
        else:
            rules.append(_rule(
                "R-%s-02" % prefix, "pending",
                "结构在，待收盘%s颈线 %.4f" % ("跌破" if top else "升破", ev.neckline),
                {"neckline": ev.neckline},
            ))
        # R-03 invalidation
        if ev.invalidated:
            rules.append(_rule(
                "R-%s-03" % prefix, "violated",
                "收盘突破第二%s %.4f → 形态失效，取消监测" % (
                    "高点" if top else "低点", ev.second_price),
                {"invalidated": True, "second_price": ev.second_price},
            ))
        else:
            rules.append(_rule(
                "R-%s-03" % prefix, "satisfied",
                "未失效；失效条件 = 收盘%s %.4f" % (
                    "站上" if top else "跌破", ev.second_price),
                {"second_price": ev.second_price},
            ))
        # R-04 measured move
        dist_atr = abs(ev.target - c[-1]) / atr[-1] if atr[-1] > 0 else 0.0
        rules.append(_rule(
            "R-%s-04" % prefix, "satisfied",
            "高度 %.4f → 目标 %.4f（距现价 %.2f×ATR）" % (ev.height, ev.target, dist_atr),
            {"height": ev.height, "target": ev.target, "dist_atr": round(float(dist_atr), 3)},
        ))
        # R-05 context
        trend = int(always_in[ev.second_conf_idx]) if always_in is not None else 0
        rules.append(_ctx_rule("R-%s-05" % prefix, kind, trend, n, ev))
    return rules


def _breakout_rule(h, l, c, atr, lookback: int):
    n = len(c)
    bt = detect_breakout_tests(h, l, c, lookback=20, atr=atr, tol_atr=0.15, max_bars=10)
    recent = [x for x in bt if x.breakout_idx >= n - 1 - lookback]
    if not recent:
        return _rule("R-BT-01", "not_applicable", "近%d根内无收盘突破前20根极值" % lookback)
    x = max(recent, key=lambda b: b.breakout_idx)
    side = "向上" if x.direction > 0 else "向下"
    if x.test_idx is not None:
        cont = "随后延续" if x.retest_then_continue else "随后未延续"
        return _rule(
            "R-BT-01", "satisfied",
            "%s收盘突破 %s 前20根极值 %.4f；%s 回测突破位（%d 根后）；%s" % (
                side, _k(x.breakout_idx, n), x.level, _k(x.test_idx, n),
                x.bars_to_test or 0, cont),
            {"direction": x.direction, "breakout_idx": x.breakout_idx, "level": x.level,
             "test_idx": x.test_idx, "bars_to_test": x.bars_to_test,
             "retest_then_continue": x.retest_then_continue},
        )
    return _rule(
        "R-BT-01", "pending",
        "%s收盘突破 %s 前20根极值 %.4f；10 根内尚未回测突破位" % (
            side, _k(x.breakout_idx, n), x.level),
        {"direction": x.direction, "breakout_idx": x.breakout_idx, "level": x.level},
    )


def _wedge_rule(h, l, c, swing_n: int, lookback: int):
    n = len(c)
    out = wedge_triangle_proxy(h, l, c, swing_n=swing_n)
    if not out or out[0]["last_idx"] < n - 1 - lookback:
        return _rule("R-WG-01", "not_applicable",
                     "最近三个摆动高低点未形成同向推进+收敛（或超出回看窗口）")
    p = out[0]
    return _rule(
        "R-WG-01", "satisfied",
        "代理判定为 %s（高点斜率 %.3f / 低点斜率 %.3f，共 %d 高 %d 低）；仅结构提示，需等突破与跟随确认" % (
            p["kind"], p["high_slope"], p["low_slope"], p["n_highs"], p["n_lows"]),
        {"kind": p["kind"], "high_slope": round(float(p["high_slope"]), 4),
         "low_slope": round(float(p["low_slope"]), 4)},
    )


def evaluate_pattern_rules(
    high,
    low,
    close,
    *,
    atr=None,
    swing_n: int = 3,
    tol_atr: float = 0.5,
    lookback: int = 60,
    max_wait: int = 40,
    always_in=None,
):
    """Evaluate all pattern rules and return an ordered list of PatternRule."""
    h = np.asarray(high, float)
    l = np.asarray(low, float)
    c = np.asarray(close, float)
    if atr is None:
        atr = _wilder_atr(h, l, c, 14)
    rules = _double_rules(h, l, c, atr, swing_n=swing_n, tol_atr=tol_atr,
                          lookback=lookback, max_wait=max_wait, always_in=always_in)
    rules.append(_breakout_rule(h, l, c, atr, lookback))
    rules.append(_wedge_rule(h, l, c, swing_n, lookback))
    return rules


def render_pattern_rules(rules) -> str:
    """Render the rule ledger as prompt text (one line per rule)."""
    lines = ["### 形态规则判定（规则编号可对照 docs/rule_registry.md；括号内为状态码）"]
    for r in rules:
        lines.append("- %s %s：**%s**（%s）— %s" % (
            r.id, r.name, STATUS_ZH.get(r.status, r.status), r.status, r.detail))
    lines.append("- 口径：satisfied=条件成立；violated=曾成立但已失效；pending=结构在、待确认；not_applicable=窗口内无该结构。"
                 "形态规则只作结构提示，不改变 direction 门控与 §10.3 交易者方程。")
    return "\n".join(lines)
