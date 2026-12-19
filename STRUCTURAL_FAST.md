# Structural fast qualification

## Scope and API

Independent research implementation in [structural_fast.py](pa_engine/price_action/structural_fast.py). Call annotate_structure_fast(frame, config=None). StructuralConfig and COLUMNS are imported directly from [structural.py](pa_engine/price_action/structural.py), avoiding duplicate config classes. Existing structural source, thresholds, event expressions, identifiers and production defaults are unchanged by this work. Only this document, the fast module and [test_structural_fast.py](research/pa_rebuild_v2/test_structural_fast.py) were created by the structural-speed agent.

The complete original 158-line implementation was read before copying its algorithm. Pandas input validation and ATR preparation were retained verbatim. Two complete-history pivot filters were replaced with latest_side lookups. The pivot list retains the latest three entries for protection, leg construction and snapshots. At MTR evaluation, latest_side only contains pivots confirmed on earlier bars because the pivot-confirmation block runs later on the current bar. Pivot bars strictly increase, so a latest-side pivot failing the post-break pivot_bar test implies all earlier same-side pivots also fail. This preserves the latest eligible reaction selected by the original scan.

OHLC access uses namedtuple records containing the original NumPy float64 scalars, and ATR uses its NumPy array with the original float conversion. Arithmetic expressions and event ordering remain unchanged. Snapshot dictionaries are still copied each bar. The used_protection set and gap lifecycle were left intact. Historical pivot lookup cost is constant per bar. Overall memory still scales with output size, and gap processing still depends on active gaps and configured lifetime. This is not a claim that arbitrary configurations have bounded total memory.

## Qualified validation

Status on 2026-12-18 is PASS for offline equivalence within the tested scope. This is finite empirical coverage plus the lookup invariants above, and does not constitute universal equivalence proof or trading approval. Untested production data, Python/pandas versions and configurations remain unqualified until checked. No 421k production run or performance measurement was performed here.

Environment used Python 3.12.14, NumPy 2.3.5 and pandas 3.0.1 from the bundled DSH runtime. Reproduce from the repository root with the bundled Python executable and arguments -B research/pa_rebuild_v2/test_structural_fast.py --benchmark.

Final qualification completed with exit code 0. All 7 unittest methods passed in 16.254 seconds. Each output comparison uses pandas.testing.assert_frame_equal(check_exact=True), retaining index, column and dtype checks, followed by recursive exact Python type and value checks on last_pivot, protected, active_gaps and events. Dictionary insertion order and tuple nesting are checked as well.

Coverage includes these cases.

- Random 10,000 bars for seeds 7, 19 and 42 under all three actual configurations below, totaling nine oracle/fast comparisons.
- Actual default StructuralConfig, actual ContextConfig default fast with reversal_atr=.8 and min_pivot_bars=1, and actual ContextConfig default slow with reversal_atr=2.5 and min_pivot_bars=3. Other fields retain original defaults.
- Original selftest_structural.main executed unchanged against both implementations, including MTR confirmation, invalidation, expiry, gap fill, mirror and causal stage constraints.
- All prefixes and all independently initialized suffixes of the original 33-bar fixture, altered future suffixes, reflected OHLC, flat/equal values, monotonic directions and repeated equal extremes.
- Every chart_cases.json fixture with synthetic OHLC under the three actual configurations plus the original sensitive fixture configuration.
- Fifteen additional configuration comparisons covering very small reversal and gap thresholds, one-bar lifetimes, one-bar MTR expiry and long pivot confirmation delay.
- Empty inputs, invalid OHLC/index/columns/config validation parity and independent snapshot dictionary identity.
- Actual 5,000 and 20,000 bar outputs for seed 97 under all three actual configurations, with the same exact frame and object comparisons after timing.

## Source identity

SHA256 values were computed from file bytes during both validation and benchmarking.

| Source | SHA256 |
|---|---|
| [Original structural.py](pa_engine/price_action/structural.py) | 1f0fec6fadc1b1cecee594b7f0d716b90ce93bcc550e97cdb42594418d0a283f |
| [Fast structural_fast.py](pa_engine/price_action/structural_fast.py) | 0b44cb411dcb2091ee08694b58c599f96b13765a35cd49a571d67cba3ec05266 |

## Benchmark

Single local measurements include annotation work only. Exact output verification runs after both timers. They are indicative measurements, not statistical estimates or a guaranteed 421k speedup.

| Bars | Config | Original seconds | Fast seconds | Speedup |
|---|---|---|---|---|
| 5,000 | default | 0.473250 | 0.050978 | 9.28x |
| 5,000 | fast | 0.570612 | 0.051350 | 11.11x |
| 5,000 | slow | 0.451888 | 0.047202 | 9.57x |
| 20,000 | default | 2.426413 | 0.208780 | 11.62x |
| 20,000 | fast | 3.018689 | 0.270979 | 11.14x |
| 20,000 | slow | 1.819611 | 0.221000 | 8.23x |

An earlier exploratory run also passed with more sensitive fast and different slow configurations. The table and qualified configuration claims above use the actual ContextConfig defaults from the final run.

## Preparation-only integration boundary

No harness patch or production switch is installed by these three files. A separately authorized research harness may temporarily replace only context.annotate_structure while preparing context and restore it in finally. It should record the exact original and fast source hashes above, executed equivalence commands and results, environment, and tested configuration parameters in its own output metadata. It should snapshot both sources and refuse a qualification claim if either source changes. It must not globally replace structural.annotate_structure or change production defaults. Source-hash matching establishes source identity and must be paired with the recorded equivalence evidence.

No return tuning, network, settings or live execution was performed.
