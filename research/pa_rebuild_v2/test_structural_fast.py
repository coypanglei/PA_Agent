"""Offline exact-equivalence qualification. Run this file with --benchmark optionally.

Only generated data and the original selftest fixtures are used. No trading run.
"""
import argparse
from dataclasses import replace
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
import time
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
from pa_engine.price_action import structural as reference
from pa_engine.price_action import structural_fast as fast

CONFIGS = {
    'default': reference.StructuralConfig(),
    'fast': reference.StructuralConfig(reversal_atr=.8, min_pivot_bars=1),
    'slow': reference.StructuralConfig(reversal_atr=2.5, min_pivot_bars=3),
}

def random_frame(n, seed):
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, .9, n))
    opening = np.r_[100., close[:-1]] + rng.normal(0, .35, n)
    return pd.DataFrame(dict(open=opening,
        high=np.maximum(opening, close) + rng.uniform(0, .8, n),
        low=np.minimum(opening, close) - rng.uniform(0, .8, n), close=close),
        index=pd.date_range('2020-01-01', periods=n, freq='min', tz='UTC'))

def fixture_module():
    spec = importlib.util.spec_from_file_location('fast_original_fixture',
        ROOT / 'pa_engine/price_action/selftest_structural.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def exact_object(left, right):
    assert type(left) is type(right), (type(left), type(right), left, right)
    if isinstance(left, dict):
        assert list(left) == list(right), (left, right)
        for key in left:
            exact_object(left[key], right[key])
    elif isinstance(left, (tuple, list)):
        assert len(left) == len(right)
        for a, b in zip(left, right):
            exact_object(a, b)
    elif isinstance(left, (float, np.floating)) and math.isnan(left):
        assert math.isnan(right)
    else:
        assert left == right, (left, right)

def equal(frame, config=None):
    original = reference.annotate_structure(frame, config)
    actual = fast.annotate_structure_fast(frame, config)
    pd.testing.assert_frame_equal(original, actual, check_exact=True)
    for column in ('last_pivot', 'protected', 'events', 'active_gaps'):
        for left, right in zip(original[column], actual[column]):
            exact_object(left, right)
    return actual

class StructuralFastTests(unittest.TestCase):
    def test_config_identity(self):
        self.assertIs(fast.StructuralConfig, reference.StructuralConfig)

    def test_random_10k_multiseed_multiconfig(self):
        for seed in (7, 19, 42):
            for name, config in CONFIGS.items():
                with self.subTest(seed=seed, config=name):
                    equal(random_frame(10000, seed), config)

    def test_original_selftests_unchanged_on_both_implementations(self):
        fixture = fixture_module()
        for annotate in (reference.annotate_structure, fast.annotate_structure_fast):
            fixture.s = types.SimpleNamespace(StructuralConfig=reference.StructuralConfig,
                annotate_structure=annotate)
            fixture.main()

    def test_prefix_suffix_mirror_equal_and_snapshots(self):
        fixture = fixture_module()
        data = fixture.frame([10,10,11,12,12,11,10,10,11,12,13,14,14,13,12,12,
                             13,14,15,15,14,13,11,10,11,13,14.8,14.8,13,11,10,9,8])
        for config in CONFIGS.values():
            full = equal(data, config)
            for n in range(len(data) + 1):
                prefix = equal(data.iloc[:n], config)
                if n:
                    pd.testing.assert_frame_equal(prefix, full.iloc[:n], check_exact=True)
                equal(data.iloc[n:], config)
            perturbed = data.copy()
            perturbed.iloc[20:] = fixture.frame([70]*13).to_numpy()
            out = equal(perturbed, config)
            pd.testing.assert_frame_equal(out.iloc[:20], full.iloc[:20], check_exact=True)
            mirrored = data.assign(open=-data.open, high=-data.low,
                low=-data.high, close=-data.close)
            equal(mirrored, config)
            for values in ([10]*40, range(40), list(range(40))[::-1],
                           [10,11,11,10,10,9,9,10]*10):
                equal(fixture.frame(values), config)
            # Retained snapshots must not share mutable dictionaries across rows.
            for name in ('last_pivot', 'protected'):
                snapshots = [x for x in full[name] if isinstance(x, dict)]
                self.assertEqual(len(snapshots), len({id(x) for x in snapshots}))
        equal(data)  # omitted config follows original default

    def test_additional_configuration_edges(self):
        data = random_frame(1500, 123)
        for base in CONFIGS.values():
            for override in (dict(mtr_expiry_bars=1), dict(gap_lifetime_bars=1),
                             dict(gap_min_atr=.0001), dict(reversal_atr=.001),
                             dict(min_pivot_bars=30)):
                equal(data, replace(base, **override))

    def test_chart_registry_fixtures(self):
        registry = json.loads((Path(__file__).parent / 'chart_cases.json').read_text(encoding='utf-8'))
        fixture_config = reference.StructuralConfig(atr_period=2, reversal_atr=.5,
            min_pivot_bars=1, break_atr=.05, test_tolerance_atr=.3,
            strong_body=.5, strong_close=.7)
        for case in registry['cases']:
            if 'synthetic_ohlc' not in case:
                continue
            data = pd.DataFrame(case['synthetic_ohlc'], columns=case['ohlc_columns'],
                index=pd.date_range('2025-01-01', periods=len(case['synthetic_ohlc']), freq='h'))
            for config in [*CONFIGS.values(), fixture_config]:
                with self.subTest(case=case['id'], config=config):
                    equal(data, config)

    def test_validation_parity(self):
        data = random_frame(20, 1)
        invalid = [None, data.reset_index(), data.iloc[::-1],
                   pd.concat([data, data.iloc[-1:]]), data.drop(columns='high'),
                   data.assign(high=-1), data.assign(open=np.nan),
                   data.assign(close=np.inf)]
        invalid.append(data.set_axis(pd.DatetimeIndex([pd.NaT]*len(data))))
        invalid.append(pd.concat([data, data[['open']]], axis=1))
        for frame in invalid:
            failures = []
            for annotate in (reference.annotate_structure, fast.annotate_structure_fast):
                try:
                    annotate(frame)
                except Exception as exc:
                    failures.append((type(exc), str(exc)))
            self.assertEqual(len(failures), 2)
            self.assertEqual(*failures)
        for config in ({}, object(), False):
            with self.assertRaisesRegex(ValueError, 'config must be StructuralConfig'):
                fast.annotate_structure_fast(data, config)


def source_hashes():
    return {name: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        for name, path in {'reference': 'pa_engine/price_action/structural.py',
                           'fast': 'pa_engine/price_action/structural_fast.py'}.items()}

def benchmark():
    results = []
    for n in (5000, 20000):
        data = random_frame(n, 97)
        for name, config in CONFIGS.items():
            start = time.perf_counter()
            original = reference.annotate_structure(data, config)
            reference_seconds = time.perf_counter() - start
            start = time.perf_counter()
            actual = fast.annotate_structure_fast(data, config)
            fast_seconds = time.perf_counter() - start
            pd.testing.assert_frame_equal(original, actual, check_exact=True)
            for column in ('last_pivot', 'protected', 'events', 'active_gaps'):
                for left, right in zip(original[column], actual[column]):
                    exact_object(left, right)
            results.append(dict(rows=n, config=name, reference_seconds=reference_seconds,
                fast_seconds=fast_seconds, speedup=reference_seconds/fast_seconds))
    print(json.dumps(dict(source_sha256=source_hashes(), benchmark=results), indent=2))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--benchmark', action='store_true')
    args = parser.parse_args()
    print(json.dumps(dict(source_sha256=source_hashes(), python=sys.version,
        numpy=np.__version__, pandas=pd.__version__)))
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(StructuralFastTests))
    if not result.wasSuccessful():
        sys.exit(1)
    if args.benchmark:
        benchmark()
