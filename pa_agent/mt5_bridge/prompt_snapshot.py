"""Read-only MT5 PA orders/plans for Stage 2 prompt context."""
from __future__ import annotations

import logging
from typing import Any

from pa_agent.mt5_bridge.ipc_lock import Mt5IpcLockTimeout, mt5_ipc_lock
from pa_agent.mt5_bridge.magic_registry import all_pa_magic_numbers, magic_to_lane_label
from pa_agent.mt5_bridge.plans_store import LEG_COMMENT_SINGLE, list_plans
from pa_agent.mt5_bridge.session import Mt5Session

logger = logging.getLogger(__name__)


def _load_root_settings() -> Any | None:
    try:
        from pa_agent.config.paths import SETTINGS_JSON_PATH
        from pa_agent.config.settings import load_settings

        return load_settings(SETTINGS_JSON_PATH)
    except Exception:  # noqa: BLE001
        return None


def snapshot_pa_broker_state(settings: Any) -> dict[str, Any]:
    """Best-effort snapshot; never raises (analysis must continue if MT5 busy)."""
    empty: dict[str, Any] = {
        "available": False,
        "reason": "",
        "symbol": "",
        "pending_orders": [],
        "open_plans": [],
        "magic_numbers": [],
    }
    if settings is None or not getattr(settings, "enabled", False):
        empty["reason"] = "mt5_execution.disabled"
        return empty

    symbol = str(getattr(settings, "symbol", "XAUUSD") or "XAUUSD")
    root = _load_root_settings()
    magics = all_pa_magic_numbers(root) if root else [int(getattr(settings, "magic_number", 20260410))]
    magic_set = set(int(m) for m in magics)
    empty["symbol"] = symbol
    empty["magic_numbers"] = magics

    try:
        with mt5_ipc_lock(timeout_s=8.0):
            sess = Mt5Session(terminal_path=getattr(settings, "terminal_path", ""))
            sess.connect()
            try:
                import MetaTrader5 as mt5  # type: ignore[import]

                tick = mt5.symbol_info_tick(symbol)
                bid = float(tick.bid) if tick else None
                ask = float(tick.ask) if tick else None
                pending: list[dict[str, Any]] = []
                for o in mt5.orders_get(symbol=symbol) or ():
                    om = int(o.magic)
                    if om not in magic_set:
                        continue
                    lane = magic_to_lane_label(root, om) if root else f"M{om}"
                    pending.append(
                        {
                            "ticket": int(o.ticket),
                            "type": str(o.type),
                            "volume": float(o.volume_current),
                            "price": float(o.price_open),
                            "sl": float(o.sl) if o.sl else None,
                            "tp": float(o.tp) if o.tp else None,
                            "comment": str(o.comment or ""),
                            "time_setup": int(o.time_setup),
                            "magic": om,
                            "lane_label": lane,
                        }
                    )
                plans = []
                for p in list_plans():
                    if (p.symbol or "").strip() != symbol:
                        continue
                    lane = p.lane_label or (
                        magic_to_lane_label(root, p.magic) if root else f"M{p.magic}"
                    )
                    plans.append(
                        {
                            "plan_id": p.plan_id,
                            "is_buy": p.is_buy,
                            "entry": p.entry,
                            "stop": p.stop,
                            "tp1": p.tp1,
                            "ticket_a": p.ticket_a,
                            "mode": p.plan_mode,
                            "magic": p.magic,
                            "lane_id": p.lane_id,
                            "lane_label": lane,
                        }
                    )
                return {
                    "available": True,
                    "reason": "",
                    "symbol": symbol,
                    "bid": bid,
                    "ask": ask,
                    "pending_orders": pending,
                    "open_plans": plans,
                    "magic_numbers": magics,
                }
            finally:
                sess.disconnect()
    except Mt5IpcLockTimeout:
        empty["reason"] = "mt5_ipc_busy"
        logger.debug("MT5 prompt snapshot skipped: IPC lock busy")
    except Exception as exc:  # noqa: BLE001
        empty["reason"] = str(exc)
        logger.debug("MT5 prompt snapshot failed: %s", exc)
    return empty


