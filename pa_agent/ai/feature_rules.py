"""Rule-ledger rendering for the existing program features.

Each program feature is reported as a named rule with condition, status and the
evidence already computed by `market_features`.  This is the "explain by rules"
layer for features that were previously bare numbers.

Status vocabulary (same as pattern_rules):
  satisfied / violated / pending / not_applicable
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # avoid importing the Qt-dependent util chain at runtime
    from pa_agent.ai.market_features import SimpleMarketFeatures

STATUS_ZH = {
    "satisfied": "满足",
    "violated": "已失效",
    "pending": "待确认",
    "not_applicable": "不适用",
}

RULES: dict[str, dict[str, str]] = {
    "R-BW-01": {"name": "铁丝网/TTR 候选",
                "condition": "铁丝网分数 ≥ 0.6（重叠、十字星占比、区间宽度、ATR 综合）",
                "source": "E17 铁丝网 / 文件21"},
    "R-BO-01": {"name": "突破质量",
                "condition": "突破事件分层：wick_probe / close_breakout / failed / testing / surviving",
                "source": "E10-E14 突破 / 文件18"},
    "R-HL-01": {"name": "H/L 计数",
                "condition": "自最近确认摆动高/低点起，回撤腿内触发次数；新极值后清零",
                "source": "E19 牛旗熊旗 / 文件19"},
    "R-SP-01": {"name": "尖峰余波",
                "condition": "尖峰后走势：continued / pullback / origin_break_risk / sticky_reversal_risk",
                "source": "E18 尖峰和通道 / E12 假突破"},
    "R-RG-01": {"name": "区间位置",
                "condition": "收盘在近 40 根包络中的分位：下/中/上三分之一",
                "source": "E05-E09 支撑阻力与区间"},
    "R-MM-01": {"name": "等距目标可用性",
                "condition": "仅 surviving 突破时，区间高度 MM 可作为主要 TP2 依据",
                "source": "E13 等距目标 / 文件23"},
    "R-SC-01": {"name": "多尺度方向冲突",
                "condition": "近端 20 根净方向与背景 40–80 根净方向相反",
                "source": "E20 大周期看 / 市场诊断框架"},
}


@dataclass(frozen=True)
class FeatureRule:
    id: str
    name: str
    condition: str
    status: str
    detail: str
    source: str = ""
    evidence: tuple[tuple[str, object], ...] = ()

    def as_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "condition": self.condition,
            "status": self.status, "detail": self.detail, "source": self.source,
            "evidence": {k: v for k, v in self.evidence},
        }


def _rule(rid: str, status: str, detail: str, evidence: dict | None = None) -> FeatureRule:
    meta = RULES.get(rid, {})
    return FeatureRule(
        id=rid, name=meta.get("name", rid), condition=meta.get("condition", ""),
        status=status, detail=detail, source=meta.get("source", ""),
        evidence=tuple((k, v) for k, v in (evidence or {}).items()),
    )


def evaluate_feature_rules(f: "SimpleMarketFeatures") -> list[FeatureRule]:
    rules: list[FeatureRule] = []

    # R-BW-01 barbwire
    bw = bool(f.barbwire_candidate)
    rules.append(_rule(
        "R-BW-01", "satisfied" if bw else "not_applicable",
        "铁丝网分数 %.2f（阈值 0.6）%s" % (
            f.barbwire_score, "→ 候选铁丝网/TTR，默认不下单、忽略中部 H/L 与外包突破" if bw else "→ 未达阈值"),
        {"barbwire_score": round(float(f.barbwire_score), 3),
         "barbwire_candidate": bw,
         "overlap_mean_10": f.overlap_mean_10,
         "doji_inside_ratio_10": f.doji_inside_ratio_10},
    ))

    # R-BO-01 breakout quality
    q = f.breakout_quality
    qmap = {"surviving": "satisfied", "failed": "violated",
            "wick_probe": "pending", "close_breakout": "pending",
            "testing": "pending", "none": "not_applicable"}
    q_zh = {"none": "无突破事件", "wick_probe": "影线试探（多数失败）",
            "close_breakout": "收盘突破（待跟随确认）", "failed": "突破失败/收回",
            "testing": "突破测试中", "surviving": "存活突破（≥5 根仍在区间外）"}
    rules.append(_rule(
        "R-BO-01", qmap.get(q, "not_applicable"),
        "突破质量 = %s（%s）" % (q, q_zh.get(q, q)),
        {"breakout_quality": q, "breakout_attempt_type": f.breakout_attempt_type},
    ))

    # R-HL-01 H/L count
    hc = f.hl_count
    if hc.bull_leg_start_seq is None and hc.bear_leg_start_seq is None:
        rules.append(_rule("R-HL-01", "not_applicable",
                           "当前无活跃回撤腿（最近摆动高/低点已被突破或窗口内无确认枢轴）"))
    else:
        detail = []
        if hc.bull_leg_start_seq is not None:
            detail.append("多头自摆动高点 K%s 起触发 %d 次 H（候选 %s）" % (
                hc.bull_leg_start_seq, hc.bull_count, hc.bull_candidate.upper()))
        if hc.bear_leg_start_seq is not None:
            detail.append("空头自摆动低点 K%s 起触发 %d 次 L（候选 %s）" % (
                hc.bear_leg_start_seq, hc.bear_count, hc.bear_candidate.upper()))
        rules.append(_rule(
            "R-HL-01", "satisfied", "；".join(detail),
            {"bull_count": hc.bull_count, "bear_count": hc.bear_count,
             "bull_candidate": hc.bull_candidate, "bear_candidate": hc.bear_candidate,
             "bar_range": hc.bar_range},
        ))

    # R-SP-01 spike aftermath
    sp = f.spike_aftermath_hint
    spmap = {"continued": "satisfied", "pullback": "pending",
             "origin_break_risk": "pending", "sticky_reversal_risk": "violated",
             "none": "not_applicable"}
    sp_zh = {"none": "无典型尖峰余波", "continued": "尖峰仍在延续",
             "pullback": "尖峰后正常回撤（≠反转）",
             "origin_break_risk": "已威胁/刺破尖峰起点（观察是否粘性）",
             "sticky_reversal_risk": "尖峰起点失守且仍在错边（粘性反转风险）"}
    rules.append(_rule(
        "R-SP-01", spmap.get(sp, "not_applicable"),
        "尖峰余波 = %s（%s）" % (sp, sp_zh.get(sp, sp)),
        {"spike_aftermath_hint": sp},
    ))

    # R-RG-01 range position
    if f.price_position is None:
        rules.append(_rule("R-RG-01", "not_applicable", "数据不足，未计算区间包络"))
    else:
        zone_zh = {"upper_third": "上三分之一（偏阻力/上沿）",
                   "middle_third": "中部（区间中部风险高）",
                   "lower_third": "下三分之一（偏支撑/下沿）",
                   "unknown": "未知"}.get(f.zone, f.zone)
        rules.append(_rule(
            "R-RG-01", "satisfied",
            "收盘分位 %.2f → %s；区间宽度 %.2f×ATR" % (
                f.price_position, zone_zh, f.range_width_atr or 0.0),
            {"price_position": f.price_position, "zone": f.zone,
             "range_high": f.range_high, "range_low": f.range_low,
             "range_width_atr": f.range_width_atr},
        ))

    # R-MM-01 measured move usability
    mm_ok = bool(f.mm_as_tp_ok)
    rules.append(_rule(
        "R-MM-01", "satisfied" if mm_ok else "pending",
        "mm_as_tp_ok=%s（%s）；等距目标仅作结构参考，不作为方向性优势" % (
            mm_ok, "surviving 突破，可作主要 TP2" if mm_ok else "非 surviving，MM 只写 reasoning"),
        {"mm_as_tp_ok": mm_ok, "breakout_quality": f.breakout_quality,
         "measured_moves": len(f.measured_moves)},
    ))

    # R-SC-01 scale conflict
    rules.append(_rule(
        "R-SC-01", "satisfied" if f.scale_conflict else "not_applicable",
        "近端与背景净方向%s" % ("相反 → 压低 diagnosis_confidence，执行跟短窗"
                                if f.scale_conflict else "一致/数据不足"),
        {"scale_conflict": bool(f.scale_conflict)},
    ))
    return rules


def render_feature_rules(rules) -> str:
    lines = ["### 程序特征规则判定（规则编号对照 docs/rule_registry.md）"]
    for r in rules:
        lines.append("- %s %s：**%s**（%s）— %s" % (
            r.id, r.name, STATUS_ZH.get(r.status, r.status), r.status, r.detail))
    lines.append("- 口径：以上为程序客观判定；规则只解释结构，不构成下单依据，direction 门控与 §10.3 不变。")
    return "\n".join(lines)
