# -*- coding: utf-8 -*-
import urllib.request, json, os, math, io
from PIL import Image

UA={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64)','Referer':'https://www.bilibili.com/video/'}
ROOT=r'D:\project\2026\PA_Agent'
BASE=os.path.join(ROOT,'notes')
os.makedirs(BASE,exist_ok=True)

def getj(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=30).read())

def dl(u,path):
    if u.startswith('//'): u='https:'+u
    with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=40) as r, open(path,'wb') as f:
        f.write(r.read())

eps=json.load(open(os.path.join(ROOT,'_episodes_full.json'),encoding='utf-8'))
N=14
report=[]
for ep in eps:
    no=ep['no']; bvid=ep['bvid']; dur=ep.get('duration') or 600
    edir=os.path.join(BASE,'E%02d'%no)
    sdir=os.path.join(edir,'screenshots'); st_dir=os.path.join(edir,'storyboards')
    os.makedirs(sdir,exist_ok=True); os.makedirs(st_dir,exist_ok=True)
    try:
        d=getj('https://api.bilibili.com/x/player/videoshot?bvid='+bvid)['data']
        sheets=d['image']
        for i,u in enumerate(sheets,1):
            dl(u,os.path.join(st_dir,'sheet_%02d.jpg'%i))
        count=max(2,min(math.ceil(dur/5),len(sheets)*100))
        # avoid intro cover: start at 2% of frames
        idxs=[]
        for k in range(N):
            idx=round(max(1,count*0.02) + k*(count*0.97-max(1,count*0.02))/(N-1))
            idxs.append(min(idx,count-1))
        frames=[]
        for idx in idxs:
            sheet=idx//100+1; pos=idx%100
            if sheet>len(sheets): continue
            p=os.path.join(st_dir,'sheet_%02d.jpg'%sheet)
            im=Image.open(p)
            x=(pos%10)*480; y=(pos//10)*270
            tile=im.crop((x,y,x+480,y+270)).resize((960,540),Image.LANCZOS)
            sec=idx*5
            fn='shot_%02d%02d_tile%03d.png'%(sec//60,sec%60,idx)
            tile.save(os.path.join(sdir,fn))
            frames.append({'file':fn,'sec':sec})
        info={'no':no,'section':ep['section'],'title':ep['title'],'bvid':bvid,
              'cid':ep.get('cid'),'duration':dur,'desc':ep.get('desc',''),
              'frames':frames,'sheets':len(sheets)}
        json.dump(info,open(os.path.join(edir,'info.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=2)
        report.append({'no':no,'frames':len(frames),'sheets':len(sheets),'ok':True})
    except Exception as e:
        report.append({'no':no,'ok':False,'error':str(e)[:150]})
    if no%8==0: print('processed',no,flush=True)
json.dump(report,open(os.path.join(ROOT,'_prepare_report.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=2)
print('DONE ok',sum(1 for r in report if r['ok']),'fail',sum(1 for r in report if not r['ok']))
for r in report:
    if not r['ok']: print('FAIL',r)
