"""Explicit opportunity-qualified variant, separate from frozen reconstruction.

Unknown reward space is ineligible in this conservative variant. This is a new
research policy, not evidence that the video recommends rejecting every unknown.
"""
from dataclasses import replace
from copy import deepcopy
from .reconstructed import ReconstructedConfig,prepare_reconstructed,execute_reconstructed
from .managed_execution import build_management_plan
from .opportunity import OpportunityConfig,audit_opportunities
from .video_entries import AttemptAnnotations

def run_qualified(frame, config=None, opportunity_config=None):
    c=ReconstructedConfig() if config is None else config
    if not isinstance(c,ReconstructedConfig):raise ValueError("config must be ReconstructedConfig")
    if not c.managed or c.background_mode!="context":raise ValueError("qualified variant requires context management")
    features,ann,context,structure=prepare_reconstructed(frame,c)
    return execute_qualified(features,ann,context,structure,c,opportunity_config)

def execute_qualified(features,ann,context,structure,config,opportunity_config=None):
    """Apply frozen qualification/execution to causal precomputed observations.

    Callers are responsible for matching observation, entry and context configs.
    Only execution costs or risk sizing may vary while reusing these observations.
    """
    c=config
    if not isinstance(c,ReconstructedConfig) or not c.managed or c.background_mode!="context":
        raise ValueError("qualified variant requires context management")
    management=replace(c.management_config,pa_config=c.pa_config,mode="managed")
    plan=build_management_plan(features,context,structure,management)
    original=ann.signals.copy(deep=True)
    if "evidence" in original:
        original["evidence"]=original.evidence.map(deepcopy)
    candidate=original[original.trade_eligible & original.stop.notna() & original.target.notna() & (original.initial_risk>0)].copy()
    candidate["target"]=candidate.entry+candidate.side*(candidate.entry-candidate.stop).abs()*management.remote_target_r
    oc=OpportunityConfig() if opportunity_config is None else opportunity_config
    audit=audit_opportunities(features,candidate,plan,c.pa_config.execution,oc)
    rejected=audit.loc[~audit.eligible,"signal_id"].tolist()
    qualified=original.copy(deep=True)
    # Attach the opportunity-space premise so unfilled qualified orders are
    # revalidated against the latest known obstacle at each future close.
    space_premise={"min_average_bar_space":oc.min_average_bar_space,"average_bar_period":oc.average_bar_period}
    if "evidence" in qualified:
        qualified["evidence"]=qualified.evidence.map(lambda e: dict(e,pending_space_check=dict(space_premise)) if isinstance(e,dict) else e)
    qualified.loc[qualified.signal_id.isin(rejected),"trade_eligible"]=False
    result=execute_reconstructed(features,AttemptAnnotations(ann.events,qualified,ann.states),c,context,structure)
    by_id=audit.set_index("signal_id") if len(audit) else None
    for i,q in result.signals.iterrows():
        if by_id is not None and q.signal_id in by_id.index:
            decision=by_id.loc[q.signal_id].to_dict()
            evidence=dict(q.evidence);evidence["opportunity_audit"]=decision
            result.signals.at[i,"evidence"]=evidence
            if not decision["eligible"]:
                result.signals.at[i,"status"]="rejected"
                result.signals.at[i,"status_reason"]="OPPORTUNITY."+decision["reason"].upper()
    decisions={int(row.signal_id):row.to_dict() for _,row in audit.iterrows()}
    for i,t in result.trades.iterrows():
        evidence=dict(t.evidence);evidence["opportunity_audit"]=decisions[int(t.signal_id)]
        result.trades.at[i,"evidence"]=evidence
    result.summary.update(qualification_version="qualified_v1",qualified_candidates=int(audit.eligible.sum()),opportunity_rejections=len(rejected),unknown_space_policy="reject_before_submission",profitability_verified=False)
    if "context_evidence" in result.signals:
        result.signals["context_evidence"]=result.signals.context_evidence.map(deepcopy)
    result.journal=result.journal.copy(deep=True)
    if "evidence" in result.journal:
        result.journal["evidence"]=result.journal.evidence.map(deepcopy)
    return result
