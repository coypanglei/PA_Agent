# 数据包：本机完整 XAUUSD 历史（用于对齐另一台电脑）

导出时间：2026-12-15 22:16

## 文件

| 文件 | 压缩后 | 解压后 | sha256（解压后） |
|---|---|---|---|
| XAUUSD_M15.parquet.gz | 9.2 MB | 13.0 MB | 98da3635... |
| XAUUSD_M1.parquet.gz | 100 MB | 151 MB | 52285c78... |
| MANIFEST.json | — | — | 完整校验清单 |

## 内容

```
M15: 421,701 根  2009-03-15 21:00 → 2026-12-10 08:15 UTC
M1 : 6,257,410 根  2009-03-15 21:00 → 2026-12-10 08:29 UTC
```

2009-03 → 2020-12 来自 HistData.com 年度 CSV，2021-01 → 2026-12 来自 MT5 券商导出。
重叠的 2,086,716 根逐根比对，close 差异 median 0.0 / max 0.0。

## 另一台电脑上怎么用

```bash
# 1. 解压到 data/history/
cd <PA_Agent>/data/history
gzip -d -c XAUUSD_M15.parquet.gz > XAUUSD_M15.parquet
gzip -d -c XAUUSD_M1.parquet.gz  > XAUUSD_M1.parquet

# 2. 核对 sha256（必须完全一致）
sha256sum XAUUSD_M15.parquet XAUUSD_M1.parquet
# XAUUSD_M15.parquet: 98da363519c07ba80bcaa5a1986cea86fb27bacf065a07a4d24adef26b1a7101
# XAUUSD_M1.parquet : 52285c782edb91bd3e9f7567b1d01b1ffbb4d2d1b23a910d55e15a0b72863919

# 3. 跑回测，第一行应显示
python tools/eng_backtest.py --params v059 --period 2009-01-01..2026-12-10 --equity 3975
# data XAUUSD M15: 421701 bars 2009-03-15 21:00 -> 2026-12-10 08:15 sha256=290a6deb34bb@421701
```

**sha256 对上了，数字就必然一致。** 对不上说明传输损坏，重传。

## 本机基准结果（点差 0.10）

| 版本 | 笔数 | 总R | 收益率 | 最大回撤 |
|---|---|---|---|---|
| v057 | 453 | 160.7 | +267.2% | 4.40% |
| v058 | 476 | 173.8 | +312.1% | 4.57% |
| v059 | 476 | 173.8 | +312.1% | 4.57% |

对方之前跑的 v057 +218.5% / v058 +225.1%，与上表差距来自数据范围不同，不是策略问题。
