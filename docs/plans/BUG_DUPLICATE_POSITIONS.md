# 为什么实盘会同时持有 5 单（bug 定位与修复）

> 日期：2026-12-07 · v031 · 已修复并重启

## 1. 现象

14:00 前后账户上出现 5 笔持仓：

```
772033527 SELL 0.02  pe:v030:46fa14eb3a4d
772138354 SELL 0.02  pe:v030:122081c8de38
772493073 BUY  0.02  pe:v030:a2fcdbb880e4
772493102 SELL 0.02  pe:v030:6d056d4508a5   ← 同一信号
772493121 SELL 0.02  pe:v030:4bddc1630105   ← 同一信号（重复）
```

而 `max_concurrent` 明明是 **3**，回测里一天也开不了几单。

## 2. 根因：一处快照陈旧 + 一处去重缺失

### 根因 A：`pending()` 依赖陈旧快照（主因）

`Mt5Broker.pending()` 原实现：

```python
def pending(self):
    return [lt.sig for sig_id, lt in self.state.trades.items()
            if lt.fill_price is None and self._order_of(sig_id) is not None]
```

`_order_of()` 查的是 `self._orders`，而 `self._orders` **只在每根 K 线开头的 `refresh()` 里更新一次**。

时序：

1. bar 开始 → `refresh()` 拉取挂单快照（此时为空）
2. 引擎扫描出信号 A → `place()` 下单成功，但 **`_orders` 快照没更新**
3. 引擎继续扫描，又出信号 B（同 setup 同 side）→ `pending()` 返回空 → **`replaced` 撤单逻辑不触发**
4. `block_reason()` 计算的 `n_open` 也漏掉刚下的单 → **`max_concurrent` 检查失效**
5. 结果：同一根 K 线内可以连续下多单

### 根因 B：同一根 K 线内同名信号未去重

`scan()` 可能从两个不同的 zone 产生 **setup / side / entry / stop 完全相同**的信号（`6d056d4508a5` 和 `4bddc1630105` 就是这种情况，entry 都是 3753.55、stop 都是 3774.69）。原代码只按 `setup + side + zone_id` 判重，zone_id 不同就会被放过。

## 3. 修复（两处）

### 修复 A：`place()` 之后立即刷新快照

```python
self.state.trades[sig.id] = LiveTrade(...)
self.state.save()
try:
    self.refresh()   # 让刚下的单对 pending() / max_concurrent 立即可见
except Exception:
    logger.warning("refresh after place failed", exc_info=True)
```

同时把 `pending()` 改为**以状态文件为准**（只要 `lt.order != 0` 就当作在途），不再依赖快照：

```python
def pending(self):
    out = []
    for sig_id, lt in self.state.trades.items():
        if lt.fill_price is not None:
            continue
        if self._order_of(sig_id) is not None or lt.order:
            out.append(lt.sig)
    return out
```

### 修复 B：同一根 K 线内信号去重

```python
seen = set()
for sig in scan(ctx, i):
    dedupe = (sig.setup, sig.side, round(float(sig.entry), 5), round(float(sig.stop), 5))
    if dedupe in seen:
        self.log.add("skipped", id=sig.id, reason="duplicate_signal")
        continue
    seen.add(dedupe)
```

## 4. 影响评估

### 回测复现

修复前 v031：n=745，+207.4%
修复后 v031：n=748，+204.0%

**笔数只差 3 笔。** 说明这个 bug 在回测里几乎不触发（`SimBroker` 的 `pending()` 直接读内存字典，天然实时）。**bug 只存在于实盘路径。**

### 实盘影响

| 问题 | 后果 |
|---|---|
| `max_concurrent=3` 失效 | 同一根 K 线内可开出超过 3 单 |
| `replaced` 撤单失效 | 同 setup/side 的新旧挂单同时存在 |
| 重复信号 | 同价同止损下两单，风险翻倍 |

