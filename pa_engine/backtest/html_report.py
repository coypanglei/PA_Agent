"""Self-contained HTML pages: backtest report (kh-style dark + ECharts) and live reconcile.

Keeps the module-level helpers (fmt_ts, _num, _cls, cards, table, line_chart,
bar_chart, drawdown_series, trade_rows, _downsample, SIDE, page) so
reconcile.py and the tests keep working unchanged.

Charts use ECharts 5 from the same CDN as the KhQuant reference report; if the
script fails to load (offline), the classic inline-SVG charts are shown instead.
"""
from __future__ import annotations

import datetime as dt
import html
import json
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

CDN_ECHARTS = "https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"

CSS = """
:root{--bg:#15162a;--card:#1d1f3a;--card2:#232550;--border:#31335e;--text:#e6e8f2;--dim:#9aa0b8;--dim2:#6b7089;
--pos:#2ecc71;--neg:#e74c3c;--accent:#4fc3f7;--gold:#f1c40f;--purple:#b07df0}
*{box-sizing:border-box}
body{font-family:-apple-system,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif;margin:0;padding:22px;color:var(--text);background:
radial-gradient(1200px 500px at 80% -10%, rgba(79,195,247,.10), transparent 60%),
radial-gradient(900px 400px at 10% 0%, rgba(176,125,240,.08), transparent 60%), var(--bg)}
h1{font-size:22px;margin:0 0 6px;letter-spacing:.3px}
h2{font-size:16px;margin:26px 0 4px;padding-bottom:6px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:8px}
h2 .en{font-size:11px;color:var(--dim2);font-weight:400}
.sub{color:var(--dim);font-size:12.5px;line-height:1.7}
.cardwrap{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:10px;margin:14px 0 6px}
.card{border:1px solid var(--border);border-radius:10px;padding:10px 12px;background:linear-gradient(180deg,rgba(255,255,255,.03),transparent),var(--card)}
.card .k{font-size:11.5px;color:var(--dim)}
.card .v{font-size:17px;font-weight:700;margin-top:3px;font-variant-numeric:tabular-nums}
.pos{color:var(--pos)} .neg{color:var(--neg)} .dim{color:var(--dim2)}
.chart-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px;margin-top:12px}
.chart-box{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px 12px}
.chart-box h3{margin:2px 0 6px;font-size:13px;color:var(--dim);font-weight:600}
.echart{width:100%}
table{border-collapse:collapse;font-size:12px;margin-top:8px;width:100%;background:var(--card);border-radius:8px;overflow:hidden}
th,td{border-bottom:1px solid var(--border);padding:5px 9px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
th{background:var(--card2);color:var(--dim);font-weight:600;position:sticky;top:0;cursor:pointer;user-select:none}
th:hover{color:var(--accent)}
th.sorted{color:var(--accent)}
th.sorted::after{content:attr(data-arrow);margin-left:3px}
td.l,th.l{text-align:left}
tbody tr:hover{background:rgba(79,195,247,.06)}
tr.skip{opacity:.42}
.scroll{max-height:70vh;overflow:auto;border:1px solid var(--border);border-radius:8px;margin-top:8px}
.scroll table{margin-top:0;border-radius:0}
.note{font-size:12px;color:var(--dim);line-height:1.8}
.note li{margin:3px 0}
.note b{color:var(--text)}
svg text{font-size:11px;fill:var(--dim)}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0 2px}
.tab{padding:6px 14px;border:1px solid var(--border);border-radius:20px;cursor:pointer;font-size:12.5px;color:var(--dim);background:var(--card)}
.tab.active{background:var(--accent);border-color:var(--accent);color:#0b1420;font-weight:600}
.tab-content{display:none} .tab-content.active{display:block}
.funnel{margin-top:10px}
.fnum{display:inline-block;min-width:52px;text-align:right;font-weight:700;font-variant-numeric:tabular-nums}
.fbar{display:inline-block;height:14px;border-radius:4px;vertical-align:middle;margin:0 6px}
.frow{margin:7px 0;font-size:12.5px;color:var(--dim)}
.frow .flabel{display:inline-block;width:150px;color:var(--text)}
.bar{height:10px;border-radius:3px;background:var(--card2);position:relative;overflow:hidden}
.bar i{position:absolute;left:0;top:0;bottom:0;border-radius:3px}
.filterbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:10px 0 4px}
.filterbar select,.filterbar input{background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:5px 8px;font-size:12px}
.filterbar input{min-width:180px}
.filterbar input[type=date]{min-width:140px;color-scheme:dark}
.filterbar button{background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:5px 12px;cursor:pointer;font-size:12px}
.filterbar button:hover{border-color:var(--accent);color:var(--accent)}
#rangeHint{color:var(--accent);font-size:12px}
.pager{display:flex;gap:8px;align-items:center;margin:8px 0;font-size:12px;color:var(--dim)}
.pager button{background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:3px 10px;cursor:pointer;font-size:12px}
.pager button:disabled{opacity:.35;cursor:default}
.pager .pg{color:var(--accent);font-weight:700}
.footer{margin-top:26px;padding-top:12px;border-top:1px solid var(--border);color:var(--dim2);font-size:11.5px}
.modal-overlay{position:fixed;inset:0;background:rgba(10,11,24,.72);display:none;align-items:center;justify-content:center;z-index:100}
.modal-box{background:var(--card);border:1px solid var(--border);border-radius:12px;max-width:660px;width:92%;max-height:82vh;overflow:auto;padding:18px 22px;box-shadow:0 18px 60px rgba(0,0,0,.5)}
.modal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
.modal-head b{font-size:15px}
.modal-head button{background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;cursor:pointer;padding:2px 12px}
tbody tr{cursor:pointer}
table.detail{margin-top:0}
table.detail td{padding:4px 10px}
table.detail td.dim{color:var(--dim);width:130px}
#modalChart{width:100%;height:300px;margin:4px 0 12px;border-radius:8px;background:rgba(0,0,0,.18)}
"""

