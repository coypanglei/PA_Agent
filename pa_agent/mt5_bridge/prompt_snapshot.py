"""Read-only MT5 PA orders/plans for Stage 2 prompt context."""
from __future__ import annotations

import logging
from typing import Any

from pa_agent.mt5_bridge.ipc_lock import Mt5IpcLockTimeout, mt5_ipc_lock
from pa_agent.mt5_bridge.plans_store import LEG_COMMENT_SINGLE, list_plans
from pa_agent.mt5_bridge.session import Mt5Session

logger = logging.getLogger(__name__)


def snapshot_pa_broker_state(settings: Any) -> dict[str, Any]:
    """Best-effort snapshot; never raises (analysis must continue if MT5 busy)."""
    empty: dict[str, Any] = {
        "available": False,
        "reason": "",
        "symbol": "",
        "pending_orders": [],
        "open_plans": [],
    }
    if settings is None or not getattr(settings, "enabled", False):
        empty["reason"] = "mt5_execution.disabled"
        return empty

    symbol = str(getattr(settings, "symbol", "XAUUSD") or "XAUUSD")
    magic = int(getattr(settings, "magic_number", 20260410))
    empty["symbol"] = symbol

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
                    if int(o.magic) != magic:
                        continue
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
                        }
                    )
                plans = []
                for p in list_plans():
                    plans.append(
                        {
                            "plan_id": p.plan_id,
                            "is_buy": p.is_buy,
                            "entry": p.entry,
                            "stop": p.stop,
                            "tp1": p.tp1,
                            "ticket_a": p.ticket_a,
                            "mode": p.plan_mode,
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
                "- **做多限价**：若你的 `entry_price` **≥ ask**（现价已穿/贴穿入场），**禁止**仍输出原价 `order_type=限价单`。",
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
                "当前 **无** PA 魔法号下的未成交挂单，也无 `open_plans` 跟踪文件。",
                "`decision.pa_pending_action` 填 **null**。",
                "",
            ]
        )
        return "\n".join(lines)

    if pending:
        lines.append("### 未成交挂单（经纪商）")
        from pa_agent.util.trade_metrics import is_live_limit_entry_crossed

        for o in pending:
            cmt = o.get("comment") or ""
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
                f"- ticket={o.get('ticket')} vol={o.get('volume')} "
                f"price={o.get('price')} sl={o.get('sl')} tp={o.get('tp')} "
                f"comment={cmt!r}{tag}{cross_hint}"
            )
        lines.append("")

    if plans:
        lines.append("### 程序跟踪中的 open plan")
        for p in plans:
            side = "做多" if p.get("is_buy") else "做空"
            lines.append(
                f"- plan_id={p.get('plan_id')} {side} entry={p.get('entry')} "
                f"stop={p.get('stop')} tp1={p.get('tp1')} ticket_a={p.get('ticket_a')}"
            )
        lines.append("")

    lines.extend(
        [
            "### `decision.pa_pending_action`（与 `order_type` 配合，程序执行）",
            "",
            "- 当你输出 **`order_type=不下单`** 且上方存在 PA 挂单/plan 时，**必须**填写：",
            '  - **`"keep"`**：方案仍有效，继续等待触价（默认语义；与「方案连续性」未失效一致）。',
            '  - **`"cancel"`**：方案已失效或你明确放弃（须在 `reasoning` 首句说明撤单依据，'
            "如 K1 收盘突破 invalidation、结构破坏、或与 §2.4/direction 冲突）。",
            "- 当你输出 **新的可交易单**（限价/突破/市价）时：`pa_pending_action` 填 **null**"
            "（程序可在新单前按配置撤销旧挂单）。",
            "- 当 **无** 上方挂单/plan 且 `order_type=不下单` 时：填 **null**。",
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
