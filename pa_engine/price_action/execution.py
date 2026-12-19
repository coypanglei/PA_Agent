"""One position, one pending stop order. Input OHLC are bid quotes."""
from math import floor, isfinite
from copy import deepcopy
import pandas as pd
from .types import TRADE_COLUMNS
from .strategy import strong


def execute(f, signals, config, close_at_end=False, *, management_plan=None):
    if management_plan is not None:
        if not isinstance(management_plan,pd.DataFrame) or not management_plan.index.equals(f.index):
            raise ValueError("management_plan must exactly align with feature index")
        if not {"instructions","available_bar","effective_bar"}.issubset(management_plan.columns):
            raise ValueError("management_plan requires instructions and availability clocks")
        for i,row in enumerate(management_plan.itertuples()):
            if isinstance(row.available_bar,bool) or isinstance(row.effective_bar,bool) or row.available_bar != i or row.effective_bar != i+1 or not isinstance(row.instructions,dict):
                raise ValueError("management instructions must be known at close and effective next bar")
            for side,instruction in row.instructions.items():
                if type(side) is not int or side not in (-1,1) or not isinstance(instruction,dict):
                    raise ValueError("management side must be -1 or 1 with dict instructions")
                for name in ("stop","target"):
                    value=instruction.get(name)
                    if value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value)):
                        raise ValueError("management prices must be finite or None")
                if type(instruction.get("exit_next",False)) is not bool:
                    raise ValueError("management exit_next must be bool")
    c=config.execution; sc=config.strategy
    signals=signals.copy(deep=True)
    trades=[]; equity=c.initial_equity; position=None; order=None
    day=None; day_start=equity; daily_locked=False
    by_bar={}
    for idx,signal in signals.iterrows():
        by_bar.setdefault(int(signal.bar),[]).append(idx)
    average_ranges={}
    for signal in signals.itertuples():
        ev=signal.evidence if isinstance(getattr(signal,"evidence",None),dict) else {}
        spec=ev.get("pending_space_check")
        if isinstance(spec,dict):
            period=spec.get("average_bar_period")
            if type(period) is int and period>0 and period not in average_ranges:
                average_ranges[period]=(f.high-f.low).rolling(period,min_periods=period).mean()
    def spread(row):
        return float(row['spread']) if 'spread' in row else c.spread
    def mark(idx,status,reason='',fill=None):
        signals.at[idx,'status']=status;signals.at[idx,'status_reason']=reason
        if fill is not None: signals.at[idx,'fill_bar']=fill
    def close(price,i,time,reason):
        nonlocal equity,position,daily_locked
        p=position;s=p['side']
        net=(s*(price-p['entry_price'])*c.point_value-2*c.commission_per_unit)*p['units']
        equity+=net
        trades.append(dict(signal_id=p['signal_id'],setup=p['setup'],side=s,entry_bar=p['entry_bar'],exit_bar=i,entry_time=p['entry_time'],exit_time=time,entry_price=p['entry_price'],exit_price=price,stop=p['initial_stop'],target=p['target'],units=p['units'],initial_risk=p['initial_risk'],planned_risk_cash=p['planned_risk_cash'],net_pnl=net,r_multiple=net/p['planned_risk_cash'],equity=equity,exit_reason=reason,evidence=p['evidence'],rule_ids=p['rule_ids']+('EX.'+reason.upper(),)))
        position=None
        if equity<=day_start*(1-c.daily_loss_fraction): daily_locked=True
    for i,(time,r) in enumerate(f.iterrows()):
        if day!=time.date():
            day=time.date();day_start=equity;daily_locked=False
        sp=spread(r)
        # Only instructions present before this bar may execute.
        if position is not None:
            p=position;s=p['side']
            if p.get('next_stop') is not None:
                p['stop']=p.pop('next_stop')
            if p.get('next_target') is not None:
                p['target']=p.pop('next_target')
            stop_open = r.open if s==1 else r.open+sp
            stop_hit = r.low<=p['stop'] if s==1 else r.high+sp>=p['stop']
            target_hit = r.high>=p['target'] if s==1 else r.low+sp<=p['target']
            if (s==1 and stop_open<=p['stop']) or (s==-1 and stop_open>=p['stop']):
                close(float(stop_open-s*c.slippage),i,time,'stop_gap')
            elif p.get('exit_next') or i-p['entry_bar']>=c.max_holding_bars or daily_locked:
                close(float(stop_open-s*c.slippage),i,time,p.get('exit_next_reason','opposite_strong') if p.get('exit_next') else 'daily_loss' if daily_locked else 'max_holding')
            elif stop_hit:
                close(float(p['stop']-s*c.slippage),i,time,'stop')
            elif target_hit:
                # Never credit a favorable gap beyond the pre-existing limit.
                close(float(p['target']-s*c.slippage),i,time,'target')
        if position is None and order is not None:
            idx=order['idx'];q=order['signal'];s=int(q.side)
            if i>q.expiry_bar:
                mark(idx,'expired','EX.ORDER_EXPIRED');order=None
            elif daily_locked or equity<=0:
                mark(idx,'cancelled','EX.DAILY_LOSS' if daily_locked else 'EX.NO_EQUITY');order=None
            else:
                hit=r.high>=q.entry if s==1 else r.low<=q.entry
                if hit:
                    price=max(r.open,q.entry)+sp+c.slippage if s==1 else min(r.open,q.entry)-c.slippage
                    unit_risk=s*(price-q.stop)*c.point_value+c.slippage*c.point_value+2*c.commission_per_unit
                    planned=order['unit_risk'];budget=order['budget'];units=order['units']
                    if c.fill_risk_policy=='research_strict' and (not isfinite(unit_risk) or unit_risk<=0 or unit_risk>planned+1e-10*max(1,planned) or s*(q.target-price)<=0):
                        mark(idx,'rejected','EX.FILL_RISK_OR_TARGET');order=None
                    elif units<c.min_units or (c.fill_risk_policy=='research_strict' and units*unit_risk>budget+1e-8):
                        mark(idx,'rejected','EX.FILL_SIZE');order=None
                    else:
                        position=dict(signal_id=int(q.signal_id),setup=q.setup,side=s,entry_bar=i,entry_time=time,entry_price=float(price),stop=float(q.stop),initial_stop=float(q.stop),target=float(q.target),initial_target=float(q.target),units=units,initial_risk=planned/c.point_value,planned_risk_cash=units*planned,evidence=q.evidence,rule_ids=q.rule_ids)
                        mark(idx,'filled','EX.NEXT_BAR_STOP',i);order=None
                        # Intrabar path is unknown. Count an adverse stop on fill bar,
                        # defer favorable targets until the following bar.
                        if (r.low<=q.stop if s==1 else r.high+sp>=q.stop):
                            exitprice=q.stop-s*c.slippage
                            close(float(exitprice),i,time,'fill_bar_stop')
                        elif s*(q.target-price)<=0:
                            # Gap crossed the resting target before entry. Charge
                            # an immediate conservative target-level exit.
                            close(float(q.target-s*c.slippage),i,time,'entry_gap_beyond_target')
        if order is not None:
            q=order['signal'];s=int(q.side)
            premise=order.get('premise',{})
            premise_reason=None
            if premise:
                anchor=premise.get('anchor')
                break_level=premise.get('break_level')
                broken_anchor=anchor is not None and s*(r.close-float(anchor))<0
                broken_break=(break_level is not None and s*(r.close-float(break_level))<0)
                if broken_anchor:premise_reason='EX.PREMISE_ANCHOR_FAILED'
                elif broken_break:premise_reason='EX.PREMISE_BREAK_LEVEL_FAILED'
            if premise_reason is None and management_plan is not None:
                space_spec=premise.get('space_check')
                if isinstance(space_spec,dict):
                    obstacle=management_plan.iloc[i].instructions.get(s,{}).get('target')
                    if obstacle is None:
                        premise_reason='EX.PREMISE_SPACE_UNKNOWN'
                    else:
                        period=space_spec.get('average_bar_period')
                        avg=None
                        if type(period) is int and period in average_ranges:
                            avg=float(average_ranges[period].iloc[i])
                        if not isfinite(avg):
                            premise_reason='EX.PREMISE_SPACE_UNKNOWN'
                        else:
                            fill=q.entry+sp+c.slippage if s==1 else q.entry-c.slippage
                            exit_obstacle=float(obstacle)+(sp if s==-1 else 0)-s*c.slippage
                            if s*(exit_obstacle-fill)<space_spec.get('min_average_bar_space',1.)*avg:
                                premise_reason='EX.PREMISE_SPACE_FAILED'
            if premise_reason:
                mark(order['idx'],'cancelled',premise_reason);order=None
            elif r.low<=order['structural_stop'] if s==1 else r.high>=order['structural_stop']:
                mark(order['idx'],'cancelled','EX.STRUCTURE_INVALIDATED')
                order=None
            elif i>=q.expiry_bar:
                mark(order['idx'],'expired','EX.ORDER_EXPIRED')
                order=None
        if position is not None:
            p=position;s=p['side']
            if c.exit_on_opposite_strong and r.ready and strong(r,-s,sc):
                p['exit_next']=True
                p['exit_next_reason']='opposite_strong'
            if c.trail_structure and r.ready:
                proposed=float(r.low-sc.stop_buffer_atr*r.atr if s==1 else r.high+sc.stop_buffer_atr*r.atr+sp)
                if s*(proposed-p['stop'])>0 and s*(r.close-proposed)>0:
                    p['next_stop']=proposed
            # Closed-bar marked-to-market loss protection acts next bar.
            quote=r.close if s==1 else r.close+sp
            marked=equity+(s*(quote-p['entry_price'])*c.point_value-2*c.commission_per_unit)*p['units']
            if marked<=day_start*(1-c.daily_loss_fraction):
                daily_locked=True
                p['exit_next']=True
                p['exit_next_reason']='daily_loss'
        if position is not None and management_plan is not None:
            p=position;s=p["side"]
            instruction=management_plan.iloc[i].instructions.get(s,{})
            if instruction:
                applied=[]
                stop=instruction.get("stop")
                if stop is not None:
                    stop=float(stop)+(sp if s==-1 else 0.)
                    reference=p.get("next_stop",p["stop"])
                    if s*(stop-reference)>0:
                        if s*((r.close if s==1 else r.close+sp)-stop)>0:
                            p["next_stop"]=stop;applied.append("stop")
                        else:
                            if not p.get("exit_next"):
                                p["exit_next"]=True;p["exit_next_reason"]="management_stop_already_crossed"
                            applied.append("stop_already_crossed")
                original=p.get("initial_target",p["target"])
                target=instruction.get("target")
                target=original if target is None else float(target)+(sp if s==-1 else 0.)
                if s*(target-original)>0:
                    target=original
                quote=r.close if s==1 else r.close+sp
                if s*(target-quote)<=0:
                    if not p.get("exit_next"):
                        p["exit_next"]=True;p["exit_next_reason"]=str(instruction.get("reason") or "management_target_reached")
                    applied.append("target_reached")
                elif target!=p["target"]:
                    p["next_target"]=target;applied.append("target")
                if instruction.get("exit_next",False):
                    if not p.get("exit_next"):
                        p["exit_next"]=True;p["exit_next_reason"]=str(instruction.get("reason") or "management_exit")
                    applied.append("exit")
                if applied:
                    evidence=dict(p["evidence"])
                    history=list(evidence.get("management_events",()))
                    history.append(dict(bar=i,effective_bar=i+1,actions=tuple(applied),instruction=deepcopy(instruction)))
                    evidence["management_events"]=history;p["evidence"]=evidence
        for idx in by_bar.get(i,[]):
            q=signals.loc[idx]
            if position is not None or order is not None:
                mark(idx,'ignored','EX.ONE_POSITION_OR_ORDER');continue
            if daily_locked or equity<=0:
                mark(idx,'rejected','EX.DAILY_LOSS' if daily_locked else 'EX.NO_EQUITY');continue
            s=int(q.side)
            structural_stop=float(q.stop)
            if s == -1:
                q=q.copy()
                q['stop']=float(q.stop+sp)
                q['target']=float(q.target+sp)
            planned_entry=q.entry+sp+c.slippage if s==1 else q.entry-c.slippage
            risk=s*(planned_entry-q.stop)*c.point_value+c.slippage*c.point_value+2*c.commission_per_unit
            if s*(q.target-planned_entry)*c.point_value-c.slippage*c.point_value-2*c.commission_per_unit < sc.min_reward_risk*risk:
                mark(idx,'rejected','EX.COST_REWARD_RISK');continue
            budget=c.risk_cash if c.risk_cash is not None else equity*c.risk_fraction
            budget=min(budget,equity)
            if risk<=0 or not isfinite(risk):
                mark(idx,'rejected','EX.INVALID_RISK');continue
            units=min(c.max_units,floor((budget/risk)/c.unit_step)*c.unit_step)
            units=floor(units/c.unit_step)*c.unit_step
            if units<c.min_units:
                mark(idx,'rejected','EX.MIN_SIZE');continue
            signals.at[idx,'initial_risk']=risk/c.point_value
            premise={}
            ev=q.evidence if isinstance(q.evidence,dict) else {}
            anchor=ev.get('premise_anchor')
            if anchor is not None:
                premise['anchor']=anchor
            break_level=ev.get('premise_break_level')
            if break_level is not None:
                premise['break_level']=break_level
            space_spec=ev.get('pending_space_check')
            if isinstance(space_spec,dict):
                premise['space_check']=space_spec
            order=dict(idx=idx,signal=q.copy(),unit_risk=risk,budget=budget,units=units,structural_stop=structural_stop,premise=premise)
        if close_at_end and i==len(f)-1 and position is not None:
            p=position;s=p['side'];quote=r.close if s==1 else r.close+sp
            close(float(quote-s*c.slippage),i,time,'end_of_data')
    summary=dict(final_equity=equity,realized_pnl=equity-c.initial_equity,closed_trades=len(trades),open_position=position,pending_order=None if order is None else {'signal_id':int(order['signal'].signal_id),'expiry_bar':int(order['signal'].expiry_bar)},close_at_end=close_at_end)
    return pd.DataFrame(trades,columns=TRADE_COLUMNS),signals,summary