JS = """
const DATA = __DATA__;
let charts = [];
let chartById = {};
let rangeState = {from:null, to:null, syncing:false};
function ec(id, fn){ if(window.echarts){ const el=document.getElementById(id); if(el){ const c=echarts.init(el); chartById[id]=c; charts.push(c); fn(c);} } }
window.addEventListener('resize', ()=>{ charts.forEach(c=>c.resize()); });
function tooltipDark(){ return {backgroundColor:'#232550', borderColor:'#31335e', textStyle:{color:'#e6e8f2', fontSize:12}, axisPointer:{type:'cross', crossStyle:{color:'#6b7089'}}}; }
function axisDark(y0){ return {
  type:'time', axisLine:{lineStyle:{color:'#31335e'}}, axisLabel:{color:'#9aa0b8', fontSize:11, formatter:(v)=>fmtDate(v, y0)},
  splitLine:{show:false}, axisTick:{show:false}}; }
function fmtDate(ms, y0){ const d=new Date(ms+(y0||0)*3600000); const p=n=>String(n).padStart(2,'0'); return d.getFullYear()+'-'+p(d.getMonth()+1); }
function valAxis(name, color, form){ return {type:'value', name:name, nameTextStyle:{color:'#9aa0b8', fontSize:11}, axisLabel:{color:'#9aa0b8', fontSize:11, formatter:form}, splitLine:{lineStyle:{color:'rgba(49,51,94,.45)'}}}; }
function dzoom(idx){ return [{type:'inside', xAxisIndex:idx, filterMode:'none'},{type:'slider', xAxisIndex:idx, height:16, bottom:6, borderColor:'#31335e', backgroundColor:'#1d1f3a', fillerColor:'rgba(79,195,247,.15)', textStyle:{color:'#9aa0b8', fontSize:10}, filterMode:'none'}]; }
function takenTrades(){ return (DATA.trades||[]).filter(t=>!t.skip); }
function dayStr(ms){ const d=new Date(ms+(DATA.tz||0)*3600000); const p=n=>String(n).padStart(2,'0'); return d.getUTCFullYear()+'-'+p(d.getUTCMonth()+1)+'-'+p(d.getUTCDate()); }
function parseDay(s){ if(!s) return null; const [y,m,d]=s.split('-').map(Number); return Date.UTC(y,m-1,d) - (DATA.tz||0)*3600000; }
function fullRange(){
  const ts=takenTrades().map(t=>t.exitMs).filter(x=>x!=null);
  if(!ts.length && DATA.equity && DATA.equity.length) return {from:DATA.equity[0][0], to:DATA.equity[DATA.equity.length-1][0]+1};
  if(!ts.length) return {from:null, to:null};
  return {from:Math.min(...ts), to:Math.max(...ts)+1};
}
function filterTaken(from,to){
  return takenTrades().filter(t=>{
    const x=t.exitMs; if(x==null) return false;
    if(from!=null && x<from) return false;
    if(to!=null && x>=to) return false;
    return true;
  }).sort((a,b)=>a.exitMs-b.exitMs);
}
function buildSeries(rows){
  const start=rows.length && rows[0].eqBefore!=null ? rows[0].eqBefore : (DATA.startEquity||0);
  const eq=[[rows.length?rows[0].entryMs||rows[0].exitMs:0, +Number(start).toFixed(2)]];
  const cumR=[[eq[0][0],0]];
  let e=+start, cr=0, peak=e;
  const dd=[[eq[0][0],0]];
  rows.forEach(r=>{
    e += +r.pnl||0; cr += +r.r||0; peak=Math.max(peak,e);
    eq.push([r.exitMs, +e.toFixed(2)]);
    cumR.push([r.exitMs, +cr.toFixed(3)]);
    dd.push([r.exitMs, +(e-peak).toFixed(2)]);
  });
  return {eq, dd, cumR, start, end:e, totalR:cr};
}
function clipXY(pts, from, to){
  if(!pts||!pts.length) return pts||[];
  return pts.filter(p=> (from==null||p[0]>=from) && (to==null||p[0]<to));
}
function monthKey(ms){ const d=new Date(ms+(DATA.tz||0)*3600000); return d.getUTCFullYear()+'-'+String(d.getUTCMonth()+1).padStart(2,'0'); }
function buildMonth(rows){
  const m={};
  rows.forEach(r=>{ const k=monthKey(r.exitMs); if(!m[k]) m[k]={pnl:0,n:0}; m[k].pnl+=(+r.pnl||0); m[k].n++; });
  const keys=Object.keys(m).sort();
  return {bar:keys.map(k=>[k, +m[k].pnl.toFixed(2)]), heat:keys.map(k=>{const [y,mo]=k.split('-').map(Number); return [y,mo,+m[k].pnl.toFixed(2),m[k].n];})};
}
function histBins(vals, step){
  if(!vals.length) return [];
  const lo=Math.floor(Math.min(...vals)/step)*step, hi=Math.ceil(Math.max(...vals)/step)*step;
  const bins=[]; for(let x=lo;x<hi-1e-12;x+=step) bins.push([(+x.toFixed(2))+'' ,0]);
  vals.forEach(v=>{ const i=Math.min(bins.length-1, Math.max(0, Math.floor((v-lo)/step+1e-12))); bins[i][1]++; });
  return bins;
}
function fmtNum(v,d){ if(v==null||!isFinite(v)) return '-'; return Number(v).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d}); }
function cls(v){ return v>0?'pos':(v<0?'neg':''); }
function metricHTML(rows, ser){
  const n=rows.length, pnl=rows.map(r=>+r.pnl||0), rr=rows.map(r=>+r.r||0);
  const wins=pnl.filter(x=>x>0), losses=pnl.filter(x=>x<0);
  const net=pnl.reduce((a,b)=>a+b,0), start=ser.start, end=ser.end;
  const ret=start? net/start*100 : 0;
  const peak=[]; let p=start; ser.eq.forEach(x=>{ p=Math.max(p,x[1]); peak.push(p); });
  let maxDd=0, maxDdPct=0; ser.eq.forEach((x,i)=>{ const d=peak[i]-x[1]; if(d>maxDd){ maxDd=d; maxDdPct=peak[i]>0?d/peak[i]*100:0; } });
  let maxDdR=0, peakR=0, cr=0; rr.forEach(r=>{ cr+=r; peakR=Math.max(peakR,cr); maxDdR=Math.max(maxDdR, peakR-cr); });
  const winRate=n? wins.length/n : 0;
  const avgW=wins.length? wins.reduce((a,b)=>a+b,0)/wins.length : null;
  const avgL=losses.length? losses.reduce((a,b)=>a+b,0)/losses.length : null;
  const payoff=(avgW!=null && avgL)? avgW/(-avgL) : null;
  const pf=(wins.length && losses.length)? wins.reduce((a,b)=>a+b,0)/(-losses.reduce((a,b)=>a+b,0)) : null;
  const expR=n? rr.reduce((a,b)=>a+b,0)/n : null;
  const from=rangeState.from, to=rangeState.to;
  const weeks=(from!=null && to!=null)? Math.max((to-from)/(7*86400000), 1/7) : (DATA.weeks||1);
  const rPerWeek=ser.totalR/weeks, profitPerWeek=net/weeks;
  const lots=rows.map(r=>+r.lots||0), riskM=rows.map(r=>+(r['risk$']||0)), riskP=rows.map(r=>+(r['risk%']||0));
  const avgLots=n? lots.reduce((a,b)=>a+b,0)/n : null;
  const avgRisk=n? riskM.reduce((a,b)=>a+b,0)/n : null;
  const avgRiskPct=n? riskP.reduce((a,b)=>a+b,0)/n : null;
  const split=n? rows.filter(r=>(+r.tp1Lot||0)>0).length/n : 0;
  let streak=0,best=0; pnl.forEach(x=>{ streak=x<0?streak+1:0; best=Math.max(best,streak); });
  const card=(k,v,c)=>'<div class="card"><div class="k">'+esc(k)+'</div><div class="v '+(c||'')+'">'+esc(v)+'</div></div>';
  const a=[
    card('净利润', fmtNum(net,2), cls(net)),
    card('收益率', (ret>=0?'+':'')+fmtNum(ret,2)+'%', cls(ret)),
    card('期末净值', fmtNum(end,2), ''),
    card('最大回撤', fmtNum(maxDd,2)+' ('+fmtNum(maxDdPct,1)+'%)', maxDd?'neg':''),
    card('总收益 R', fmtNum(ser.totalR,1), cls(ser.totalR)),
    card('最大回撤 R', fmtNum(maxDdR,2), maxDdR?'neg':''),
    card('胜率', fmtNum(winRate*100,1)+'%', ''),
    card('盈亏比(均盈/均亏)', payoff==null?'-':fmtNum(payoff,3), ''),
    card('利润因子', pf==null?'-':fmtNum(pf,3), cls((pf||1)-1)),
    card('每笔期望', expR==null?'-':((expR>=0?'+':'')+fmtNum(expR,3)+'R'), cls(expR)),
    card('每周 R', fmtNum(rPerWeek,2), cls(rPerWeek)),
    card('平均盈利 / 亏损', (avgW==null?'-':fmtNum(avgW,2))+' / '+(avgL==null?'-':fmtNum(avgL,2)), ''),
    card('最大单笔盈 / 亏', (pnl.length?fmtNum(Math.max(...pnl),2):'-')+' / '+(pnl.length?fmtNum(Math.min(...pnl),2):'-'), ''),
    card('交易笔数', String(n), ''),
    card('每周利润', fmtNum(profitPerWeek,2), cls(profitPerWeek)),
    card('平均手数', avgLots==null?'-':fmtNum(avgLots,3), ''),
    card('平均风险金额', avgRisk==null?'-':(fmtNum(avgRisk,2)+'（'+fmtNum(avgRiskPct,2)+'%）'), ''),
    card('能拆 TP1 的比例', fmtNum(split*100,0)+'%', ''),
    card('最大连亏', String(best), ''),
  ];
  return '<div class="cardwrap">'+a.join('')+'</div>';
}
function setEquityOption(c, eq, from, to){
  const series=[
    {name:'净值', type:'line', data:eq, step:'end', showSymbol:false, lineStyle:{width:1.8, color:'#4fc3f7'}, itemStyle:{color:'#4fc3f7'}, yAxisIndex:0, areaStyle:{color:'rgba(79,195,247,.08)'}},
  ];
  const hold=clipXY(DATA.hold, from, to); if(hold.length) series.push({name:'黄金持有', type:'line', data:hold, showSymbol:false, lineStyle:{width:1.3, color:'#f39c12', type:'dashed', opacity:.9}, itemStyle:{color:'#f39c12'}, yAxisIndex:0});
  const yAxis=[ valAxis('净值', '#4fc3f7', (v)=>v>=1000? (v/1000).toFixed(1)+'k' : v.toFixed(0)) ];
  const price=clipXY(DATA.price, from, to);
  if(price.length){ series.push({name:DATA.symbol||'价格', type:'line', data:price, showSymbol:false, lineStyle:{width:1.1, color:'#f1c40f', opacity:.85}, itemStyle:{color:'#f1c40f'}, yAxisIndex:1}); yAxis.push(Object.assign(valAxis('价格', '#f1c40f'), {position:'right', splitLine:{show:false}})); }
  c.setOption({
    backgroundColor:'transparent',
    tooltip:Object.assign(tooltipDark(), {trigger:'axis', formatter:(ps)=>{const arr=Array.isArray(ps)?ps:[ps]; return arr.map(p=>p.marker+' '+(p.seriesName||'')+': '+((p.value&&p.value[1]!=null)?Number(p.value[1]).toFixed(2):'-')).join('<br/>');}}),
    legend:{top:4, textStyle:{color:'#9aa0b8', fontSize:11}, data:series.map(s=>s.name)},
    grid:[{left:56, right:56, top:34, bottom:56}],
    xAxis:axisDark(DATA.tz), yAxis:yAxis, dataZoom:dzoom(0), series:series,
  }, {notMerge:true});
}
function setDdOption(c, dd){ c.setOption({ backgroundColor:'transparent', tooltip:Object.assign(tooltipDark(), {trigger:'axis'}), grid:[{left:56, right:14, top:20, bottom:48}], xAxis:axisDark(DATA.tz), yAxis:valAxis('回撤$', '#e74c3c'), dataZoom:dzoom(0), series:[{name:'回撤', type:'line', data:dd, showSymbol:false, lineStyle:{width:1.2, color:'#e74c3c'}, itemStyle:{color:'#e74c3c'}, areaStyle:{color:'rgba(231,76,60,.25)'}}]}, {notMerge:true}); }
function setCumOption(c, cumR){ c.setOption({ backgroundColor:'transparent', tooltip:Object.assign(tooltipDark(), {trigger:'axis'}), grid:[{left:56, right:14, top:20, bottom:48}], xAxis:axisDark(DATA.tz), yAxis:valAxis('R'), dataZoom:dzoom(0), series:[{name:'累计R', type:'line', data:cumR, showSymbol:false, lineStyle:{width:1.6, color:'#b07df0'}, itemStyle:{color:'#b07df0'}, markLine:{silent:true, symbol:'none', lineStyle:{color:'#6b7089', type:'dashed', width:1}, data:[{yAxis:0}]}}]}, {notMerge:true}); }
function setHeatOption(c, heat){
  if(!heat.length){ c.clear(); return; }
  const years=[...new Set(heat.map(x=>x[0]))].sort();
  const months=Array.from({length:12},(_,i)=>i+1);
  const maxA=Math.max(...heat.map(x=>Math.abs(x[2])),1);
  c.setOption({ backgroundColor:'transparent', tooltip:{position:'top', backgroundColor:'#232550', borderColor:'#31335e', textStyle:{color:'#e6e8f2', fontSize:12}, formatter:p=>p.data[2].toFixed(2)+'$  ('+p.data[3]+'笔)'}, grid:{left:40, right:10, top:10, bottom:40}, xAxis:{type:'category', data:months, splitArea:{show:true}, axisLine:{lineStyle:{color:'#31335e'}}, axisLabel:{color:'#9aa0b8', fontSize:11}}, yAxis:{type:'category', data:years, splitArea:{show:true}, axisLine:{lineStyle:{color:'#31335e'}}, axisLabel:{color:'#9aa0b8', fontSize:11}}, visualMap:{min:-maxA, max:maxA, calculable:true, orient:'horizontal', left:'center', bottom:0, textStyle:{color:'#9aa0b8', fontSize:11}, inRange:{color:['#e74c3c','#1d1f3a','#2ecc71']}}, series:[{type:'heatmap', data:heat.map(x=>[x[1], x[0], x[2], x[3]]), label:{show:true, color:'#e6e8f2', fontSize:10, formatter:p=>p.data[2].toFixed(0)}}]}, {notMerge:true});
}
function setMonthOption(c, bar){
  if(!bar.length){ c.clear(); return; }
  const colors=bar.map(x=>x[1]>=0?'#2ecc71':'#e74c3c');
  c.setOption({ backgroundColor:'transparent', tooltip:Object.assign(tooltipDark(), {trigger:'axis', axisPointer:{type:'shadow'}}), grid:[{left:56, right:14, top:16, bottom:56}], xAxis:{type:'category', data:bar.map(x=>x[0]), axisLine:{lineStyle:{color:'#31335e'}}, axisLabel:{color:'#9aa0b8', fontSize:10, rotate:45}, axisTick:{show:false}}, yAxis:valAxis('盈亏$', null), dataZoom:[{type:'inside', xAxisIndex:0},{type:'slider', xAxisIndex:0, height:14, bottom:10, borderColor:'#31335e', backgroundColor:'#1d1f3a', fillerColor:'rgba(79,195,247,.15)'}], series:[{name:'月度盈亏', type:'bar', data:bar.map(x=>x[1]), itemStyle:{color:p=>colors[p.dataIndex]}, barMaxWidth:18}]}, {notMerge:true});
}
function setHistOption(id, bins, color){
  const c=chartById[id]; if(!c) return;
  if(!bins.length){ c.clear(); return; }
  c.setOption({ backgroundColor:'transparent', tooltip:Object.assign(tooltipDark(), {trigger:'axis', axisPointer:{type:'shadow'}}), grid:[{left:40, right:10, top:16, bottom:40}], xAxis:{type:'category', data:bins.map(x=>x[0]), axisLine:{lineStyle:{color:'#31335e'}}, axisLabel:{color:'#9aa0b8', fontSize:10, rotate:45}, axisTick:{show:false}}, yAxis:valAxis('笔数', null), series:[{type:'bar', data:bins.map(x=>x[1]), itemStyle:{color}, barMaxWidth:16}]}, {notMerge:true});
}
function applyRange(from, to, {fromZoom}={}){
  rangeState.from=from; rangeState.to=to;
  const rows=filterTaken(from,to);
  const ser=buildSeries(rows);
  const box=document.getElementById('metricCards'); if(box) box.innerHTML=metricHTML(rows, ser);
  const hint=document.getElementById('rangeHint');
  if(hint) hint.textContent = (from!=null&&to!=null) ? (dayStr(from)+' ~ '+dayStr(to-1)+' · '+rows.length+' 笔 · '+fmtNum(ser.totalR,1)+'R') : '';
  const fi=document.getElementById('rangeFrom'), ti=document.getElementById('rangeTo');
  if(fi && document.activeElement!==fi) fi.value = from!=null ? dayStr(from) : '';
  if(ti && document.activeElement!==ti) ti.value = to!=null ? dayStr(to-1) : '';
  if(chartById.eqChart) setEquityOption(chartById.eqChart, ser.eq, from, to);
  if(chartById.ddChart) setDdOption(chartById.ddChart, ser.dd);
  if(chartById.cumRChart) setCumOption(chartById.cumRChart, ser.cumR);
  const mb=buildMonth(rows);
  if(chartById.heatChart) setHeatOption(chartById.heatChart, mb.heat);
  if(chartById.monthChart) setMonthOption(chartById.monthChart, mb.bar);
  setHistOption('rHist', histBins(rows.map(r=>+r.r||0), 0.25), '#4fc3f7');
  tradeState.fromMs=from; tradeState.toMs=to; tradeState.page=0; if(typeof renderTrades==='function') renderTrades();
  if(!fromZoom && chartById.eqChart && from!=null && to!=null && ser.eq.length){
    rangeState.syncing=true;
    try{
      const xs=ser.eq.map(p=>p[0]); const lo=Math.min(...xs), hi=Math.max(...xs);
      const span=Math.max(hi-lo,1);
      chartById.eqChart.dispatchAction({type:'dataZoom', start:0, end:100});
    } finally { rangeState.syncing=false; }
  }
}
function initEquity(){
  const d = DATA.equity; if(!d || !d.length) return;
  ec('eqChart', c=>{
    setEquityOption(c, d, null, null);
    c.on('datazoom', ()=>{
      if(rangeState.syncing) return;
      const opt=c.getOption(); const dz=(opt.dataZoom||[]).find(z=>z.startValue!=null||z.start!=null) || (opt.dataZoom||[])[1] || (opt.dataZoom||[])[0];
      if(!dz) return;
      let from=dz.startValue, to=dz.endValue;
      if(from==null || to==null){
        const xs=d.map(p=>p[0]); const lo=Math.min(...xs), hi=Math.max(...xs);
        from = lo + (hi-lo)*((dz.start||0)/100);
        to = lo + (hi-lo)*((dz.end||100)/100);
      }
      applyRange(+from, +to+1, {fromZoom:true});
    });
  });
}
function initDrawdown(){ const d=DATA.dd; if(!d||!d.length) return; ec('ddChart', c=>setDdOption(c,d)); }
function initCumR(){ const d=DATA.cumR; if(!d||!d.length) return; ec('cumRChart', c=>setCumOption(c,d)); }
function initHeat(){ const d=DATA.heat; if(!d||!d.length) return; ec('heatChart', c=>setHeatOption(c,d)); }
function initMonthBar(){ const d=DATA.monthBar; if(!d||!d.length) return; ec('monthChart', c=>setMonthOption(c,d)); }
function initHist(){
  if(!DATA.rHist || !DATA.rHist.length) return;
  ec('rHist', c=>setHistOption('rHist', DATA.rHist, '#4fc3f7'));
  if(DATA.maeHist && DATA.maeHist.length) ec('maeHist', c=>setHistOption('maeHist', DATA.maeHist, '#e74c3c'));
  if(DATA.mfeHist && DATA.mfeHist.length) ec('mfeHist', c=>setHistOption('mfeHist', DATA.mfeHist, '#2ecc71'));
}
function initRangeBar(){
  const fr=fullRange();
  const fi=document.getElementById('rangeFrom'), ti=document.getElementById('rangeTo'), rs=document.getElementById('rangeReset');
  if(fi && fr.from!=null){ fi.min=dayStr(fr.from); fi.max=dayStr(fr.to-1); }
  if(ti && fr.from!=null){ ti.min=dayStr(fr.from); ti.max=dayStr(fr.to-1); }
  const applyInputs=()=>{
    let from=parseDay(fi && fi.value), to=parseDay(ti && ti.value);
    if(to!=null) to += 86400000;
    if(from==null && to==null){ const f=fullRange(); applyRange(f.from, f.to); return; }
    applyRange(from, to);
  };
  if(fi) fi.onchange=applyInputs; if(ti) ti.onchange=applyInputs;
  if(rs) rs.onclick=()=>{ if(fi) fi.value=''; if(ti) ti.value=''; const f=fullRange(); applyRange(f.from, f.to); };
}

function pct(v){ return v==null?'-':(v*100).toFixed(1)+'%'; }
function esc(s){ return String(s).replace(/[&<>"']/g, m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }
function renderGroup(){
  const tabs=document.querySelectorAll('.tab');
  tabs.forEach(t=>t.onclick=()=>{
    tabs.forEach(x=>x.classList.remove('active'));
    t.classList.add('active');
    document.querySelectorAll('.tab-content').forEach(x=>x.classList.remove('active'));
    const key=t.dataset.tab;
    const pane=document.getElementById('tab-'+key);
    if(pane){ pane.classList.add('active'); buildGroupTable(key); }
  });
  if(tabs.length){ tabs[0].onclick(); }
}
function buildGroupTable(key){
  const rows = DATA.groups[key] || [];
  const pane=document.getElementById('tab-'+key);
  if(!pane) return;
  const total=rows.reduce((s,r)=>s+(r.n||0),0);
  let h='<table><thead><tr><th class="l">组</th><th>笔数</th><th>胜率</th><th>每笔R</th><th>总R</th><th>PF</th><th>占比</th></tr></thead><tbody>';
  rows.forEach(r=>{
    const share=r.n&&total? (r.n/total*100).toFixed(1)+'%':'-';
    h+='<tr>'
      +'<td class="l">'+esc(r.name)+'</td>'
      +'<td>'+r.n+'</td>'
      +'<td class="'+(r.win>=0.5?'pos':'neg')+'">'+pct(r.win)+'</td>'
      +'<td class="'+(r.exp>=0?'pos':'neg')+'">'+(r.exp==null?'-':r.exp.toFixed(3))+'</td>'
      +'<td class="'+(r.totalR>=0?'pos':'neg')+'">'+(r.totalR==null?'-':r.totalR.toFixed(2))+'</td>'
      +'<td>'+(r.pf==null?'-':r.pf.toFixed(2))+'</td>'
      +'<td><div class="bar" style="min-width:60px"><i style="width:'+Math.min(parseFloat(share)||0,100)+'%;background:'+(r.exp>=0?'#4fc3f7':'#e74c3c')+'"></i></div></td>'
      +'</tr>';
  });
  h+='</tbody></table>';
  pane.innerHTML=h;
  makeSortable(pane.querySelector('table'));
}
function numVal(t){ return parseFloat(String(t).replace(/[,%]/g,'')); }
function makeSortable(table){
  if(!table) return;
  const tbody=table.querySelector('tbody');
  if(!tbody) return;
  table.querySelectorAll('th').forEach(th=>{
    th.onclick=()=>{
      const idx=Array.from(th.parentNode.children).indexOf(th);
      const asc=th.dataset.sort!=='asc';
      th.dataset.sort=asc?'asc':'desc';
      table.querySelectorAll('th').forEach(x=>{ if(x!==th){ x.classList.remove('sorted'); delete x.dataset.sort; delete x.dataset.arrow; }});
      th.classList.add('sorted'); th.dataset.arrow=asc?'▲':'▼';
      const rows=Array.from(tbody.querySelectorAll('tr'));
      rows.sort((a,b)=>{
        const av=a.children[idx]?.textContent||'', bv=b.children[idx]?.textContent||'';
        const an=numVal(av), bn=numVal(bv);
        if(!isNaN(an)&&!isNaN(bn)) return asc? an-bn : bn-an;
        return asc? av.localeCompare(bv) : bv.localeCompare(av);
      });
      rows.forEach(r=>tbody.appendChild(r));
    };
  });
}

let tradeState={setup:'',side:'',exit:'',skip:'',q:'',page:0,per:60,fromMs:null,toMs:null};
const TRADE_COLS=[['#','#'],['signal','信号时间'],['entry','成交时间'],['exit','平仓时间'],['setup','setup'],['side','方向'],['entryP','入场'],['sl','止损'],['tp1','TP1'],['tpRemote','远端'],['lots','手数'],['tp1Lot','TP1平'],['risk$','风险$'],['risk%','风险%'],['notional','名义金额'],['margin','保证金'],['lev','实际杠杆'],['exitR','出场'],['be','保本'],['tp1P','TP1部分出场'],['runner','剩余出场'],['pnl','盈亏$'],['r','R'],['eq','平仓后净值'],['skip','跳过']];
const TRADE_TEXT={'#':false,'signal':true,'entry':true,'exit':true,'setup':true,'side':true,'exitR':true,'skip':true,'be':false};
function initTrades(){
  const bind=(id,setter)=>{ const el=document.getElementById(id); if(el) el.onchange=e=>{ tradeState[setter]=e.target.value; tradeState.page=0; renderTrades(); }; };
  bind('fSetup','setup'); bind('fSide','side'); bind('fExit','exit'); bind('fSkip','skip');
  const q=document.getElementById('fQ'); if(q) q.oninput=e=>{ tradeState.q=e.target.value.trim().toLowerCase(); tradeState.page=0; renderTrades(); };
  renderTrades();
}
function fmtT(v){ return v==null||v===''?'-':(typeof v==='number'?v.toFixed(2):v); }
function renderTrades(){
  let rows=DATA.trades;
  const st=tradeState;
  if(st.fromMs!=null) rows=rows.filter(r=>r.exitMs==null||r.exitMs>=st.fromMs);
  if(st.toMs!=null) rows=rows.filter(r=>r.exitMs==null||r.exitMs<st.toMs);
  if(st.setup) rows=rows.filter(r=>r.setup===st.setup);
  if(st.side) rows=rows.filter(r=>r.side===st.side);
  if(st.exit) rows=rows.filter(r=>r.exitR===st.exit);
  if(st.skip==='ok') rows=rows.filter(r=>!r.skip);
  else if(st.skip==='skip') rows=rows.filter(r=>!!r.skip);
  if(st.q) rows=rows.filter(r=>TRADE_COLS.some(c=>String(r[c[0]]||'').toLowerCase().includes(st.q)));
  const total=rows.length;
  const pages=Math.max(1,Math.ceil(total/st.per));
  if(st.page>=pages) st.page=0;
  const pageRows=rows.slice(st.page*st.per,(st.page+1)*st.per);
  const tbody=document.getElementById('tradeBody');
  tbody.innerHTML='';
  pageRows.forEach(r=>{
    const tr=document.createElement('tr');
    if(r.skip) tr.className='skip';
    tr.innerHTML=''
      +'<td>'+r.num+'</td>'
      +'<td class="l">'+esc(r.signal||'')+'</td>'
      +'<td class="l">'+esc(r.entry||'')+'</td>'
      +'<td class="l">'+esc(r.exit||'')+'</td>'
      +'<td class="l">'+esc(r.setup||'')+'</td>'
      +'<td class="l">'+esc(r.side||'')+'</td>'
      +'<td>'+fmtT(r.entryP)+'</td>'
      +'<td>'+fmtT(r.sl)+'</td>'
      +'<td>'+fmtT(r.tp1)+'</td>'
      +'<td>'+fmtT(r.tpRemote)+'</td>'
      +'<td>'+(r.lots==null?'-':r.lots.toFixed(2))+'</td>'
      +'<td>'+(r.tp1Lot==null?'-':r.tp1Lot.toFixed(2))+'</td>'
      +'<td>'+(r['risk$']==null?'-':r['risk$'].toFixed(0))+'</td>'
      +'<td>'+(r['risk%']==null?'-':r['risk%'].toFixed(2))+'</td>'
      +'<td>'+(r.notional==null?'-':r.notional.toFixed(0))+'</td>'
      +'<td>'+(r.margin==null?'-':r.margin.toFixed(0))+'</td>'
      +'<td>'+(r.lev==null?'-':r.lev.toFixed(1))+'</td>'
      +'<td class="l">'+esc(r.exitR||'')+'</td>'
      +'<td class="'+(r.be?'pos':'dim')+'">'+(r.be?'✓':'')+'</td>'
      +'<td>'+fmtT(r.tp1P)+'</td>'
      +'<td>'+fmtT(r.runner)+'</td>'
      +'<td class="'+(r.pnl>=0?'pos':'neg')+'">'+(r.pnl==null?'-':(r.pnl>0?'+':'')+r.pnl.toFixed(2))+'</td>'
      +'<td class="'+(r.r>=0?'pos':'neg')+'">'+(r.r==null?'-':(r.r>0?'+':'')+r.r.toFixed(2))+'</td>'
      +'<td>'+(r.eq==null?'-':r.eq.toFixed(0))+'</td>'
      +'<td class="l">'+esc(r.skip||'')+'</td>';
    tr.onclick=()=>showDetail(r);
    tbody.appendChild(tr);
  });
  const head=document.getElementById('tradeHead');
  head.innerHTML=TRADE_COLS.map(c=>'<th class="'+(TRADE_TEXT[c[0]]?'l':'')+'" data-k="'+c[0]+'">'+c[1]+'</th>').join('');
  makeSortable(document.getElementById('tradeTable'));
  const pg=document.getElementById('pageInfo');
  pg.innerHTML='共 <b class="pg">'+total+'</b> 笔，第 <b class="pg">'+(st.page+1)+'</b> / '+pages+' 页';
  document.getElementById('pagePrev').disabled=st.page===0;
  document.getElementById('pageNext').disabled=st.page>=pages-1;
}
function pageMove(d){ tradeState.page+=d; renderTrades(); }
function showDetail(r){
  const rows=[
    ['#', r.num],['信号ID', r.signalId],['交易ID', r.tradeId],
    ['信号时间', r.signal],['成交时间', r.entry],['平仓时间', r.exit],
    ['setup', r.setup],['方向', r.side],['出场原因', r.exitR],
    ['入场', r.entryP],['止损', r.sl],['TP1', r.tp1],['远端TP', r.tpRemote],
    ['手数', r.lots],['TP1平', r.tp1Lot],['风险$', r['risk$']],['风险%', r['risk%']],
    ['名义金额', r.notional],['保证金', r.margin],['实际杠杆', r.lev],
    ['保本(TP1后)', r.be?'✓':'-'],['TP1部分出场价', r.tp1P],['剩余出场价', r.runner],
    ['盈亏$', r.pnl],['R', r.r],['平仓后净值', r.eq],['跳过原因', (r.skip||'-')]
  ];
  const body=document.getElementById('modalBody');
  body.innerHTML='<table class="detail"><tbody>'+rows.map(x=>'<tr><td class="l dim">'+esc(x[0])+'</td><td>'+esc(x[1]==null?'-':x[1])+'</td></tr>').join('')+'</tbody></table>';
  const m=document.getElementById('modal');
  if(m) m.style.display='flex';
  renderModalChart(r);
}
function fmtHM(ms){ const d=new Date(ms+DATA.tz*3600000); const p=n=>(n<10?'0':'')+n; return p(d.getUTCHours())+':'+p(d.getUTCMinutes()); }
function renderModalChart(r){
  const cv=document.getElementById('modalChart');
  if(!cv) return;
  if(window._intradayChart){ try{ window._intradayChart.dispose(); }catch(e){} window._intradayChart=null; }
  const kd=(DATA.kdays||{})[r.ky];
  if(!kd || typeof window.echarts==='undefined' || !window.echarts.init){ cv.style.display='none'; return; }
  cv.style.display='block';
  const ch=window.echarts.init(cv);
  window._intradayChart=ch;
  const times=kd.t.map(fmtHM);
  const pts=[], ml=[];
  (r.km||[]).forEach(function(mm){ const idx=mm[0], pr=mm[1], kind=mm[2], label=mm[3];
    if(kind==='B'||kind==='X'){
      const buy=kind==='B';
      pts.push({ coord:[idx,pr], symbol:'arrow', symbolSize:15, symbolRotate: buy?0:180,
        symbolOffset:[0, buy?'-40%':'40%'],
        itemStyle:{ color: buy?'#e74c3c':'#2ecc71' },
        label:{ show:true, position: buy?'bottom':'top', color: buy?'#e74c3c':'#2ecc71', fontSize:10, fontWeight:'bold', formatter: function(){ return (buy?'开 ':'平 ')+pr; }, distance:4 } });
    } else if(kind==='T'){
      pts.push({ coord:[idx,pr], symbol:'circle', symbolSize:9,
        itemStyle:{ color:'#f1c40f', borderColor:'#15162a', borderWidth:1 },
        label:{ show:true, position:'top', color:'#f1c40f', fontSize:10, fontWeight:'bold', formatter: function(){ return 'TP1平 '+pr; }, distance:4 } });
    } else {
      ml.push({ yAxis:pr, name:label||kind });
    }
  });
  const ohlc=kd.o.map(function(_,i){ return [kd.o[i], kd.c[i], kd.l[i], kd.h[i]]; });
  ch.setOption({
    tooltip:{ trigger:'axis', axisPointer:{ type:'cross' } },
    grid:{ left:8, right:10, top:22, bottom:26, containLabel:true },
    xAxis:{ type:'category', data:times, axisLabel:{ color:'#9aa0b8', fontSize:10 } },
    yAxis:{ scale:true, splitLine:{ lineStyle:{ color:'#2a2a4a' } }, axisLabel:{ color:'#9aa0b8', fontSize:10 } },
    series:[{
      type:'candlestick', data:ohlc,
      itemStyle:{ color:'#e74c3c', color0:'#2ecc71', borderColor:'#e74c3c', borderColor0:'#2ecc71' },
      markPoint:{ data:pts },
      markLine:{ symbol:'none', silent:true,
        lineStyle:{ type:'dashed', width:1, opacity:.7 },
        label:{ formatter:function(p){ return p.name; }, color:'#f1c40f', fontSize:10, position:'insideEndTop' },
        data:ml }
    }],
    dataZoom:[{ type:'inside' }],
    backgroundColor:'transparent',
  });
}
function closeModal(){ const m=document.getElementById('modal'); if(m) m.style.display='none'; if(window._intradayChart){ try{ window._intradayChart.dispose(); }catch(e){} window._intradayChart=null; } }
window.addEventListener('load', ()=>{ const m=document.getElementById('modal'); if(m) m.onclick=e=>{ if(e.target===m) closeModal(); }; });

function funnelHTML(){
  const f=DATA.funnel||{placed:0,filled:0,cancelled:{},blocked:{},vetoed:{}};
  const parts=[];
  const cat=(label,n,color,sub)=>{
    const w=n&&f.placed?Math.max(n/f.placed*100,1):0;
    parts.push('<div class="frow"><span class="flabel">'+esc(label)+'</span><span class="fnum">'+n+'</span>'
      +'<span class="fbar" style="width:'+w+'%;background:'+color+'"></span>'+esc(sub||'')+'</div>');
  };
  cat('信号放置', f.placed, '#4fc3f7', '');
  cat('实际成交', f.filled, '#2ecc71', '('+(f.placed? (f.filled/f.placed*100).toFixed(1):'-')+'%)');
  const canc=f.cancelled, canTotal=(canc.replaced||0)+(canc.expired||0)+(canc.invalidated||0);
  cat('取消', canTotal, '#f1c40f', '改单'+(canc.replaced||0)+' · 过期'+(canc.expired||0)+' · 失效'+(canc.invalidated||0));
  const blk=f.blocked, blkTotal=(blk.total_risk_limit||0)+(blk.max_concurrent||0)+(blk.consecutive_losses||0);
  cat('被风控拦截', blkTotal, '#e67e22', '总敞口'+(blk.total_risk_limit||0)+' · 并发'+(blk.max_concurrent||0)+' · 连亏'+(blk.consecutive_losses||0));
  const veto=f.vetoed, vetoTotal=Object.values(veto||{}).reduce((a,b)=>a+(b||0),0);
  cat('被过滤否决', vetoTotal, '#e74c3c', Object.entries(veto||{}).map(([k,v])=>k+'='+v).join(' · '));
  return parts.join('');
}

window.addEventListener('load', ()=>{
  if(window.echarts){
    document.querySelectorAll('.svg-fallback').forEach(el=>el.style.display='none');
    initEquity(); initDrawdown(); initCumR(); initHeat(); initMonthBar(); initHist();
  } else {
    document.querySelectorAll('.echart').forEach(el=>el.style.display='none');
  }
  const fb=document.getElementById('funnelBox'); if(fb) fb.innerHTML=funnelHTML();
  renderGroup();
  initTrades();
  initRangeBar();
});
"""


