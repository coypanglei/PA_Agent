"""Run directly with python -I -B. All OHLC witnesses are manually invented."""
import importlib.util
import json
import operator
import pathlib
import sys
import types
import unittest

sys.dont_write_bytecode = True
import pandas as pd

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACKAGE = '_isolated_chart_cases_pa'
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = [str(ROOT / 'pa_engine' / 'price_action')]
sys.modules[PACKAGE] = pkg
for name in ('config', 'types', 'features', 'execution', 'structural', 'video_entries', 'managed_execution'):
    spec = importlib.util.spec_from_file_location(PACKAGE + '.' + name, pathlib.Path(pkg.__path__[0]) / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
v = sys.modules[PACKAGE + '.video_entries']
s = sys.modules[PACKAGE + '.structural']
m = sys.modules[PACKAGE + '.managed_execution']
cfg = sys.modules[PACKAGE + '.config']
REGISTRY = json.loads((HERE / 'chart_cases.json').read_text(encoding='utf-8'))
CASES = {case['id']: case for case in REGISTRY['cases']}


def frame(case):
    # These timestamps are arbitrary synthetic bar-open labels, never video times.
    return pd.DataFrame(case['synthetic_ohlc'], columns=case['ohlc_columns'],
                        index=pd.date_range('2025-01-01', periods=len(case['synthetic_ohlc']), freq='h'))


def attempts(case, f=None):
    f = frame(case) if f is None else f
    context = pd.DataFrame(dict(direction=case['context_direction'], structure_anchor=90.), index=f.index)
    # Tick and direction are experimental inputs, not recovered instrument metadata.
    conf = v.VideoEntryConfig(tick_size=.1, bar_duration='1h',
        pa_config=cfg.PAConfig(features=cfg.FeatureConfig(atr_period=2, ema_period=2,
            range_lookback=2, efficiency_period=2, overlap_period=2)))
    return v.annotate_attempts(f, context, conf)


def structure(case, f=None):
    conf = s.StructuralConfig(atr_period=2, reversal_atr=.5, min_pivot_bars=1,
        break_atr=.05, test_tolerance_atr=.3, strong_body=.5, strong_close=.7)
    return s.annotate_structure(frame(case) if f is None else f, conf)


def events(out, kind=None):
    return [e for row in out.events for e in row if kind is None or e['kind'] == kind]


class ChartCases(unittest.TestCase):
    def test_registry_sources_and_constraints(self):
        operations = {'<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge, '==': operator.eq}
        for case in CASES.values():
            with self.subTest(case=case['id']):
                self.assertTrue(case['unobserved_values'])
                for src in case['sources']:
                    lines = (HERE / src['transcript']).read_text(encoding='utf-8').splitlines()
                    start, end = src['source_lines']
                    self.assertGreaterEqual(start, 1)
                    self.assertLessEqual(end, len(lines))
                    self.assertGreaterEqual(end, start)
                    selected = [json.loads(line) for line in lines[start-1:end]]
                    self.assertEqual(len(selected), end - start + 1)
                    self.assertEqual([selected[0]['sample_time'], selected[-1]['sample_time']], src['video_time_seconds'])
                    self.assertTrue(all(row['source'] == 'original_video_frame_ocr' for row in selected))
                    self.assertTrue((HERE / src['review']).is_file())
                if 'synthetic_ohlc' not in case:
                    self.assertEqual(case['status'], 'unverified')
                    continue
                f = frame(case)
                self.assertEqual(len(f), len(case['video_bar_by_local_i']))
                self.assertFalse(f.isna().any().any())
                self.assertTrue((f.high >= f[['open', 'close', 'low']].max(axis=1)).all())
                self.assertTrue((f.low <= f[['open', 'close', 'high']].min(axis=1)).all())
                for constraint in case['constraints']:
                    left_i, left_col = constraint['lhs']
                    right_i, right_col = constraint['rhs']
                    self.assertTrue(operations[constraint['op']](f.iloc[left_i][left_col], f.iloc[right_i][right_col]), constraint)

    def check_attempt_case(self, case_id):
        case = CASES[case_id]
        out = attempts(case)
        got = out.events[out.events.event == 'attempt_trigger']
        self.assertEqual([[int(row.bar), int(row.attempt_number)] for row in got.itertuples()], case['expected_attempts'])
        for expected in case['expected_events']:
            selected = out.events[(out.events.event == expected['event']) & (out.events.bar == expected['local_i'])]
            self.assertEqual(len(selected), 1, expected)
            self.assertEqual(int(selected.iloc[0].attempt_number), expected['attempt_number'])
            self.assertEqual(case['video_bar_by_local_i'][expected['local_i']], expected['video_bar'])
        f = frame(case)
        for n in range(1, len(f) + 1):
            prefix = attempts(case, f.iloc[:n])
            pd.testing.assert_frame_equal(prefix.events, out.events[out.events.bar < n].reset_index(drop=True))
            pd.testing.assert_frame_equal(prefix.signals, out.signals[out.signals.bar < n].reset_index(drop=True), check_dtype=not prefix.signals.empty)
        return out

    def test_E19_27_28_29(self):
        self.check_attempt_case('E19_27_signal_28_H1_29_pause')

    def test_E19_34_conditional_trigger(self):
        self.check_attempt_case('E19_34_bearish_candidate_trigger')

    def test_E19_34_no_trigger(self):
        self.check_attempt_case('E19_34_bearish_candidate_no_trigger')

    def test_E19_consecutive_crosses_not_H2_H3(self):
        self.check_attempt_case('E19_consecutive_crosses_one_attempt')

    def test_E19_bearish_trigger_count(self):
        self.check_attempt_case('E19_bearish_trigger_color_independent')

    def test_E19_candidate_is_not_future_trigger(self):
        yes = CASES['E19_34_bearish_candidate_trigger']
        no = CASES['E19_34_bearish_candidate_no_trigger']
        ay, an = attempts(yes).signals, attempts(no).signals
        pd.testing.assert_frame_equal(ay[ay.bar < 9], an[an.bar < 9])
        a = attempts(yes, frame(yes).iloc[:9])
        b = attempts(no, frame(no).iloc[:9])
        pd.testing.assert_frame_equal(a.events, b.events)
        self.assertEqual(a.signals.iloc[-1].bar, 8)
        self.assertEqual(a.signals.iloc[-1].attempt_number, 2)
        self.assertFalse(((a.events.event == 'attempt_trigger') & (a.events.attempt_number == 2)).any())
        self.assertIsNone(yes['video_bar_by_local_i'][9])
        self.assertNotIn(35, yes['video_bar_by_local_i'])

    def test_video_number_mapping_is_not_local_i(self):
        case = CASES['E19_27_signal_28_H1_29_pause']
        other = dict(case, video_bar_by_local_i=[None] * len(case['synthetic_ohlc']))
        pd.testing.assert_frame_equal(attempts(case).events, attempts(other).events)
        self.assertEqual(case['video_bar_by_local_i'][2], 28)
        self.assertNotEqual(2, 28)
        trigger = attempts(case).events.query("event == 'attempt_trigger'").iloc[0]
        self.assertEqual(trigger.evidence['reference_bar'], 1)
        self.assertEqual(case['video_bar_by_local_i'][trigger.evidence['reference_bar']], 27)

    def check_structure_case(self, case):
        out = structure(case)
        for expected in case['expected_structural_events']:
            selected = [e for e in events(out, expected['kind']) if e['confirmed_bar'] == expected['local_i']]
            self.assertEqual(len(selected), 1, (expected, events(out)))
            if 'pivot_local_i' in expected:
                self.assertEqual(selected[0]['pivot_bar'], expected['pivot_local_i'])
                self.assertEqual(case['video_bar_by_local_i'][expected['local_i']], expected['video_bar'])
                self.assertEqual(case['video_bar_by_local_i'][selected[0]['pivot_bar']], expected['pivot_video_bar'])
        f = frame(case)
        for n in range(1, len(f) + 1):
            pd.testing.assert_frame_equal(structure(case, f.iloc[:n]), out.iloc[:n])
        return out

    def test_E14_protection_upgrade_after_new_high(self):
        case = CASES['E14_38_protection_after_39_40']
        out = self.check_structure_case(case)
        pivot_i = 6
        for i in range(case['forbidden_protection_through_local_i'] + 1):
            self.assertFalse(any(e['kind'] == 'pivot_protected' and e['pivot_bar'] == pivot_i for e in out.iloc[i].events))
        self.assertIsNone(out.iloc[pivot_i].protected)
        self.assertEqual(case['video_bar_by_local_i'][pivot_i], 38)

    def test_E14_managed_stop_decision_and_next_bar_effective(self):
        case = CASES['E14_38_protection_after_39_40']
        f = frame(case)
        out = structure(case)
        plan = m.build_management_plan(f, structure=out)
        self.assertTrue(plan.long_stop.iloc[:9].isna().all())
        self.assertFalse(pd.isna(plan.long_stop.iloc[9]))
        self.assertLess(plan.long_stop.iloc[9], f.low.iloc[6])
        self.assertEqual(int(plan.available_bar.iloc[9]), 9)
        self.assertEqual(int(plan.effective_bar.iloc[9]), 10)
        for n in range(1, len(f) + 1):
            pd.testing.assert_frame_equal(m.build_management_plan(f.iloc[:n], structure=out.iloc[:n]), plan.iloc[:n])

    def test_E31_MTR_proxy_stages_and_causality(self):
        case = CASES['E31_MTR_separate_stages_proxy']
        out = self.check_structure_case(case)
        for e in events(out, 'mtr_candidate_confirmed'):
            self.assertLess(e['break_bar'], e['test_bar'])
            self.assertLess(e['test_bar'], e['opposite_bar'])
            self.assertLess(e['opposite_bar'], e['confirmed_bar'])
        self.assertEqual(case['alignment_status'], 'unverified')
        self.assertTrue(all(x is None for x in case['video_bar_by_local_i']))
        self.assertFalse(case['observed_video_contract']['setup_is_confirmation'])
        self.assertEqual(case['observed_video_contract']['setup_bar'], 52)
        self.assertEqual(case['observed_video_contract']['confirmation_bar'], 57)

    @unittest.skip('unverified original-chart alignment: structural proxy has no trendline/setup-52 detector')
    def test_E31_original_chart_52_setup_57_confirmation(self):
        pass

    @unittest.skip('unverified E24 major/minor distinction: original OHLC and quantified strength unavailable')
    def test_E24_original_chart_11_12_vs_23_24(self):
        pass

    def test_import_isolation(self):
        forbidden = ('conftest', 'settings', 'live')
        self.assertFalse(any(any(p == part for part in name.split('.')) for name in sys.modules for p in forbidden))
        self.assertNotIn('pa_agent', sys.modules)
        self.assertNotIn('pa_engine', sys.modules)


if __name__ == '__main__':
    unittest.main(verbosity=2)
