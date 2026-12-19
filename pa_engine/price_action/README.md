# Independent price action research engine

This package uses only Python's standard library, NumPy and pandas. It has no LLM, no settings loading, no legacy strategy imports and no live or scheduler integration. It is a deliberately small causal interpretation of PA concepts. Existing video notes have known text/image alignment errors that remain uncorrected. This implementation does not claim full or faithful video reproduction.

## Public API

    from pa_engine.price_action import run, PAConfig, StrategyConfig, ExecutionConfig
    config = PAConfig(
        strategy=StrategyConfig(enabled_setups=('second_entry',)),
        execution=ExecutionConfig(risk_fraction=0.01, spread=0.0001),
    )
    result = run(frame, config, close_at_end=False)

Input must have a unique, strictly increasing DatetimeIndex and finite lowercase open/high/low/close bid prices. Optional spread is a nonnegative price-unit column overriding ExecutionConfig.spread. Convert broker points to price units in the data adapter before calling. Extra columns are ignored. Caller supplies closed bars only. The index timezone determines trading-day boundaries.

PAResult contains trades, signals, states, features, journal DataFrames and summary. Column schemas are exported as constants in types.py. Journal columns are bar, time, setup, event, evidence, rule_ids. Summary reports realized final_equity, realized_pnl, closed_trades, open_position, pending_order and close_at_end. Unrealized positions remain visible in open_position. Evidence is a dict and rule_ids is a tuple, suitable for explicit JSON conversion before CSV export.

## Features and background

ATR14 uses an exponentially weighted Wilder alpha initialized from the first true range, with 14-bar warmup. EMA20 uses adjust=False and a 20-bar warmup. Body and close position divide by candle range. Overlap is adjacent-bar intersection/union, followed by a trailing mean. Efficiency is absolute net close change divided by total close travel. Previous range boundaries strictly exclude the current bar. Flat candles cannot become ready signal bars.

Background retains confirmed breakout, narrow_channel, broad_channel, range or transition states. Confirmation hysteresis, a stable original breakout level and finite breakout memory prevent isolated classifications from replacing context immediately. Evidence records efficiency, overlap, EMA slope and follow bar. Thresholds live in immutable dataclasses.

## Setup semantics

- breakout_pullback requires a strong close outside the previous range, a later directional follow bar, then a still-later strong retest near the saved boundary. A close through its invalidation tolerance cancels the setup before or after follow confirmation. Same-direction new extremes retain the saved anchor.
- second_entry is a simplified causal OHLC proxy for two attempts. It requires a countertrend pullback, a directional candle breaking the previous candle's extreme, a later countertrend leg with minimum ATR displacement, then a later strong directional second attempt. The machine resets after emitting once. A context change, timeout or original range structural invalidation cancels it. This is not an exact H1/H2 interpretation from the video.
- range_rejection requires a retained range context, an actual boundary breach, and a strong close back inside near the same range edge.

Each setup can be disabled independently with enabled_setups. Range targets use the previous range midpoint or opposite side. Trend/channel targets use structural entry-stop distance with context-specific R multiples. A breakout_pullback signal is an explicit `entry_kind='retest_stop'` with `target_basis='structure_R'`; the measured prior-range move is retained only as `measured_move_reference` in evidence and is not used as a substitute reason for the retest. `second_entry` signals are `entry_kind='pullback_stop'` with `target_basis='structure_R'`. Both strategy and execution reject insufficient reward/risk. No TP1, automatic breakeven or MTR is implemented.

## Execution assumptions

One pending order or one position is allowed. A close-generated stop order is first eligible on the next bar and expires after order_lifetime_bars eligible bars. Signals retain lifecycle status and rejection reasons. No end-of-data liquidation occurs by default. close_at_end=True explicitly adds end_of_data exits that must be excluded from prefix comparisons.

