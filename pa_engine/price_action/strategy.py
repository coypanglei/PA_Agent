"""Sequential, closed-bar state machines. No forward pivots or centered windows."""
import math
from .types import SIGNAL_COLUMNS, STATE_COLUMNS
import pandas as pd


def strong(row, side, c):
    return row.body >= c.strong_body and side*(row.close-row.open) > 0 and (row.close_position >= c.strong_close if side == 1 else row.close_position <= 1-c.strong_close)


def generate(f, c):
    states, signals, journal = [], [], []
    def log(i,time,setup,event,evidence):
        journal.append(dict(bar=i,time=time,setup=setup,event=event,evidence=dict(evidence),rule_ids=(setup.upper()+'.'+event.upper(),)))
    background, direction, candidate, count = 'transition', 0, '', 0
    breakout = None
    attempts = {1: None, -1: None}
    for i, (time, r) in enumerate(f.iterrows()):
        if not r.ready:
            states.append(dict(bar=i,time=time,background='transition',direction=0,candidate='warmup',candidate_count=0,breakout_bar=None,breakout_level=None,evidence={'ready':False},rule_ids=('BG.WARMUP',)))
            continue
        prev = f.iloc[i-1]
        new_break = 1 if r.close > r.previous_high+c.breakout_atr*r.atr and strong(r,1,c) else -1 if r.close < r.previous_low-c.breakout_atr*r.atr and strong(r,-1,c) else 0
        if new_break and (breakout is None or breakout['side'] != new_break):
            breakout = dict(side=new_break,bar=i,level=float(r.previous_high if new_break==1 else r.previous_low),width=float(r.previous_high-r.previous_low),follow=None)
            log(i,time,'breakout_pullback','armed',breakout)
        if breakout and i-breakout['bar'] > c.breakout_memory_bars:
            log(i,time,'breakout_pullback','expired',breakout)
            breakout = None
        if breakout and i>breakout['bar'] and breakout['side']*(r.close-breakout['level']) < -c.level_tolerance_atr*r.atr:
            log(i,time,'breakout_pullback','invalidated',breakout)
            breakout=None
        if breakout and i > breakout['bar'] and breakout['follow'] is None:
            s=breakout['side']
            if s*(r.close-breakout['level']) < -c.level_tolerance_atr*r.atr:
                breakout=None
            elif s*(r.close-r.open)>0 and r.body>=c.follow_body and s*(r.close-prev.close)>0:
                breakout['follow']=i
                log(i,time,'breakout_pullback','follow',breakout)
        slope_dir = 1 if r.ema_slope > c.ema_slope_atr else -1 if r.ema_slope < -c.ema_slope_atr else 0
        if new_break:
            proposed, proposed_dir='breakout',new_break
        elif breakout and breakout['follow'] is not None:
            proposed, proposed_dir='breakout',breakout['side']
        elif r.efficiency >= c.narrow_efficiency and r.overlap_mean <= c.narrow_overlap and slope_dir:
            proposed,proposed_dir='narrow_channel',slope_dir
        elif r.efficiency >= c.broad_efficiency and slope_dir:
            proposed,proposed_dir='broad_channel',slope_dir
        elif r.overlap_mean >= c.range_overlap and r.efficiency < c.broad_efficiency:
            proposed,proposed_dir='range',0
        else:
            proposed,proposed_dir='transition',0
        key=(proposed,proposed_dir)
        if key==candidate:
            count+=1
        else:
            candidate,count=key,1
        if new_break or count>=c.state_confirm_bars:
            background,direction=proposed,proposed_dir
        states.append(dict(bar=i,time=time,background=background,direction=direction,candidate=proposed,candidate_count=count,breakout_bar=breakout['bar'] if breakout else None,breakout_level=breakout['level'] if breakout else None,evidence={'efficiency':float(r.efficiency),'overlap':float(r.overlap_mean),'ema_slope':float(r.ema_slope),'follow_bar':breakout['follow'] if breakout else None},rule_ids=('BG.MEMORY','BG.'+background.upper())))
        def emit(setup,side,stop,evidence,rules,measured=None,entry_kind='breakout',target_basis=None):
            entry=float(r.high+c.entry_buffer_atr*r.atr if side==1 else r.low-c.entry_buffer_atr*r.atr)
            risk=side*(entry-stop)
            if not c.min_risk_atr*r.atr <= risk <= c.max_risk_atr*r.atr:
                return
            if background=='range':
                target=float((r.previous_high+r.previous_low)/2 if c.range_target=='midpoint' else r.previous_high if side==1 else r.previous_low)
            else:
                multiple=c.channel_target_r if background=='broad_channel' else c.trend_target_r
                target=entry+side*risk*multiple
                if measured is not None and side*(measured-entry)>0:
                    target=measured
            if side*(target-entry)<c.min_reward_risk*risk:
                log(i,time,setup,'rejected_reward',{'entry':entry,'stop':stop,'target':target})
                return
            if target_basis is None:
                target_basis='range' if background=='range' else ('measured_move' if measured is not None and side*(measured-entry)>0 else 'structure_R')
            evidence=dict(evidence,entry_kind=entry_kind,target_basis=target_basis)
            log(i,time,setup,'signal',evidence)
            signals.append(dict(signal_id=len(signals),bar=i,time=time,setup=setup,side=side,entry=entry,stop=float(stop),target=float(target),expiry_bar=i+c.order_lifetime_bars,background=background,evidence=evidence,rule_ids=tuple(rules),status='pending',status_reason='',fill_bar=None,initial_risk=float(risk)))
        if 'breakout_pullback' in c.enabled_setups and breakout and breakout['follow'] is not None and i>breakout['follow']:
            b=breakout;s=b['side'];level=b['level'];tol=c.level_tolerance_atr*r.atr
            test=(r.low<=level+tol and r.close>=level and strong(r,1,c)) if s==1 else (r.high>=level-tol and r.close<=level and strong(r,-1,c))
            if test:
                stop=min(r.low,prev.low)-c.stop_buffer_atr*r.atr if s==1 else max(r.high,prev.high)+c.stop_buffer_atr*r.atr
                measured_reference=level+s*b['width']*c.measured_move_fraction
                emit('breakout_pullback',s,stop,{'breakout_bar':b['bar'],'follow_bar':b['follow'],'test_bar':i,'level':level,'measured_move_reference':measured_reference,'premise_break_level':level},('BP.BREAK','BP.FOLLOW','BP.RETEST'),None,entry_kind='retest_stop',target_basis='structure_R')
                breakout=None
        if 'range_rejection' in c.enabled_setups and background=='range':
            width=r.previous_high-r.previous_low
            for s in (1,-1):
                boundary=r.previous_low if s==1 else r.previous_high
                failed=(r.low<boundary and r.close>boundary and r.close<=r.previous_low+width*c.range_edge_fraction) if s==1 else (r.high>boundary and r.close<boundary and r.close>=r.previous_high-width*c.range_edge_fraction)
                if failed and strong(r,s,c):
                    stop=r.low-c.stop_buffer_atr*r.atr if s==1 else r.high+c.stop_buffer_atr*r.atr
                    emit('range_rejection',s,stop,{'failed_boundary':float(boundary),'range_low':float(r.previous_low),'range_high':float(r.previous_high)},('RR.RANGE','RR.FAILED_BREAK','RR.STRONG_RETURN'))
        if 'second_entry' in c.enabled_setups:
            for s in (1,-1):
                a=attempts[s]
                allowed=background in ('breakout','narrow_channel','broad_channel') and direction==s
                expired=a and i-a['start']>c.setup_expiry_bars
                broken=a and s*(r.close-a['anchor']) < -c.second_entry_invalidation_atr*r.atr
                if not allowed or expired or broken:
                    if a: log(i,time,'second_entry','expired' if expired else 'invalidated',a)
                    attempts[s]=None
                    continue
                counter=s*(r.close-r.open)<0
                attempt=s*(r.close-r.open)>0 and (r.high>prev.high if s==1 else r.low<prev.low)
                if a is None and counter:
                    attempts[s]=dict(phase='pullback',start=i,extreme=float(r.low if s==1 else r.high),anchor=float(r.previous_low if s==1 else r.previous_high))
                    log(i,time,'second_entry','armed',attempts[s])
                elif a:
                    a['extreme']=min(a['extreme'],r.low) if s==1 else max(a['extreme'],r.high)
                    if a['phase']=='pullback' and attempt:
                        a.update(phase='first',first=i,first_price=float(r.close))
                        log(i,time,'second_entry','first',a)
                    elif a['phase']=='first' and counter and s*(a['first_price']-r.close)>=c.second_entry_leg_atr*r.atr:
                        a.update(phase='opposite',opposite=i)
                        log(i,time,'second_entry','opposite',a)
                    elif a['phase']=='opposite' and i>a['opposite'] and attempt and strong(r,s,c):
                        stop=a['extreme']-s*c.stop_buffer_atr*r.atr
                        emit('second_entry',s,stop,{'pullback_bar':a['start'],'first_attempt_bar':a['first'],'opposite_leg_bar':a['opposite'],'second_attempt_bar':i,'structure_anchor':a['anchor']},('SE.PULLBACK','SE.FIRST','SE.OPPOSITE_LEG','SE.SECOND'),entry_kind='pullback_stop',target_basis='structure_R')
                        attempts[s]=None
    return pd.DataFrame(signals,columns=SIGNAL_COLUMNS),pd.DataFrame(states,columns=STATE_COLUMNS),pd.DataFrame(journal,columns=['bar','time','setup','event','evidence','rule_ids'])
