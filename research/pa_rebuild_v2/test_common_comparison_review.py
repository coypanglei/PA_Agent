"""Independent, local unittest review. Run with Python -I, never pytest."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent / "_pydeps"), str(Path(__file__).resolve().parent)]

import unittest
import json
from decimal import Decimal
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS
import numpy as np
import pandas as pd

from common_candidates import (normalize_input_frame, extract_legacy_main_candidates,
    ledger_to_signals, execute_common_fixed, expiry_bar_for_timestamp, TERMINAL_EXTRACTION)
from pa_engine.price_action.config import PAConfig


def frame(n=8):
    ts = pd.Timestamp("2024-01-01", tz="UTC").value // 1_000_000 + np.arange(n)*900000
    return normalize_input_frame(pd.DataFrame(dict(ts=ts, open=100., high=101., low=99.,
        close=100., spread=20.)), source_spread_unit="points", point=.01, tf_ms=900000)


def candidate(f, i, **overrides):
    values = dict(id=f"source-{i}", setup="range_fade", side=1, entry_type="stop",
        entry=102., stop=98., tp1=106., tp_remote=110.,
        ts=int(f.ts.iloc[i])+900000, expires_ts=int(f.ts.iloc[i])+4*900000,
        zone_id="test-zone", meta={"regime":"range", "nested":{"values":[1]}})
    values.update(overrides)
    return NS(**values)


def extract(f, sources, filters=(), **kwargs):
    bars = NS(ts=f.ts.to_numpy(), spread=f.spread.to_numpy(), tf_ms=900000)
    params = NS(session=NS(tz_offset_hours=0, entry_start="00:00", entry_end="23:59",
        flat_at=None, skip_events=[]), setups=NS(max_stop_atr=20.))
    return extract_legacy_main_candidates(bars, NS(atr=np.ones(len(f))), params, list(filters),
        normalized_frame=f, warmup_bars=0, scan_fn=lambda ctx,i:sources.get(i,[]), **kwargs)


def config():
    cfg=PAConfig()
    return replace(cfg, execution=replace(cfg.execution, risk_cash=100., slippage=.0293189,
        spread=.20, max_holding_bars=40, exit_on_opposite_strong=False, trail_structure=False))


class AdapterReviewTests(unittest.TestCase):
    def test_utc_ms_roundtrip_with_pandas_datetime_resolutions(self):
        f=frame()
        for resolution in ("s", "ms", "us", "ns"):
            source=f.drop(columns="ts").copy()
            source.attrs={}
            source.index=source.index.as_unit(resolution).tz_convert("Asia/Shanghai")
            normalized=normalize_input_frame(source, source_spread_unit="price", point=.01, tf_ms=900000)
            self.assertEqual(normalized.ts.tolist(), f.ts.tolist())
            self.assertEqual(str(normalized.index.tz), "UTC")

    def test_raw_before_filtered_after_and_full_ledger_conservation(self):
        f=frame()
        original=candidate(f,0)
        class Mutate:
            def __call__(self,s,ctx,i):
                s.stop=97.
                s.meta["nested"]["values"].append(2)
        sources={0:[original,deepcopy(original),candidate(f,0,id="limit",entry_type="limit",entry=103.)]}
        ledger,filtered=extract(f,sources,[Mutate()])
        raw=ledger_to_signals(ledger,group="raw")
        self.assertEqual(ledger.status.tolist(),["pass","duplicate","unsupported"])
        self.assertEqual(sum(int(ledger.status.eq(s).sum()) for s in TERMINAL_EXTRACTION),len(ledger))
        self.assertEqual(len(set(ledger.signal_id)),len(ledger))
        self.assertEqual(raw.stop.tolist(),[98.,98.])
        self.assertEqual(filtered.stop.tolist(),[97.])
        self.assertEqual(raw.target.tolist(),[142.,142.])
        self.assertEqual(filtered.target.tolist(),[152.])
        self.assertEqual(original.meta["nested"]["values"],[1])
        self.assertEqual(filtered.iloc[0].evidence["after"]["meta"]["nested"]["values"],[1,2])

    def test_nonempty_candidate_prefix_preserves_source_expiry_not_clipped_index(self):
        f=frame()
        sources={0:[candidate(f,0,expires_ts=int(f.ts.iloc[-1])+900000)],2:[candidate(f,2)]}
        full,_=extract(f,sources)
        prefix,_=extract(f.iloc[:4].copy(),sources)
        self.assertGreater(len(prefix),0)
        # Inclusive expiry index is intentionally clipped to the available window.
        self.assertEqual(prefix.iloc[0].expiry_bar,3)
        self.assertEqual(full.iloc[0].expiry_bar,7)
        cols=["signal_id","bar","available_close","expires_ts","entry","stop","target","status","before","after","filter_trace"]
        self.assertEqual(full[cols].to_dict("records"),prefix[cols].to_dict("records"))

    def test_weekend_gap_expiry_is_strictly_before_open(self):
        f=frame(4)
        ts=f.ts.to_numpy(copy=True)
        ts[2:]+=2*86400000
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[2]),1)
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[2]+1),2)
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[-1]+900000),3)


class PriorArtifactReviewTests(unittest.TestCase):
    def test_prior_ledger_integer_ids_tick_grid_and_explicit_utc(self):
        path=Path(__file__).with_name("common_candidates_pilot_ledger.jsonl")
        rows=[json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(rows),825)
        self.assertEqual(sum(r["status"]=="pass" for r in rows),17)
        self.assertEqual(sum(r["session_allowed"] and not r["event_blackout"] and not r["duplicate"] for r in rows),260)
        self.assertEqual(len({r["signal_id"] for r in rows}),len(rows))
        for row in rows:
            self.assertIs(type(row["signal_id"]),int)
            self.assertLess(row["signal_id"],2**52)
            self.assertEqual(json.loads(json.dumps(row["signal_id"])),row["signal_id"])
            open_ms=pd.Timestamp(row["time"]).value//1_000_000
            self.assertEqual(open_ms+900000,row["available_close"])
            self.assertEqual(row["before"]["ts"],row["available_close"])
            for snapshot in (row["before"],row["after"]):
                for name in ("entry","stop"):
                    value=Decimal(str(snapshot[name]))
                    self.assertEqual(value*100,(value*100).to_integral_value(),(row["signal_id"],name,value))

    def test_session_close_offset_and_evaluation_start(self):
        from common_candidates import _session_allowed
        p=NS(session=NS(tz_offset_hours=2,entry_start="09:00",entry_end="17:00",flat_at=None))
        t=lambda value:pd.Timestamp(value,tz="UTC").value//1_000_000
        self.assertFalse(_session_allowed(p,t("2024-01-02 06:45")))
        self.assertTrue(_session_allowed(p,t("2024-01-02 07:00")))
        self.assertFalse(_session_allowed(p,t("2024-01-02 15:00")))
        f=frame()
        ledger,_=extract(f,{i:[candidate(f,i)] for i in range(len(f))},start_bar=2,end_bar=5)
        self.assertEqual(ledger.bar.tolist(),[2,3,4])
        self.assertEqual(ledger.available_close.tolist(),[int(f.ts.iloc[i])+900000 for i in (2,3,4)])


class ActualExecutionReviewTests(unittest.TestCase):
    def test_signal_bar_touch_cannot_fill_until_next_bar_and_open_counts_filled(self):
        f=frame(4)
        f.loc[f.index[0],["high"]]=103.
        f.loc[f.index[1],["open","high","low","close"]]=[103.,104.,102.5,103.]
        f.loc[f.index[2]:,["open","high","low","close"]]=[103.,104.,102.5,103.]
        _,signals=extract(f,{0:[candidate(f,0)]})
        original=deepcopy(signals.iloc[0].evidence)
        trades,done,summary=execute_common_fixed(f,signals,config(),close_at_end=False)
        self.assertTrue(trades.empty)
        self.assertEqual(done.status.tolist(),["filled"])
        self.assertEqual(done.fill_bar.tolist(),[1.])
        self.assertIsNotNone(summary["open_position"])
        self.assertIsNone(summary["pending_order"])
        self.assertAlmostEqual(summary["open_position"]["entry_price"],103.+.20+.0293189)
        self.assertEqual(signals.iloc[0].evidence,original)

    def test_pending_expired_cancelled_and_filled_are_exclusive(self):
        f=frame(8)
        f.loc[f.index[3],["low"]]=97.
        f.loc[f.index[5],["open","high","low","close"]]=[103.,104.,102.5,103.]
        f.loc[f.index[6]:,["open","high","low","close"]]=[103.,104.,102.5,103.]
        sources={0:[candidate(f,0,expires_ts=int(f.ts.iloc[2]))],
            2:[candidate(f,2)],4:[candidate(f,4)],5:[candidate(f,5)]}
        _,signals=extract(f,sources)
        trades,done,summary=execute_common_fixed(f,signals,config())
        self.assertEqual(done.status.tolist(),["expired","cancelled","filled","ignored"])
        counts=done.status.value_counts().to_dict()
        self.assertEqual(sum(counts.values()),len(signals))
        self.assertEqual(counts["filled"],len(trades)+int(summary["open_position"] is not None))
        self.assertEqual(len(done.loc[done.fill_bar.notna()]),counts["filled"])
        self.assertEqual(len(done.loc[~done.status.eq("filled")]),len(done)-counts["filled"])

    def test_window_end_pending_and_cost_rejected_without_duplicate_terminal_rows(self):
        f=frame(3)
        _,signals=extract(f,{0:[candidate(f,0,entry=100.001,stop=100.)],2:[candidate(f,2)]})
        trades,done,summary=execute_common_fixed(f,signals,config())
        self.assertEqual(done.status.tolist(),["rejected","pending"])
        self.assertEqual(len(done),len(signals))
        self.assertEqual(done.signal_id.nunique(),len(done))
        self.assertEqual(summary["pending_order"]["signal_id"],int(done.iloc[-1].signal_id))
        self.assertTrue(trades.empty)

    def test_expiry_gap_prevents_fill_and_short_spread_is_added_once(self):
        f=frame(4)
        f.loc[f.index[2],["high"]]=105.
        _,signals=extract(f,{0:[candidate(f,0,expires_ts=int(f.ts.iloc[2]))]})
        _,done,summary=execute_common_fixed(f,signals,config())
        self.assertEqual(done.status.tolist(),["expired"])
        self.assertIsNone(summary["open_position"])
        f=frame(3)
        f.loc[f.index[1],["open","high","low","close"]]=[97.,100.,96.,97.]
        _,signals=extract(f,{0:[candidate(f,0,side=-1,entry=98.,stop=100.)]})
        trades,done,summary=execute_common_fixed(f,signals,config())
        self.assertEqual(done.status.tolist(),["filled"])
        self.assertEqual(trades.iloc[0].exit_reason,"fill_bar_stop")
        self.assertAlmostEqual(trades.iloc[0].stop,100.20)
        self.assertAlmostEqual(trades.iloc[0].entry_price,97.-.0293189)

    def test_nonempty_execution_prefix_same_fill_and_empty_initial_state(self):
        f=frame(8)
        f.loc[f.index[3]:,["open","high","low","close"]]=[103.,104.,102.5,103.]
        sources={0:[candidate(f,0)],2:[candidate(f,2)]}
        _,signals=extract(f,sources,start_bar=2)
        self.assertEqual(signals.bar.tolist(),[2])
        full_trades,full_done,full_summary=execute_common_fixed(f,signals,config())
        prefix=f.iloc[:5].copy()
        _,prefix_signals=extract(prefix,sources,start_bar=2)
        prefix_trades,prefix_done,prefix_summary=execute_common_fixed(prefix,prefix_signals,config())
        self.assertEqual(full_done.fill_bar.tolist(),[3.])
        self.assertEqual(prefix_done.fill_bar.tolist(),[3.])
        self.assertEqual(full_summary["open_position"]["signal_id"],prefix_summary["open_position"]["signal_id"])
        self.assertTrue(full_trades.empty and prefix_trades.empty)


class DriverReviewTests(unittest.TestCase):
    def test_driver_common_mask_legacy_raw_and_h2_submission_symmetry(self):
        from run_common_comparison import common_masks, prepare_legacy, prepare_h2
        f=frame()
        sources={i:[candidate(f,i)] for i in range(len(f))}
        ledger,saved=extract(f,sources)
        p=NS(session=NS(tz_offset_hours=0,entry_start="00:30",entry_end="01:00",flat_at=None,skip_events=[]))
        mask=common_masks(f,p,begin=0,end=len(f))
        # Freeze the extraction gate evidence to the same explicit close-time policy.
        ledger["session_allowed"]=mask.session_allowed.to_numpy()
        ledger.loc[~ledger.session_allowed,"status"]="session"
        ledger.loc[~ledger.session_allowed,"status_reason"]="outside_session"
        saved=ledger_to_signals(ledger)
        old,raw,filtered=prepare_legacy(ledger,saved,f,mask,begin=0,end=len(f))
        attempts=ledger_to_signals(ledger,group="raw")
        attempts["trade_eligible"]=True
        attempts["attempt_number"]=2
        attempts["initial_risk"]=4.
        hledger,h2=prepare_h2(NS(signals=attempts),mask,begin=0,end=len(f))
        self.assertEqual(raw.bar.tolist(),[1,2])
        self.assertEqual(raw.bar.tolist(),filtered.bar.tolist())
        self.assertEqual(raw.bar.tolist(),h2.bar.tolist())
        self.assertEqual(len(old),len(ledger))
        self.assertEqual(len(hledger),len(attempts))
        self.assertEqual(sum(hledger.common_selection_status.value_counts()),len(attempts))
        p.session.skip_events=["unsupported-test-event"]
        with self.assertRaises(ValueError):
            common_masks(f,p,begin=0,end=len(f))

    def test_driver_nonempty_closed_trade_summary(self):
        from run_common_comparison import run_group
        f=frame(5)
        f.loc[f.index[2],["open","high","low","close"]]=[103.,104.,102.5,103.]
        _,signals=extract(f,{1:[candidate(f,1)]})
        trades,done,summary=run_group(f,signals,begin=1,end=5)
        self.assertEqual(len(trades),1)
        self.assertEqual(summary["filled"],1)
        self.assertEqual(summary["closed_trades"],1)
        self.assertEqual(done.fill_bar.tolist(),[2.])
        self.assertAlmostEqual(summary["win_rate"],float(trades.net_pnl.gt(0).mean()))

    def test_driver_prefix_retains_order_with_source_expiry_after_cut(self):
        from run_common_comparison import run_group, prefix_check
        f=frame(8)
        f.loc[f.index[6]:,["open","high","low","close"]]=[103.,104.,102.5,103.]
        _,signals=extract(f,{1:[candidate(f,1,expires_ts=int(f.ts.iloc[-1])+900000)]})
        groups={"synthetic":signals}
        full={"synthetic":run_group(f,signals,begin=0,end=8,close_at_end=False)}
        self.assertEqual(full["synthetic"][1].status.tolist(),["filled"])
        checks=prefix_check(f,groups,full,cut=4,begin=0)
        self.assertTrue(checks["synthetic"]["equal"])
        self.assertEqual(checks["synthetic"]["compared_resolved_signals"],0)
        self.assertIsNotNone(checks["synthetic"]["pending_at_cut"])


class CompletedPilotArtifactTests(unittest.TestCase):
    def test_completed_pilot_artifacts_conserve_candidates_and_trades(self):
        from collections import Counter
        import hashlib
        base=Path(__file__).parent
        prefix="common_comparison_pilot_20261218_retry1_"
        read=lambda suffix:json.loads((base/(prefix+suffix)).read_text(encoding="utf-8"))
        lines=lambda suffix:[json.loads(v) for v in (base/(prefix+suffix)).read_text(encoding="utf-8").splitlines() if v.strip()]
        summary=read("summary.json")
        freeze=read("freeze.json")
        self.assertEqual(summary["evaluation_bars"],5000)
        self.assertEqual(summary["prehistory_bars"],352015)
        self.assertEqual(summary["source_hashes_before"],summary["source_hashes_after"])
        self.assertEqual(freeze["source_hashes_before"],summary["source_hashes_before"])
        self.assertEqual(freeze["common_config"],summary["config"])
        required=["data/history/XAUUSD_M15.parquet","config/engine/params/v064.json","pa_engine/config.py",
            "research/pa_rebuild_v2/common_candidates_pilot_summary.json",
            "research/pa_rebuild_v2/common_candidates_pilot_ledger.jsonl",
            "research/pa_rebuild_v2/common_candidates_pilot_signals.jsonl",
            "research/pa_rebuild_v2/run_common_comparison.py"]
        normalized={key.replace(chr(92),"/"):value for key,value in summary["source_hashes_after"].items()}
        self.assertIn("data/history/XAUUSD_M15.parquet",normalized)
        for path in required:
            self.assertEqual(hashlib.sha256((ROOT/path).read_bytes()).hexdigest(),normalized[path])
        shared_path=base/(prefix+"shared_frame.csv")
        self.assertEqual(hashlib.sha256(shared_path.read_bytes()).hexdigest(),summary["common_frame_sha256"])
        shared=pd.read_csv(shared_path)
        self.assertEqual(len(shared),5000)
        self.assertEqual(shared.global_bar.tolist(),list(range(352015,357015)))
        self.assertTrue(shared.eligible.eq(shared.window_allowed & shared.session_allowed & ~shared.event_blackout).all())
        self.assertTrue(shared.spread.ge(.20-1e-12).all())
        old=lines("legacy_ledger.jsonl")
        h2=lines("h2_ledger.jsonl")
        self.assertEqual(len(old),825)
        self.assertEqual(len(h2),2239)
        self.assertEqual(dict(Counter(r["status"] for r in old)),summary["legacy_extraction_counts"])
        self.assertEqual(dict(Counter(r["common_selection_status"] for r in h2)),summary["h2_selection_counts"])
        allowed=set(shared.loc[shared.eligible,"global_bar"])
        for group,submitted,filled in (("legacy_raw",260,63),("legacy_filtered",17,8),("h2_ema",146,48)):
            signals=lines(group+"_signals.jsonl")
            trades=lines(group+"_trades.jsonl")
            stat=summary["groups"][group]
            self.assertEqual(len(signals),submitted)
            self.assertEqual(len({q["signal_id"] for q in signals}),submitted)
            self.assertEqual(dict(Counter(q["status"] for q in signals)),stat["status_counts"])
            self.assertTrue(set(q["bar"] for q in signals)<=allowed)
            self.assertTrue(all(352015<=q["bar"]<357015 and q["expiry_bar"]<357015 for q in signals))
            filled_ids={q["signal_id"] for q in signals if q["status"]=="filled"}
            self.assertEqual(len(filled_ids),filled)
            self.assertEqual(filled_ids,{t["signal_id"] for t in trades})
            self.assertEqual(len(trades),filled)
            self.assertEqual(stat["nonfilled"],submitted-filled)
            self.assertIsNone(stat["open_position"])
            self.assertIsNone(stat["pending_order"])
            for q in signals:
                if q["status"]=="filled": self.assertGreater(q["fill_bar"],q["bar"])
            for t in trades:
                self.assertTrue(352015<=t["entry_bar"]<=t["exit_bar"]<357015)
            self.assertAlmostEqual(sum(t["r_multiple"] for t in trades),stat["sum_r"],places=7)
            check=summary["execution_prefix_checks"][group]
            self.assertTrue(check["equal"])
            self.assertGreater(check["compared_resolved_signals"],0)
            self.assertGreater(check["compared_closed_trades"],0)
        self.assertTrue(summary["h2_full_prehistory_prefix_equal"])
        self.assertEqual(sum(r["common_raw_eligible"] for r in old),260)
        self.assertEqual(sum(r["common_filtered_eligible"] for r in old),17)


if __name__ == "__main__":
    unittest.main(verbosity=2)
