# -*- coding: utf-8 -*-
"""Read-only alignment audit for 33 episodes of legacy screenshots."""
import json,glob,re,subprocess,collections
from pathlib import Path
import numpy as np
from PIL import Image
R=Path(__file__).resolve().parents[3]; D=Path(__file__).resolve().parent; NOTE=R/'notes'; VIDEO=R/'bili_downloads'/'collection'
INDEX=json.loads((D/'storyboard_indexes.json').read_text(encoding='utf-8'))['episodes']; META=json.loads((R/'_episodes_full.json').read_text(encoding='utf-8')); FF=R/'_pydeps_new/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe'
def vec(p): return np.asarray(Image.open(p).convert('RGB').resize((240,135),Image.Resampling.BILINEAR),dtype=np.float32)[7:128,8:232].mean(axis=2)
def metric(a,b):
 a=a-a.mean(); b=b-b.mean(); d=float(np.sqrt((a*a).sum()*(b*b).sum())); c=float((a*b).sum()/d) if d else 0.; m=float(np.abs(a-b).mean())/255.; return c,m
allframes=[]; episodes=[]; audit=[]
for no in range(1,34):
 ix=INDEX[no-1]['index']; edir=NOTE/f'E{no:02d}'; info=json.loads((edir/'info.json').read_text(encoding='utf-8')); duration=float(info.get('duration') or META[no-1]['duration']); files=glob.glob(str(VIDEO/f'{no:02d}_*.mp4')); video=Path(files[0]) if files else None
 audit.append({'episode':no,'duration_metadata_sec':META[no-1]['duration'],'duration_info_sec':duration,'index_count':len(ix),'index_first':ix[:8],'index_last':ix[-5:],'index_max':max(ix) if ix else None,'screenshot_count':len(info.get('frames',[]))})
 shots=[]; opts={}
 for fr in info.get('frames',[]):
  m=re.search(r'tile(\d+)',fr['file']); tile=int(m.group(1)) if m else None; p=edir/'screenshots'/fr['file']
  if tile is not None and p.exists(): shots.append({'file':fr['file'],'old_time':fr.get('sec'),'tile':tile,'v':vec(p)})
 for s in shots:
  opts[s['file']]=[(off,pos,int(ix[pos]),int(ix[pos])+dt) for off in (-2,-1,0,1,2) for pos in [s['tile']+off] if 0<=pos<len(ix) for dt in (-2,-1,0,1,2) if 0<=int(ix[pos])+dt<duration]
 if not video or not shots:
  episodes.append({'episode':no,'status':'missing_video_or_screenshots','duration_sec':duration,'index_count':len(ix),'screenshot_records':len(info.get('frames',[])),'screenshots_found':len(shots)}); continue
 wanted=sorted(set(x[3] for v in opts.values() for x in v)); cmd=[str(FF),'-hide_banner','-loglevel','error','-i',str(video),'-vf','fps=1,scale=240:135:flags=bilinear','-f','rawvideo','-pix_fmt','rgb24','-']; proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE); n=240*135*3; cache={}
 for sec in range(max(wanted)+1 if wanted else 0):
  raw=proc.stdout.read(n)
  if len(raw)!=n: break
  if sec in wanted: cache[sec]=np.frombuffer(raw,dtype=np.uint8).reshape((135,240,3)).mean(axis=2)[7:128,8:232]
 while proc.stdout.read(1048576): pass
 proc.stdout.close(); err=proc.stderr.read().decode('utf-8','replace'); rc=proc.wait(); local=[]
 for s in shots:
  scored=[]
  for off,pos,it,sec in opts[s['file']]:
   if sec in cache:
    c,m=metric(s['v'],cache[sec]); q=max(0.,min(1.,(c+1.)/2.*(1.-min(m,1.)))); scored.append((q,c,m,off,pos,it,sec))
  scored.sort(reverse=True)
  # Collapse different index positions that resolve to the same second before finding runner-up.
  bytime={}
  for z in scored:
   if z[6] not in bytime: bytime[z[6]]=z
  distinct=sorted(bytime.values(),reverse=True)
  if distinct:
   q,c,m,off,pos,it,sec=distinct[0]; runner=distinct[1] if len(distinct)>1 else None; quality='high' if q>=.72 else ('medium' if q>=.52 else 'low'); proposed=sec if quality!='low' else None; high_times=[z[6] for z in distinct if z[0]>=max(.52,q-.03)]; time_range=[min(high_times),max(high_times)] if high_times else None; ambiguous=bool(runner and (q-runner[0]<.02 or len(high_times)>1)); uncertainty=('ambiguous candidate range; approximate only' if ambiguous and proposed is not None else ('approximate sampled second; review if exact timing required' if proposed is not None else 'low similarity; uncertain, retain unmatched proposal'))
   rec={'episode':no,'file':s['file'],'old_time':s['old_time'],'tile':s['tile'],'index_offset':off,'index_array_position':pos,'index_time':it,'proposed_time':proposed,'match_quality':round(q,4),'correlation':round(c,4),'normalized_mae':round(m,4),'quality':quality,'uncertainty':uncertainty,'duration_sec':duration,'candidate_index_seconds':sorted(set(x[2] for x in opts[s['file']])),'runner_up_time':runner[6] if runner else None,'runner_up_quality':round(runner[0],4) if runner else None,'top_score_time_range':time_range,'ambiguous_static_or_repeated':ambiguous,'source_video':video.relative_to(R).as_posix()}
  else: rec={'episode':no,'file':s['file'],'old_time':s['old_time'],'tile':s['tile'],'index_offset':None,'index_array_position':None,'index_time':None,'proposed_time':None,'match_quality':0,'quality':'unmatched','uncertainty':'no decoded candidate frame','duration_sec':duration,'candidate_index_seconds':sorted(set(x[2] for x in opts[s['file']])),'source_video':video.relative_to(R).as_posix()}
  local.append(rec); allframes.append(rec)
 hist={str(o):sum(r['index_offset']==o for r in local) for o in (-2,-1,0,1,2)}; qcounts={q:sum(r['quality']==q for r in local) for q in ('high','medium','low','unmatched')}
 anchors=[{k:r.get(k) for k in ('file','old_time','index_offset','index_time','proposed_time','quality','match_quality')} for r in (local[0],local[len(local)//2],local[-1])] if local else []
 episodes.append({'episode':no,'status':'processed' if rc==0 else 'ffmpeg_error','duration_metadata_sec':META[no-1]['duration'],'duration_info_sec':duration,'video_duration_sec':None,'index_count':len(ix),'screenshot_records':len(info.get('frames',[])),'screenshots_found':len(shots),'offset_histogram':hist,'quality_counts':qcounts,'first_middle_last':anchors,'ffmpeg_return_code':rc,'ffmpeg_error':err if rc else None,'candidate_seconds_requested':len(wanted),'candidate_seconds_decoded':len(cache),'candidate_window_complete':len(cache)==len(wanted),'early_stdout_close':False}); print('EP',no,'n',len(local),'offset',hist,'quality',qcounts,'ffmpeg',rc,flush=True)
out={'scope':'33 episodes; all available legacy screenshots compared','method':'1fps FFmpeg RGB stdout pipe resized to 240x135. Candidates use API index array positions tile +/-2 and nearby +/-2 seconds. Central-region grayscale correlation and normalized MAE rank candidates. Low match proposals remain null. No decoded frame files written.','index_audit':audit,'episode_summaries':episodes,'frames':allframes,'total_frames':len(allframes),'expected_frames':462,'no_legacy_files_modified':True}
(D/'note_alignment.json.tmp').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8'); (D/'note_alignment.json.tmp').replace(D/'note_alignment.json')
lines=['# 33 集旧笔记截图时间对齐核查','','本报告给出逐图时间提案与匹配证据，不代表已修复旧 DOCX。只创建本脚本及本报告 JSON/Markdown。', '', '## 方法','',out['method'],'','旧脚本 prepare_notes.py 以 tile 序号乘 5 秒写旧时间。平台 index 数组含重复零、非均匀间隔、长度差异，不能按固定 5 秒换算。原片仅经 FFmpeg stdout 解码，帧只在内存中数值比较。','', '## 总体覆盖','',f"- Episodes: {sum(e['status']=='processed' for e in episodes)}/33",f"- Screenshots found: {len(allframes)}/462",f"- Episodes with exactly 14 records: {sum(e['screenshot_records']==14 and e['screenshots_found']==14 for e in episodes)}/33",f"- Proposed seconds: {sum(r['proposed_time'] is not None for r in allframes)}/{len(allframes)}",'', '## 分集质量与边界抽样','','|集|duration|index数|截图|offset -2|-1|0|+1|+2|high|medium|low|unmatched|首/中/尾 proposal|','|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|']
for e in episodes:
 h=e.get('offset_histogram',{}); q=e.get('quality_counts',{}); samples=e.get('first_middle_last',[]); lines.append(f"|{e['episode']}|{e.get('duration_info_sec','')}|{e.get('index_count','')}|{e.get('screenshots_found',0)}/{e.get('screenshot_records',0)}|{h.get('-2',0)}|{h.get('-1',0)}|{h.get('0',0)}|{h.get('1',0)}|{h.get('2',0)}|{q.get('high',0)}|{q.get('medium',0)}|{q.get('low',0)}|{q.get('unmatched',0)}|"+'; '.join(f"{x['old_time']}s→{x['proposed_time'] if x['proposed_time'] is not None else '未定'}s({x['quality']})" for x in samples)+'|')
lines+=['','逐图记录见 `note_alignment.json`。`match_quality` 为排序启发分数，不是概率。`index_offset` 按每图独立选择，不强迫全集使用相同偏移。时间提案基于 1 秒采样，低分保持未定。']
(D/'NOTE_ALIGNMENT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print('DONE episodes',len(episodes),'frames',len(allframes),'proposed',sum(r['proposed_time'] is not None for r in allframes),flush=True)
subprocess.run([__import__('sys').executable,str(D/'note_alignment_validate.py')],check=True)