def fmt_ts(ms, tz_hours: float = 8.0) -> str:
    if ms is None or (isinstance(ms, float) and np.isnan(ms)):
        return ""
    return (dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc) + dt.timedelta(hours=tz_hours)).strftime("%Y-%m-%d %H:%M")


def _num(v, digits: int = 2, signed: bool = False) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    if isinstance(v, (int, np.integer)) and not signed:
        return str(v)
    s = f"{float(v):+,.{digits}f}" if signed else f"{float(v):,.{digits}f}"
    return s


def _cls(v) -> str:
    try:
        return "pos" if float(v) > 0 else ("neg" if float(v) < 0 else "")
    except (TypeError, ValueError):
        return ""


def cards(items: Iterable[tuple[str, str, str]]) -> str:
    return '<div class="cardwrap">' + "".join(
        f'<div class="card"><div class="k">{html.escape(k)}</div><div class="v {c}">{html.escape(v)}</div></div>'
        for k, v, c in items) + "</div>"


def table(df: pd.DataFrame, *, left: Sequence[str] = (), signed: Sequence[str] = (), digits: dict | None = None,
          scroll: bool = False) -> str:
    digits = digits or {}
    head = "".join(f'<th class="{"l" if c in left else ""}">{html.escape(str(c))}</th>' for c in df.columns)
    rows = []
    for rec in df.itertuples(index=False):
        tds = []
        for c, v in zip(df.columns, rec):
            if c in left or isinstance(v, str):
                tds.append(f'<td class="l">{html.escape("" if v is None else str(v))}</td>')
            else:
                txt = _num(v, digits.get(c, 2), signed=c in signed)
                tds.append(f'<td class="{_cls(v) if c in signed else ""}">{txt}</td>')
        rows.append("<tr>" + "".join(tds) + "</tr>")
    body = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    return f'<div class="scroll">{body}</div>' if scroll else body


