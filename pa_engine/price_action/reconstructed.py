"""Experimental PA integration, with explicit research approximations.

This integrates causal multi-scale observations and E19 attempts. It is not a
complete PA system. MTR events can inform exits but never create entry orders.
"""
from dataclasses import dataclass, field, replace
import pandas as pd
from .config import PAConfig
from .context import ContextConfig, build_context
from .features import build_features
from .video_entries import VideoEntryConfig, annotate_attempts
from .managed_execution import ManagementConfig, execute_managed
from .types import PAResult


@dataclass(frozen=True)
class ReconstructedConfig:
    """Outer pa_config is authoritative for features, entry and management.

    Nested entry/management pa_config and management.mode are explicitly derived
    at runtime from this outer pa_config and managed switch.
    """
    pa_config: PAConfig = field(default_factory=PAConfig)
    context_config: ContextConfig = field(default_factory=ContextConfig)
    entry_config: VideoEntryConfig = field(default_factory=VideoEntryConfig)
    management_config: ManagementConfig = field(default_factory=ManagementConfig)
    managed: bool = True
    background_mode: str = 'context'
    close_at_end: bool = False

    def __post_init__(self):
        for name, kind in (('pa_config', PAConfig), ('context_config', ContextConfig),
                           ('entry_config', VideoEntryConfig), ('management_config', ManagementConfig)):
            if not isinstance(getattr(self, name), kind):
                raise ValueError(name + ' must be ' + kind.__name__)
        if self.background_mode not in ('context', 'ema'):
            raise ValueError('background_mode must be context or ema')
        if type(self.managed) is not bool:
            raise ValueError('managed must be bool')
        if type(self.close_at_end) is not bool:
            raise ValueError('close_at_end must be bool')


def prepare_reconstructed(frame, config=None):
    """Compute immutable-by-convention observations once for execution ablations.

    Returns features, AttemptAnnotations, context and same-scale slow structure.
    The slow event stream is reused from context evidence without a third pass.
    Management consumes only these same-scale, same-clock structural events.
    """
    c = ReconstructedConfig() if config is None else config
    if not isinstance(c, ReconstructedConfig):
        raise ValueError('config must be ReconstructedConfig')
    features = build_features(frame, c.pa_config.features)
    context = None if c.background_mode == 'ema' else build_context(frame, c.context_config)
    structure = None
    if context is not None:
        structure = pd.DataFrame({'events': [e['slow_events'] for e in context.evidence]},
                                 index=frame.index)
    entries = replace(c.entry_config, pa_config=c.pa_config)
    annotations = annotate_attempts(frame, context=context, config=entries)
    return features, annotations, context, structure


def execute_reconstructed(features, annotations, config, context=None, structure=None):
    """Execute precomputed candidates without deleting invalid/non-H2 candidates."""
    c = config
    all_signals = annotations.signals.copy(deep=True)
    valid = (all_signals.trade_eligible.astype(bool) & all_signals.stop.notna()
             & all_signals.target.notna() & (all_signals.initial_risk > 0))
    management = replace(c.management_config, pa_config=c.pa_config,
                         mode='managed' if c.managed else 'fixed')
    trades, executed, summary = execute_managed(features, all_signals.loc[valid].copy(),
        management, context=context, structure=structure, close_at_end=c.close_at_end)
    retained = all_signals.loc[~valid].copy()
    retained['status'] = 'rejected'
    retained['status_reason'] = 'RECONSTRUCTED.NOT_SECOND_ATTEMPT'
    bad = retained.trade_eligible.astype(bool)
    retained.loc[bad, 'status_reason'] = 'RECONSTRUCTED.STRUCTURE_OR_ATR_UNAVAILABLE'
    signals = pd.concat([executed, retained], ignore_index=True).sort_values('signal_id').reset_index(drop=True)
    if context is not None and len(signals):
        signals['context_evidence'] = [context.iloc[int(i)].evidence for i in signals.bar]
    summary.update(reconstruction_version='reconstructed_v1', background_mode=c.background_mode,
        management_mode=management.mode, remote_target_r=management.remote_target_r,
        all_candidate_count=len(all_signals), submitted_candidate_count=int(valid.sum()),
        observation_only_setups=('MTR',), complete_pa_system=False,
        no_trade_reason=('NO_VALID_SECOND_ATTEMPT' if not valid.any() else
                         'NO_EXECUTED_FILL_SEE_SIGNAL_STATUS' if trades.empty else None))
    return PAResult(trades, signals, annotations.states, features, summary, annotations.events)


def run_reconstructed(frame, config=None):
    """Data -> multi-scale context -> all E19 candidates -> structural execution."""
    c = ReconstructedConfig() if config is None else config
    features, annotations, context, structure = prepare_reconstructed(frame, c)
    return execute_reconstructed(features, annotations, c, context, structure)