def render_mt5_broker_state_prompt_block(snapshot: dict[str, Any]) -> str:
    """Stage 2 user block: live broker state + pa_pending_action rules."""
    lines = [
        "## MT5 执行状态（程序快照，阶段二须结合「方案连续性」块裁决）",
        "",
    ]
    magics = snapshot.get("magic_numbers") or []
    if magics:
        lines.append(
            f"PA 分 lane 管理：正式 + 影子各用独立 magic（serve 对 **全部** open_plans 做 TP1/移损）；"
            f"当前 magic 列表：{', '.join(str(m) for m in magics)}。"
        )
        lines.append("")
    if not snapshot.get("available"):
        reason = snapshot.get("reason") or "unknown"
        lines.extend(
            [
                f"本轮未能读取 MT5（{reason}）。若你仍输出 `order_type=不下单`，"
                "`decision.pa_pending_action` 填 **null**；程序默认**不**因本根「不下单」撤挂单。",
                "",
            ]
        )
        return "\n".join(lines)

    sym = snapshot.get("symbol") or "XAUUSD"
    bid = snapshot.get("bid")
    ask = snapshot.get("ask")
    if bid is not None and ask is not None:
        lines.append(f"品种 **{sym}** 现价：bid={bid} ask={ask}")
        lines.extend(
            [
                "",
                "### 限价 vs 现价（穿价改市价）",
                "",
                "- **做多限价**：若你的 `entry_price` **≥ ask**（现价已穿/贴穿入场），**禁止**仍输出原价 `order_type=限价单」。",
                "  结构仍有效且允许追入 → **`order_type=市价单`**，`limit_price_crossed=true`，",
                "  `entry_price` 填 **ask** 供 §10.3 计算；`reasoning` 首句写明「限价已穿改市价」。",
                "  结构失效或禁止追价 → **`order_type=不下单`**。",
                "- **做空限价**：若 `entry_price` **≤ bid**，同上：显式 **市价单** + `limit_price_crossed=true`，或 **不下单**。",
                "- **计划型挂单**（entry 仍在正确一侧：做多 entry<ask、做空 entry>bid）：继续 **限价单**；",
                "  K1 影线扫过 entry **不算**穿价。",
                "",
            ]
        )
    else:
        lines.append(f"品种 **{sym}**（tick 不可用）")
        lines.append("")

    pending = snapshot.get("pending_orders") or []
    plans = snapshot.get("open_plans") or []

    if not pending and not plans:
        lines.extend(
            [
                "当前 **无** PA 各 lane 下的未成交挂单，也无 `open_plans` 跟踪文件。",
                "`decision.pa_pending_action` 填 **null**。",
                "",
            ]
        )
        return "\n".join(lines)

    if pending:
        lines.append("### 未成交挂单（经纪商，按 lane / magic）")
        from pa_agent.util.trade_metrics import is_live_limit_entry_crossed

        for o in pending:
            cmt = o.get("comment") or ""
            lane = o.get("lane_label") or f"M{o.get('magic')}"
            tag = "（PA 管理）" if str(cmt).startswith(LEG_COMMENT_SINGLE) or cmt.startswith("PA-") else ""
            cross_hint = ""
            if bid is not None and ask is not None:
                px = o.get("price")
                otype = str(o.get("type") or "")
                direction = "做多" if "BUY" in otype.upper() else "做空"
                try:
                    entry_f = float(px)
                    if is_live_limit_entry_crossed(
                        entry=entry_f,
                        direction=direction,
                        bid=float(bid),
                        ask=float(ask),
                        tick=0.01,
                    ):
                        cross_hint = " 【现价已穿此挂单价→若仍要做同方向须市价或改价】"
                except (TypeError, ValueError):
                    pass
            lines.append(
                f"- [{lane}] ticket={o.get('ticket')} vol={o.get('volume')} "
                f"price={o.get('price')} sl={o.get('sl')} tp={o.get('tp')} "
                f"comment={cmt!r}{tag}{cross_hint}"
            )
        lines.append("")

    if plans:
        lines.append("### 程序跟踪中的 open plan（serve 对全部 plan 做 TP1/移损）")
        for p in plans:
            lane = p.get("lane_label") or p.get("lane_id") or f"M{p.get('magic')}"
            side = "做多" if p.get("is_buy") else "做空"
            lines.append(
                f"- [{lane}] plan_id={p.get('plan_id')} {side} entry={p.get('entry')} "
                f"stop={p.get('stop')} tp1={p.get('tp1')} ticket_a={p.get('ticket_a')} "
                f"magic={p.get('magic')}"
            )
        lines.append("")

    lines.extend(
        [
            "### `decision.pa_pending_action`（正式 lane；影子 lane 挂单独立）",
            "",
            "- **正式 lane**：当你输出 **`order_type=不下单`** 且要撤**正式**挂单时 → `cancel`；保留 → `keep`。",
            "- **影子 lane**（其它 magic）不由本字段撤单；serve 仍对每个 open_plan 自动跟单。",
            "- 当你输出 **新的可交易单**（限价/突破/市价）时：`pa_pending_action` 填 **null**。",
            "- 当 **无** 挂单/plan 且 `order_type=不下单` 时：填 **null**。",
            "",
            "**禁止**在未读上方快照、未给出 `keep`/`cancel` 理由时，假设程序会自动撤单。",
        ]
    )
    return "\n".join(lines)


def normalize_pa_pending_action(raw: object) -> str:
    """Return ``keep``, ``cancel``, or empty string."""
    if raw is None:
        return ""
    s = str(raw).strip().lower()
    if s in ("keep", "保留", "keep_pending", "维持", "继续等待"):
        return "keep"
    if s in ("cancel", "撤销", "cancel_pending", "撤单", "取消挂单"):
        return "cancel"
    return ""