def line_chart(series: list[tuple[str, str, np.ndarray, np.ndarray]], *, width: int = 1100, height: int = 300,
               tz_hours: float = 8.0, y_label: str = "", zero_line: bool = False, area_below: bool = False) -> str:
    """Fallback SVG (used when ECharts is unreachable). series: (name, color, x_ms, y)."""
    series = [s for s in series if len(s[2])]
    if not series:
        return "<p class='sub'>无数据</p>"
    pad_l, pad_r, pad_t, pad_b = 70, 20, 14, 30
    xs = np.concatenate([s[2] for s in series]).astype(float)
    ys = np.concatenate([s[3] for s in series]).astype(float)
    x0, x1 = xs.min(), xs.max() if xs.max() > xs.min() else xs.min() + 1
    y0, y1 = float(ys.min()), float(ys.max())
    if zero_line:
        y0, y1 = min(y0, 0.0), max(y1, 0.0)
    if y1 == y0:
        y1 = y0 + 1
    span = y1 - y0
    y0, y1 = y0 - span * 0.05, y1 + span * 0.05
    W, H = width - pad_l - pad_r, height - pad_t - pad_b

    def X(v):
        return pad_l + (v - x0) / (x1 - x0) * W

    def Y(v):
        return pad_t + (y1 - v) / (y1 - y0) * H

    parts = [f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;height:auto">']
    for k in range(6):
        v = y0 + (y1 - y0) * k / 5
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#31335e"/>')
        parts.append(f'<text x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:,.1f}</text>')
    for k in range(5):
        v = x0 + (x1 - x0) * k / 4
        label = fmt_ts(v, tz_hours)[:10]
        parts.append(f'<text x="{X(v):.1f}" y="{height - 10}" text-anchor="middle">{label}</text>')
    if zero_line and y0 < 0 < y1:
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#8c959f" stroke-dasharray="4 3"/>')
    for name, color, x, y in series:
        pts = " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in zip(x.astype(float), y.astype(float)))
        if area_below:
            base = Y(max(y0, 0.0)) if y0 < 0 else Y(y0)
            parts.append(f'<polygon points="{X(float(x[0])):.1f},{base:.1f} {pts} {X(float(x[-1])):.1f},{base:.1f}" fill="{color}" opacity="0.18"/>')
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1.6"/>')
    lx = width - pad_r - 12 - sum(14 + 12 * len(s[0]) + 16 for s in series)
    for name, color, _, _ in series:
        parts.append(f'<rect x="{lx}" y="{pad_t + 2}" width="10" height="10" fill="{color}"/>'
                     f'<text x="{lx + 14}" y="{pad_t + 11}">{html.escape(name)}</text>')
        lx += 14 + 12 * len(name) + 16
    parts.append("</svg>")
    if y_label:
        return f"<div class='sub'>{html.escape(y_label)}</div>" + "".join(parts)
    return "".join(parts)


def bar_chart(labels: Sequence[str], values: Sequence[float], *, width: int = 1100, height: int = 220) -> str:
    """Fallback SVG monthly P&L bars."""
    if not len(values):
        return "<p class='sub'>无数据</p>"
    pad_l, pad_r, pad_t, pad_b = 70, 20, 10, 40
    W, H = width - pad_l - pad_r, height - pad_t - pad_b
    vmax = max(max(values), 0.0)
    vmin = min(min(values), 0.0)
    if vmax == vmin:
        vmax = vmin + 1

    def Y(v):
        return pad_t + (vmax - v) / (vmax - vmin) * H

    bw = W / len(values)
    parts = [f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;height:auto">',
             f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#8c959f"/>']
    for k in range(5):
        v = vmin + (vmax - vmin) * k / 4
        parts.append(f'<text x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>')
    step = max(1, len(labels) // 14)
    for k, (lab, v) in enumerate(zip(labels, values)):
        x = pad_l + k * bw + bw * 0.15
        y, h = (Y(v), Y(0) - Y(v)) if v >= 0 else (Y(0), Y(v) - Y(0))
        color = "#2ecc71" if v >= 0 else "#e74c3c"
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw * 0.7:.1f}" height="{max(h, 0.5):.1f}" fill="{color}">'
                     f'<title>{html.escape(lab)}: {v:,.2f}</title></rect>')
        if k % step == 0:
            parts.append(f'<text x="{x + bw * 0.35:.1f}" y="{height - 22}" text-anchor="middle">{html.escape(lab)}</text>')
    parts.append("</svg>")
    return "".join(parts)


SIDE = {1: "多", -1: "空"}


def drawdown_series(equity: np.ndarray) -> np.ndarray:
    return equity - np.maximum.accumulate(equity)


def trade_rows(m: pd.DataFrame, tz_hours: float) -> pd.DataFrame:
    """Same shape/columns as before; the backtest page renders via JS instead."""
    t = m.sort_values(["exit_ts", "signal_id"]).reset_index(drop=True)
    for col in t.columns:
        if col in ("signal_ts", "exit_ts", "entry_ts", "trade_id", "signal_id", "setup", "side",
                   "exit_reason", "regime", "zone_id"):
            continue
        t[col] = pd.to_numeric(t[col], errors="ignore") if t[col].dtype != object else t[col]
    for col in ("entry", "init_sl", "tp1", "tp_remote", "lots", "partial_lots", "risk_money",
                "risk_pct_actual", "notional", "margin", "pnl", "equity_after", "r", "mae_r",
                "mfe_r", "bars_held", "tp1_frac", "tp1_exit", "runner_exit", "equity_before"):
        if col in t.columns:
            t[col] = pd.to_numeric(t[col], errors="coerce")
    return pd.DataFrame({
        "#": np.arange(1, len(t) + 1),
        "信号时间": [fmt_ts(x, tz_hours) for x in t["signal_ts"]],
        "成交时间": [fmt_ts(x, tz_hours) for x in t["entry_ts"]],
        "平仓时间": [fmt_ts(x, tz_hours) for x in t["exit_ts"]],
        "setup": t["setup"],
        "方向": [SIDE.get(int(s), "?") for s in t["side"]],
        "入场": t["entry"].round(2),
        "止损": t["init_sl"].round(2),
        "TP1": t["tp1"].astype(float).round(2),
        "远端": t["tp_remote"].astype(float).round(2),
        "手数": t["lots"],
        "TP1平": t["partial_lots"],
        "风险$": t["risk_money"],
        "风险%": t["risk_pct_actual"],
        "名义金额": t["notional"].round(0),
        "保证金": t["margin"],
        "实际杠杆": t["eff_leverage"],
        "出场": t["exit_reason"],
        "保本": t.get("pre_be") if "pre_be" in t else False,
        "TP1部分出场": t["tp1_exit"].astype(float).round(2),
        "剩余出场": t["runner_exit"].astype(float).round(2),
        "盈亏$": t["pnl"],
        "R": t["r"].round(3),
        "平仓后净值": t["equity_after"],
        "跳过": t["skipped"],
    })


def _downsample(x: np.ndarray, y: np.ndarray, max_n: int = 1800) -> tuple[np.ndarray, np.ndarray]:
    n = len(x)
    if n <= max_n:
        return x.astype(float), y.astype(float)
    idx = np.linspace(0, n - 1, max_n).astype(int)
    return x.astype(float)[idx], y.astype(float)[idx]


def _hist(values: np.ndarray, edges: np.ndarray) -> list[list]:
    counts, _ = np.histogram(values, bins=edges)
    labels = [f"{edges[i]:.1f}~{edges[i+1]:.1f}" for i in range(len(edges) - 1)]
    return [[l, int(c)] for l, c in zip(labels, counts)]


def _build_kctx(bars, tz_hours: float):  # bars: BarFrame-like with ts/open/high/low/close
    ts = np.asarray(bars.ts, float)
    off = tz_hours * 3600000.0
    dayn = np.floor((ts + off) / 86400000.0).astype(np.int64)
    uniq = np.unique(dayn)
    idx = {int(d): (int(np.searchsorted(dayn, d, "left")), int(np.searchsorted(dayn, d, "right"))) for d in uniq}
    return {"ts": ts, "open": np.asarray(bars.open, float), "high": np.asarray(bars.high, float),
            "low": np.asarray(bars.low, float), "close": np.asarray(bars.close, float),
            "off": off, "idx": idx}


def render_backtest(summary: dict, m: pd.DataFrame, metrics: dict, month: pd.DataFrame, *, cfg, tz_hours: float,
                    params_note: str = "", price_ms: np.ndarray | None = None,
                    price_close: np.ndarray | None = None, price_symbol: str = "XAUUSD",
                    bars=None) -> str:
    o = summary["overall"]
    per = summary["period"]
    taken = m[m["skipped"] == ""].sort_values("exit_ts")
    if len(taken):
        x = np.concatenate(([taken["entry_ts"].min()], taken["exit_ts"].to_numpy(float)))
        eq = cfg.start_equity + np.concatenate(([0.0], taken["pnl"].cumsum().to_numpy(float)))
        cum_r = np.concatenate(([0.0], taken["r"].cumsum().to_numpy(float)))
        dd = drawdown_series(eq)
    else:
        x = np.array([0.0]); eq = np.array([float(cfg.start_equity)]); cum_r = np.array([0.0]); dd = np.array([0.0])
    mt = metrics
    pf = mt["profit_factor"]

    eq_pts = [[int(t), round(float(v), 2)] for t, v in zip(x.astype(float), eq)]
    dd_pts = [[int(t), round(float(v), 2)] for t, v in zip(x.astype(float), dd)]
    cumr_pts = [[int(t), round(float(v), 3)] for t, v in zip(x.astype(float), cum_r)]
    price_pts = None
    hold_pts = None
    if price_ms is not None and price_close is not None and len(price_ms) and len(price_close):
        px, py = _downsample(np.asarray(price_ms, float), np.asarray(price_close, float), 3600)
        price_pts = [[int(t), round(float(v), 3)] for t, v in zip(px, py)]
        # Gold buy-and-hold, rescaled to the account's starting equity so the two curves
        # are directly comparable: what the same money would have done just holding gold.
        p0 = float(py[0]) if len(py) else 0.0
        if p0 > 0:
            hold_pts = [[int(t), round(cfg.start_equity * float(v) / p0, 2)] for t, v in zip(px, py)]

    px_arr = np.asarray([p_[0] for p_ in hold_pts], float) if hold_pts else np.array([])
    hold_arr = np.asarray([p_[1] for p_ in hold_pts], float) if hold_pts else np.array([])
    heat = []
    if len(month) and "month" in month.columns:
        for rec in month.itertuples(index=False):
            yy, mm = str(rec.month).split("-")
            heat.append([int(yy), int(mm), round(float(rec.pnl), 2), int(rec.trades)])
    month_bar = [[str(rec.month)[2:], round(float(rec.pnl), 2)] for rec in month.itertuples(index=False)] if len(month) else []

    r_vals = taken["r"].astype(float).to_numpy() if len(taken) else np.array([])
    mae_vals = taken["mae_r"].astype(float).to_numpy() if len(taken) and "mae_r" in taken else np.array([])
    mfe_vals = taken["mfe_r"].astype(float).to_numpy() if len(taken) and "mfe_r" in taken else np.array([])
    r_edges = np.arange(-3.0, 4.25, 0.5)
    mae_edges = np.arange(-3.0, 0.51, 0.25)
    mfe_edges = np.arange(0.0, 3.01, 0.25)
    r_hist = _hist(r_vals, r_edges) if len(r_vals) else []
    mae_hist = _hist(mae_vals[mae_vals >= -3.0], mae_edges) if len(mae_vals) else []
    mfe_hist = _hist(mfe_vals[mfe_vals <= 3.0], mfe_edges) if len(mfe_vals) else []

    def _grp(key: str):
        out = []
        for row in summary.get(key, []):
            name = (row.get("setup") or row.get("regime") or row.get("side_name")
                    or row.get("session") or row.get("exit_reason") or "?")
            out.append({"name": name, "n": row.get("n", 0), "win": row.get("win_rate"),
                        "exp": row.get("expectancy_r"), "totalR": row.get("total_r"), "pf": row.get("pf")})
        return out

    groups = {
        "setup": _grp("by_setup"), "regime": _grp("by_regime"), "side": _grp("by_side"),
        "session": _grp("by_session"), "exit": _grp("by_exit"),
    }

    kdays: dict = {}
    kctx = _build_kctx(bars, tz_hours) if bars is not None and getattr(bars, "ts", None) is not None and len(bars.ts) else None

    trows = []
    t = m.sort_values(["exit_ts", "signal_id"]).reset_index(drop=True)
    for rec in t.itertuples(index=False):
        skip = str(getattr(rec, "skipped", "") or "")
        ky = ""
        km = []
        if kctx is not None and skip == "":
            et = getattr(rec, "entry_ts", None)
            if et is not None:
                d = int(np.floor((float(et) + kctx["off"]) / 86400000.0))
                rng = kctx["idx"].get(d)
                if rng is not None:
                    si, ei = rng
                    if ei - si > 400:
                        si = ei - 400
                    if ei - si >= 2:
                        ky = (dt.datetime(1970, 1, 1) + dt.timedelta(days=d)).strftime("%Y-%m-%d")
                        if ky not in kdays:
                            seg = kctx["ts"][si:ei]
                            kdays[ky] = {"t": seg.astype(int).tolist(),
                                         "o": kctx["open"][si:ei].round(3).tolist(),
                                         "h": kctx["high"][si:ei].round(3).tolist(),
                                         "l": kctx["low"][si:ei].round(3).tolist(),
                                         "c": kctx["close"][si:ei].round(3).tolist()}
                        else:
                            seg = kctx["ts"][si:ei]
                        nseg = ei - si
                        hh = kctx["high"][si:ei]
                        ll = kctx["low"][si:ei]
                        sd = int(getattr(rec, "side", 1) or 1)
                        i0 = max(0, min(int(np.searchsorted(seg, float(et), "left")), nseg - 1))

                        def _hit(price: float, start: int) -> int:
                            """First bar at/after start whose range reaches price (long: high>=p, short: low<=p)."""
                            for j in range(max(0, start), nseg):
                                if sd > 0:
                                    if hh[j] >= price:
                                        return j
                                elif ll[j] <= price:
                                    return j
                            return nseg - 1

                        def _touch(price: float, start: int) -> int:
                            """First bar whose [low,high] contains price, else fall back to _hit."""
                            for j in range(max(0, start), nseg):
                                if ll[j] - 1e-9 <= price <= hh[j] + 1e-9:
                                    return j
                            return _hit(price, start)

                        en_p = getattr(rec, "entry", None)
                        if en_p is not None and not np.isnan(float(en_p)):
                            km.append([i0, round(float(en_p), 4), "B", "开"])
                        t1 = getattr(rec, "tp1", None)
                        tp1_px = getattr(rec, "tp1_exit", None)
                        run_px = getattr(rec, "runner_exit", None)
                        frac = getattr(rec, "tp1_frac", 0.0) or 0.0
                        tp1_i = None
                        # TP1 partial exit: only when a real split happened (price differs from runner leg)
                        if (t1 is not None and tp1_px is not None and frac > 0
                                and not np.isnan(float(t1)) and not np.isnan(float(tp1_px))
                                and (run_px is None or np.isnan(float(run_px))
                                     or abs(float(tp1_px) - float(run_px)) > 0.01)):
                            tp1_i = _hit(float(t1), i0)
                            km.append([tp1_i, round(float(tp1_px), 4), "T", "TP1平"])
                        xt = getattr(rec, "exit_ts", None)
                        ex_p = run_px if (run_px is not None and not np.isnan(float(run_px))) else tp1_px
                        if xt is not None and ex_p is not None and not np.isnan(float(ex_p)):
                            xd = int(np.floor((float(xt) + kctx["off"]) / 86400000.0))
                            if xd == d:
                                start = i0 if tp1_i is None else tp1_i
                                i1 = _touch(float(ex_p), start)
                                if i1 >= nseg:
                                    i1 = nseg - 1
                                km.append([i1, round(float(ex_p), 4), "X", "平"])
                        for lbl, pr in (("SL", getattr(rec, "init_sl", None)), ("TP1", t1),
                                        ("远端", getattr(rec, "tp_remote", None))):
                            if pr is not None and not np.isnan(float(pr)):
                                km.append([0, round(float(pr), 4), "L", lbl])
        trows.append({
            "num": len(trows) + 1,
"signalId": str(getattr(rec, "signal_id", "") or ""),
"tradeId": str(getattr(rec, "trade_id", "") or ""),
            "signal": fmt_ts(getattr(rec, "signal_ts", None), tz_hours),
            "entry": fmt_ts(getattr(rec, "entry_ts", None), tz_hours),
            "exit": fmt_ts(getattr(rec, "exit_ts", None), tz_hours),
            "setup": str(getattr(rec, "setup", "") or ""),
            "side": SIDE.get(int(getattr(rec, "side", 1)), "?"),
            "entryP": _f(getattr(rec, "entry", None)), "sl": _f(getattr(rec, "init_sl", None)),
            "tp1": _f(getattr(rec, "tp1", None)), "tpRemote": _f(getattr(rec, "tp_remote", None)),
            "lots": _f(getattr(rec, "lots", None)), "tp1Lot": _f(getattr(rec, "partial_lots", None)),
            "risk$": _f(getattr(rec, "risk_money", None)), "risk%": _f(getattr(rec, "risk_pct_actual", None)),
            "notional": _f(getattr(rec, "notional", None)), "margin": _f(getattr(rec, "margin", None)),
            "lev": _f(getattr(rec, "eff_leverage", None)), "exitR": str(getattr(rec, "exit_reason", "") or ""),
            "be": bool(getattr(rec, "pre_be", False)) if hasattr(rec, "pre_be") else False,
            "tp1P": _f(getattr(rec, "tp1_exit", None)), "runner": _f(getattr(rec, "runner_exit", None)),
            "pnl": _f(getattr(rec, "pnl", None)), "r": _f(getattr(rec, "r", None)),
            "eq": _f(getattr(rec, "equity_after", None)),
            "eqBefore": _f(getattr(rec, "equity_before", None)),
            "entryMs": int(getattr(rec, "entry_ts")) if pd.notna(getattr(rec, "entry_ts", None)) else None,
            "exitMs": int(getattr(rec, "exit_ts")) if pd.notna(getattr(rec, "exit_ts", None)) else None,
            "skip": skip, "ky": ky, "km": km,
        })

    data = {
        "tz": tz_hours, "symbol": price_symbol, "equity": eq_pts, "dd": dd_pts, "cumR": cumr_pts,
        "price": price_pts, "hold": hold_pts, "heat": heat, "monthBar": month_bar,
        "rHist": r_hist, "maeHist": mae_hist, "mfeHist": mfe_hist,
        "groups": groups, "trades": trows, "funnel": summary["funnel"], "kdays": kdays,
        "startEquity": float(cfg.start_equity), "weeks": float(per.get("weeks") or 1),
        "riskPct": float(cfg.risk_pct),
    }
    js = JS.replace("__DATA__", json.dumps(data, ensure_ascii=False))

    # annualised CAGR over the actual report period (calendar-day based)
    try:
        import datetime as _dt
        _d0 = _dt.date.fromisoformat(per["start"]); _d1 = _dt.date.fromisoformat(per["end"])
        _yrs = max((_d1 - _d0).days / 365.25, 0.08)
        _cagr = ((mt["end_equity"] / cfg.start_equity) ** (1.0 / _yrs) - 1.0) * 100
    except Exception:
        _cagr = float("nan")

    f = summary["funnel"]
    canc = f.get("cancelled", {}); blk = f.get("blocked", {}); veto = f.get("vetoed", {})

    body = [
        f"<h1>回测报告 · {html.escape(price_symbol)} <span class='sub'>{summary['params_version']} ({summary['params_sha'][:10]})</span></h1>",
        f"<div class='sub'>{per['start']} .. {per['end']}，{per['weeks']} 周，{per['bars']} 根 M15；"
        f"初始资金 {cfg.start_equity:,.0f}，每单风险 {cfg.risk_pct}% {'复利' if cfg.compound else '固定'}；"
        f"M1 子 K 覆盖 {summary['m1_coverage']:.0%}；运行 {summary.get('runtime_s', 0):.1f}s{('；' + html.escape(params_note)) if params_note else ''}</div>",
        "<div class='filterbar' id='rangeBar'>"
        "<span class='sub'>区间</span>"
        "<input type='date' id='rangeFrom' title='开始日期（北京时间）'>"
        "<span class='sub'>至</span>"
        "<input type='date' id='rangeTo' title='结束日期（北京时间，含当天）'>"
        "<button type='button' id='rangeReset'>全部</button>"
        "<span id='rangeHint'></span>"
        "<span class='sub'>也可拖动下方净值图滑块</span>"
        "</div>",
        "<div id='metricCards'>",
        cards([
            ("净利润", _num(mt["net_profit"], signed=True), _cls(mt["net_profit"])),
            ("收益率", f"{mt['return_pct']:+.2f}%", _cls(mt["return_pct"])),
            ("年化 CAGR", f"{_cagr:+.2f}%" if _cagr == _cagr else "-", _cls(_cagr)),
            ("期末净值", _num(mt["end_equity"]), ""),
            ("最大回撤", f"{mt['max_dd_money']:,.2f} ({mt.get('dd_pct_at_max_money', mt['max_dd_pct']):.1f}%)",
             "neg" if mt["max_dd_money"] else ""),
            ("最大回撤 %", f"{mt['max_dd_pct']:.2f}%", "neg" if mt["max_dd_pct"] else ""),
            ("总收益 R", f"{o['total_r']:,.1f}", _cls(o["total_r"])),
            ("最大回撤 R", _num(o["max_dd_r"]), "neg" if o["max_dd_r"] else ""),
            ("胜率", f"{(mt['win_rate'] or 0) * 100:.1f}%", ""),
            ("盈亏比(均盈/均亏)", _num(mt["payoff_ratio"], 3), ""),
            ("利润因子", _num(pf, 3), _cls((pf or 1) - 1)),
            ("每笔期望", f"{o['expectancy_r']:+.3f}R" if o["expectancy_r"] is not None else "", _cls(o["expectancy_r"])),
            ("每周 R", _num(o["r_per_week"], signed=True), _cls(o["r_per_week"])),
            ("平均盈利 / 亏损", f"{_num(mt['avg_win'])} / {_num(mt['avg_loss'])}", ""),
            ("最大单笔盈 / 亏", f"{_num(mt['largest_win'])} / {_num(mt['largest_loss'])}", ""),
            ("交易笔数", f"{mt['trades']}（跳过 {mt['skipped']}）", ""),
            ("每周利润", _num(mt["profit_per_week"], signed=True), _cls(mt["profit_per_week"])),
            ("平均手数", _num(mt["avg_lots"], 3), ""),
            ("平均风险金额", f"{_num(mt['avg_risk_money'])}（{_num(mt['avg_risk_pct'], 2)}%）", ""),
            ("能拆 TP1 的比例", f"{(mt['split_share'] or 0) * 100:.0f}%", ""),
            ("最大连亏", str(mt["max_consecutive_losses"]), ""),
            ("单笔实际风险 p99 / 最高", f"{_num(mt.get('risk_pct_p99'), 2)}% / {_num(mt.get('risk_pct_max'), 2)}%",
             "neg" if (mt.get("risk_pct_max") or 0) > 1.5 * cfg.risk_pct else ""),
            ("最高同时在场初始风险", f"{_num(mt.get('max_open_risk_pct'), 2)}%", ""),
        ]),
        cards([
            ("账户杠杆", f"1:{mt['leverage']:.0f}", ""),
            ("平均单笔名义金额", _num(mt["avg_notional"], 0), ""),
            ("平均单笔保证金", _num(mt["avg_margin"]), ""),
            ("最高保证金占用", f"{_num(mt['max_margin_used'])}（{_num(mt['max_margin_pct'], 1)}%）", ""),
            ("最低保证金比例", f"{_num(mt['min_margin_level'], 0)}%", "neg" if (mt["min_margin_level"] or 1e9) < 300 else ""),
            ("实际杠杆 平均/最高", f"{_num(mt['avg_eff_leverage'])}x / {_num(mt['max_eff_leverage'])}x", ""),
            ("因保证金不足跳过", str(mt["skipped_margin"]), "neg" if mt["skipped_margin"] else ""),
            ("MAE 中位 / MFE 中位", f"{_num(summary.get('mae_mfe', {}).get('mae_r_median'), 2)} / {_num(summary.get('mae_mfe', {}).get('mfe_r_median'), 2)}", ""),
            ("MFE≥1R 比例", f"{(summary.get('mae_mfe', {}).get('mfe_ge_1r_frac') or 0) * 100:.0f}%", ""),
        ]),
        "</div>",
    ]

    body += [
        "<h2>净值曲线 / 价格 <span class='en'>equity &amp; price · 选日期或拖动滑块，指标同步</span></h2>",
        f"<div class='chart-box'><div id='eqChart' class='echart' style='height:430px'></div>"
        f"<div class='svg-fallback'>{line_chart([('净值', '#4fc3f7', x, eq)] + ([('黄金持有', '#f39c12', px_arr, hold_arr)] if hold_pts else []), tz_hours=tz_hours, y_label='账户货币')}</div></div>",
        "<div class='chart-row'>",
        f"<div class='chart-box'><h3>回撤</h3><div id='ddChart' class='echart' style='height:250px'></div>"
        f"<div class='svg-fallback'>{line_chart([('回撤', '#e74c3c', x, dd)], height=160, tz_hours=tz_hours, area_below=True)}</div></div>",
        f"<div class='chart-box'><h3>累计 R</h3><div id='cumRChart' class='echart' style='height:250px'></div>"
        f"<div class='svg-fallback'>{line_chart([('累计 R', '#b07df0', x, cum_r)], height=160, tz_hours=tz_hours, zero_line=True)}</div></div>",
        "</div>",
    ]
    if len(month):
        body += [
            "<div class='chart-row'>",
            f"<div class='chart-box'><h3>月度盈亏热力图（年份 × 月份）</h3><div id='heatChart' class='echart' style='height:300px'></div>"
            "<div class='svg-fallback sub'>离线时无热力图</div></div>",
            f"<div class='chart-box'><h3>月度盈亏</h3><div id='monthChart' class='echart' style='height:300px'></div>"
            f"<div class='svg-fallback'>{bar_chart(list(month['month']), list(month['pnl'].astype(float)))}</div></div>",
            "</div>",
        ]
    if len(r_vals):
        body += [
            "<h2>收益分布 <span class='en'>R / MAE / MFE</span></h2>",
            "<div class='chart-row'>",
            "<div class='chart-box'><h3>单笔 R 分布</h3><div id='rHist' class='echart' style='height:230px'></div>"
            f"<div class='svg-fallback'>{bar_chart([h[0] for h in r_hist], [h[1] for h in r_hist], height=230)}</div></div>",
            "<div class='chart-box'><h3>MAE 分布（最大不利浮亏）</h3><div id='maeHist' class='echart' style='height:230px'></div>"
            f"<div class='svg-fallback'>{bar_chart([h[0] for h in mae_hist], [h[1] for h in mae_hist], height=230)}</div></div>",
            "<div class='chart-box'><h3>MFE 分布（最大有利浮盈）</h3><div id='mfeHist' class='echart' style='height:230px'></div>"
            f"<div class='svg-fallback'>{bar_chart([h[0] for h in mfe_hist], [h[1] for h in mfe_hist], height=230)}</div></div>",
            "</div>",
        ]

    tabs = [("setup", "按 setup"), ("regime", "按 regime"), ("side", "按方向"), ("session", "按时段"), ("exit", "按出场原因")]
    body += [
        "<h2>分组统计 <span class='en'>点表头排序</span></h2>",
        "<div class='tabs'>" + "".join(f"<span class='tab' data-tab='{k}'>{t}</span>" for k, t in tabs) + "</div>",
    ]
    for k, _t in tabs:
        body.append(f"<div class='tab-content' id='tab-{k}'></div>")

    body += [
        "<h2>信号漏斗 <span class='en'>放置 → 成交 → 取消 / 拦截 / 否决</span></h2>",
        "<div class='chart-box'><div id='funnelBox' style='padding:4px 8px'></div></div>",
    ]

    if len(month):
        body += ["<h2>月度明细</h2>",
                 table(month.rename(columns={"month": "月份", "trades": "笔数", "win_rate": "胜率", "pnl": "盈亏$", "r": "R"}),
                       left=["月份"], signed=["盈亏$", "R"], digits={"胜率": 3})]

    body += [
        "<h2>逐笔明细 <span class='en'>可按列排序 / 过滤 / 搜索 · 北京时间按平仓排序</span></h2>",
        "<div class='filterbar'>",
        "<select id='fSetup'><option value=''>setup: 全部</option>"
        + "".join(f"<option>{html.escape(s)}</option>" for s in sorted({r['setup'] for r in trows}))
        + "</select>",
        "<select id='fSide'><option value=''>方向: 全部</option><option>多</option><option>空</option></select>",
        "<select id='fExit'><option value=''>出场: 全部</option>"
        + "".join(f"<option>{html.escape(s)}</option>" for s in sorted({r['exitR'] for r in trows if r['exitR']}))
        + "</select>",
        "<select id='fSkip'><option value=''>状态: 全部</option><option value='ok'>仅成交</option><option value='skip'>仅跳过</option></select>",
        "<input id='fQ' placeholder='搜索…（信号/价格/原因）'>",
        "</div>",
        "<div class='scroll'><table id='tradeTable'><thead id='tradeHead'></thead><tbody id='tradeBody'></tbody></table></div>",
        "<div class='pager'><button id='pagePrev' onclick='pageMove(-1)'>‹ 上一页</button>"
        "<span id='pageInfo'></span><button id='pageNext' onclick='pageMove(1)'>下一页 ›</button></div>",
        "<div id='modal' class='modal-overlay'><div class='modal-box'><div class='modal-head'><b>交易详情 <span class='dim' style='font-weight:400;font-size:12px'>点击空白处或 ✕ 关闭</span></b><button onclick='closeModal()'>✕</button></div><div id='modalChart' style='display:none'></div><div id='modalBody'></div></div></div>",
    ]

    body += ["<h2>口径说明</h2><ul class='note'>",
             "<li>价格是券商 bid K 线，多单按 ask = bid + 点差成交；止损单成交另加 0.02 ATR 滑点；跳空穿过止损按开盘价成交。</li>",
             "<li>同一根 K 线内先后顺序未知时按最坏情况：成交那根只检查止损；止损和止盈在同一根里都碰到算止损。有 M1 数据的区间按 M1 逐根回放。</li>",
             f"<li>手数用实盘同一个函数：按开仓前已实现净值的 {cfg.risk_pct}% 算，向下取整到 0.01；"
             f"不够拆时在 {cfg.max_overshoot} 倍风险内补到 0.02 手，补不了就整单不拆；最小手数风险超标的信号记为“跳过”，不计盈亏。</li>",
             "<li>TP1 部分按 TP1 价格平，剩余部分按其实际出场价（保本、追踪、远端止盈、21:00 收盘平仓）计算。</li>",
             f"<li>R = 盈亏 ÷ 初始风险；表里的 R 来自回测（按 {int(cfg.tp1_frac * 100)}% 比例），金额按实际手数比例计算，两者在手数取整时会有小差。"
             f"佣金 {cfg.commission_per_lot}/手；隔夜利息未计（21:00 前全部平仓）。</li>",
             "<li>风控（并发 3 单、总敞口 3R、日亏 4R、连亏 4 笔）在回测里按 R 执行，被拦截的信号不出现在明细里（见漏斗）。</li>",
             f"<li>杠杆 1:{cfg.leverage:.0f}：保证金 = 手数 × 合约 100 盎司 × 入场价 ÷ 杠杆。手数按止损风险算，杠杆不改变每笔盈亏，"
             "只决定占用多少保证金；同时持仓的保证金超过可用净值时该笔记为“跳过”。实际杠杆 = 同时持仓的名义金额合计 ÷ 净值。</li></ul>",
    ]
    body += [f"<div class='footer'>PA Agent · 回测报告 v{summary['params_version']} · 生成于 {dt.datetime.now():%Y-%m-%d %H:%M} · "
             "离线时图表自动回退为静态图（需联网加载 ECharts）</div>"]

    return page(f"回测 {summary['params_version']} {per['start']}..{per['end']}", "".join(body), js=js)


def page(title: str, body: str, js: str = "") -> str:
    return ("<!doctype html><html lang='zh'><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style>"
            f"<script src='{CDN_ECHARTS}'></script></head><body>{body}"
            f"<script>{js}</script></body></html>")


def _f(v) -> float | None:
    try:
        f = float(v)
        return None if np.isnan(f) else f
    except (TypeError, ValueError):
        return None