Long buys use bid trigger plus spread and adverse slippage, exits use bid minus adverse slippage. Short sells use bid minus adverse slippage. Structural short stop/target bid levels are converted once at signal time to ask levels by adding that signal's spread. Short exits and triggers use current ask = bid + current spread, plus adverse slippage. This is a fixed ask-level interpretation, and variable spread can cause earlier short stops. Commission is charged per unit on each side. Per-bar spread is assumed constant within the bar.

Cash risk uses fixed risk_cash when provided, otherwise current realized equity times risk_fraction for compounding. Size is floored to unit_step and capped by max_units. Initial planned risk includes entry and stop slippage, spread and both commissions. R is net_pnl divided by the original size times this planned per-unit risk, never a moved stop. Before submission, planned risk and size are checked against the budget. By default fill_risk_policy='resting_stop' models a resting stop as binding once triggered. An unfavorable gap or increased spread fills at the adverse opening quote with original size and original R denominator, so realized risk can exceed budget and losses can exceed 1R. A gap beyond the target receives a conservative immediate target-level exit with entry_gap_beyond_target unless the same bar also hits the protective stop. The optional fill_risk_policy='research_strict' rejects excess-risk fills with EX.FILL_RISK_OR_TARGET. That option is a non-broker-realistic research filter and may selectively exclude adverse markets. It must be reported separately.

Existing positions use stop-before-target when both are touched. Stop gaps execute at the worse open quote. Favorable target gaps receive only the resting target. On an entry bar the pre-existing stop order may fill and its protective stop may also be charged conservatively. Favorable target fills are deferred to the following bar because OHLC cannot establish path ordering. Entry-bar stops execute at the structural stop plus adverse slippage, without using a pre-entry opening quote. This pessimistic convention can overstate same-bar stop frequency.

Max holding counts bars from entry and exits at a later opening quote. Daily loss protection uses realized equity and closed-bar marked equity, latches the day, cancels pending entries and schedules existing position liquidation for the next open. Gaps can exceed daily limits and planned R. Optional opposite strong-bar exits and structure trailing stops are computed at close and effective only next bar. Current-bar ATR never influences an intrabar fill or exit.

## Validation and scope

Run the isolated test with Python -I followed by the path to selftest.py. Isolation avoids a directly executed types.py sibling shadowing the standard-library types module. The selftest bypasses parent package imports and repository conftest. It checks prefix consistency of features, states, decision fields, completed trades and journal, import allowlisting, parameter validation and empty frames. Signal lifecycle status naturally changes after future fills and must be compared at the same observation cutoff.

This is a research simulator. It does not model ticks, partial fills, liquidity, swaps, funding, margin, contract rounding beyond unit_step, sessions, holidays, multi-symbol portfolios, corporate actions or exchange-specific commissions. No dependency is installed and no secrets are read.
## Timestamp and pending-order validity contract

The index and exported time/entry_time/exit_time fields are bar labels. For broker data labeled by bar open, signal.time is the opening label of the bar whose CLOSE produced the signal. It does not mean the signal was known at that opening instant. Intrabar fills likewise identify their containing bar, not an exact tick time. Decisions become available only after the entire signal bar has closed, and orders become eligible at the next observed bar. The engine does not infer calendar bar duration or synthesize available_at from index frequency because missing sessions and irregular bars make that unsafe. A caller requiring wall-clock available_at must provide the actual bar-end schedule externally.

If an eligible pending order does not fill on a bar and that bar breaches the original bid structural stop, the close cancels the order with EX.STRUCTURE_INVALIDATED before the next bar. Both long and short invalidation compare bid OHLC against the original bid stop. If entry and stop are both touched on the same bar, the existing conservative fill-and-stop convention still applies. For new signals carrying premise metadata, each unfilled close also rechecks the original reason: a close through the saved breakout level cancels with EX.PREMISE_BREAK_LEVEL_FAILED, and a close through the saved pullback/anchor cancels with EX.PREMISE_ANCHOR_FAILED before waiting for expiry. Older signals without premise metadata keep the original lifecycle (expiry, structural-stop breach, risk checks and daily protection). Order expiry, structural invalidation, risk checks and daily protection still govern its lifetime.