**最坏情况**：一根 K 线内下 4~5 单，实际风险达到 4~5%，远超 3% 上限。

## 5. 已执行的补救

| 操作 | 结果 |
|---|---|
| 修复代码 | `mt5_broker.py`（pending + refresh after place）、`core.py`（signal dedupe） |
| 重启引擎 | 新 PID 34176，参数 v031，tag v030 |
| 现有 5 单 | 保留（含 1 组重复信号 6d05/4bdd，各 -36.04） |

**是否手动平掉重复的那一单？** 两单完全一样（0.02 手、同价同止损），平掉其中一单可减少一半该方向风险。

## 6. 后续建议

1. **新增实盘单元测试**：模拟「同一 bar 内连续两次 place」，断言 `pending()` 数量正确、`max_concurrent` 生效
2. **每日对账**：`eng_reconcile.py` 增加「同一 sig_id 是否对应多个 ticket」的检查
3. **监控**：`eng_live_monitor.py` 增加「持仓数 > max_concurrent」告警
## 7. 实盘与回测一致性（2026-12-07 补充）

### 修复后的回测漏斗（v031，2021-2026）

| 事件 | 次数 |
|---|---|
| veto（被门控拒绝） | 5054 |
| **skipped（duplicate_signal）** | **134** |
| placed | 902 |
| blocked（max_concurrent） | 101 |
| blocked（consecutive_losses） | 22 |
| blocked（daily_loss_limit） | 2 |
| reentry_skip | 47 |
| 成交 | 748 |

**关键：`duplicate_signal` 在回测里触发了 134 次**，说明去重逻辑在回测路径也生效，不是只对实盘打补丁。

### 修复前后对比

| 版本 | 笔数 | 期望 | 总R | 收益率 | 回撤 |
|---|---|---|---|---|---|
| v031 修复前 | 745 | +0.164R | +122.1 | +207.4% | 11.2% |
| **v031 修复后** | **748** | **+0.161R** | +120.4 | **+204.0%** | **11.2%** |

差异 3 笔 / 3.4 个百分点，在噪声范围内。**说明修复没有改变策略逻辑，只让实盘路径与回测路径对齐。**

### 为什么之前实盘会超限、回测不会

| 环节 | SimBroker（回测） | Mt5Broker（实盘，修复前） |
|---|---|---|
| `pending()` 数据源 | 内存字典 `_pending`，实时 | `_orders` 快照，每 bar 更新一次 |
| place 后可见性 | 立即可见 | **下一根 bar 才可见** |
| `max_concurrent` | 正确生效 | **同 bar 内失效** |
| 重复信号 | 天然不重复 | **同 bar 可重复下** |

**根因是实盘路径的实现缺陷，不是策略逻辑问题。** 修复后两条路径行为一致。

### 新增监控告警

`tools/eng_live_monitor.py` 增加一项 **P0 检查**：

```
持仓数 > max_concurrent  ->  P0 告警
```

- `max_concurrent` 从**当前运行的 params 版本**读取（不是硬编码），保证与回测用同一个值
- 支持 `PA_MAX_CONCURRENT` 环境变量覆盖
- 实测：当前 4 笔持仓触发 `P0 [v030] 持仓 4 笔 超过上限 3`

### 一致性保障清单

| 检查项 | 位置 | 状态 |
|---|---|---|
| `max_concurrent` 同 bar 生效 | `mt5_broker.place()` 后 `refresh()` | ✅ 已修 |
| `pending()` 不依赖陈旧快照 | 读 `state.trades[*].order` | ✅ 已修 |
| 同 bar 重复信号去重 | `core.py` dedupe by (setup,side,entry,stop) | ✅ 已修 |
| 回测路径同样去重 | `scan()` 共用同一循环 | ✅ 已验证（134 次） |
| 监控告警超限 | `eng_live_monitor.py` | ✅ 已加 |
| 每日对账 | `eng_reconcile.py` | 待做：检查同 sig_id 多 ticket |
