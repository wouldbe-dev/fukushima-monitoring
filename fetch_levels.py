"""Validated T.P. observations. Preserve the last accepted rows on format changes."""
import datetime as dt, re, json, io, statistics, unicodedata
from urllib.parse import urljoin
import pymupdf
from PIL import Image
from fetch_water_points import BASE as ROOT, CACHE,request,BeautifulSoup

STORE=CACHE.with_name('levels.json')
BASE='https://www.tepco.co.jp/decommission/information/'
SD='海側サブドレン平均'
GD='地下水ドレン観測井'
def weekly(page):
    t=unicodedata.normalize('NFKC',page.get_text())
    day=dt.datetime.strptime(re.search(r'(20\d\d/\d+/\d+)現在',t)[1],'%Y/%m/%d').date()
    words=page.get_text('words')
    out=[]
    for name in ['プロセス主建屋','高温焼却炉建屋']:
        hits=[m[1] for x,y,_,_,s,*_ in words if (m:=re.fullmatch(r'T\.P\.([+−－-]?[\d,]+)',s))
              and any(w[4]==name and 50<x-w[0]<210 and abs(w[1]-y)<6 for w in words)]
        if len(hits)!=1:raise ValueError('weekly table changed')
        v=int(hits[0].replace('−','-').replace('－','-').replace(',',''))/1000
        if not -5<v<5:raise ValueError('unit check')
        out.append(['水位 T.P.｜'+name,str(day),v])
    return out

def monthly(page):
    t=page.get_text()
    end=dt.datetime.strptime(re.search(r'データ[；;]\s*[～~](20\d\d/\d+/\d+)',t)[1],'%Y/%m/%d').date()
    if '建屋周辺の地下水位' not in t:raise ValueError('page changed')
    ref=max(page.get_images(),key=lambda i:i[2]*i[3])
    im=Image.open(io.BytesIO(page.parent.extract_image(ref[0])['image'])).convert('RGB')
    if abs(im.width/im.height-1313/962)>.006:raise ValueError('chart aspect')
    im=im.resize((1313,962),Image.Resampling.NEAREST)
    px=im.load()
    # Normalized coordinates. Check axis lines, first date label and four-month ticks.
    ticks=[x for x in range(116,1165) if sum(max(px[x,y])<90 for y in range(185,578))>78]
    ticks=[x for x in ticks if x-1 not in ticks]
    if len(ticks)<23 or abs(ticks[0]-120)>3 or not 1110<=ticks[-1]<=1162 or any(abs(a-ticks[0]-i*(ticks[-1]-ticks[0])/(len(ticks)-1))>3 for i,a in enumerate(ticks)):
        raise ValueError('time axis '+str(ticks[:26]))
    if any(max(sum(max(px[x,y])<210 for x in range(120,1159)) for y in range(h-2,h+3))<230 for h in [183,489,581]):
        raise ValueError('vertical scale')
    mask=json.loads((ROOT/'data/axis_201904.json').read_bytes())
    similarity=max(sum(max(px[x+u,y+v])<160 for u,v in mask)/len(mask)
                   for x in range(117,124) for y in range(617,624))
    if similarity<.65:raise ValueError('first date label '+str(similarity))
    start=dt.date(2019,4,1)
    total=4*len(ticks)
    stop=dt.date(2019+(total-1)//12,(total-1)%12+1,1)
    scale=(ticks[-1]-ticks[0])/(stop-start).days
    if abs(1159-ticks[0]-(end-start).days*scale)>48:raise ValueError('date range')
    out=[]
    for name,col in [('建屋内平均（床面露出を除く）',(197,90,17)),(SD,(237,125,49)),(GD,(255,0,0))]:
        for i in range(4*len(ticks)):
            day=dt.date(2019+(3+i)//12,(3+i)%12+1,15)
            if day>end:break
            x=round(ticks[0]+(day-start).days*scale)
            if x>1159:break
            ys=[statistics.median(a) for j in range(x-2,x+3) if (a:=[y for y in range(300,580) if px[j,y]==col])]
            if len(ys)>=2:out.append(['水位 T.P. 図読｜'+name,str(day),round((489-statistics.median(ys))/30.6,1)])
    if len(out)<2.5*i:raise ValueError('incomplete lines')
    return out

def saved():
    table={}
    for src in (ROOT/'data/levels.json',STORE):
        if src.exists():table.update(json.loads(src.read_bytes()))
    return table
def merge(sources,series):
    for u,rows in sorted(saved().items()):
        if u not in sources:sources.append(u)
        idx=sources.index(u)
        for key,d,v in rows:
            a=series.setdefault(key,[])
            a[:]=[r for r in a if r[0]!=d]+[[d,idx,v]]
            a.sort()
def update_levels():
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    cache=saved()
    errors=[];loaded=0
    for folder,parse in [('newsrelease/watermanagement',weekly),('committee/roadmap_progress',monthly)]:
        urls=set()
        for year in [today.year]+([today.year-1] if today.month<=3 else []):
            index=BASE+folder+f'/{year}-j.html'
            try:
                for a in BeautifulSoup(request(index),'html.parser').select('a[href$=".pdf"]'):
                    u=urljoin(index,a['href'])
                    if u.startswith(BASE+folder+'/pdf/') and ('watermanagement_' in u if parse==weekly else '建屋周辺の地下水位' in a.text):
                        urls.add(u)
            except Exception as exc:errors.append([index,str(exc)[:140]])
        if not urls:errors.append([folder,'no reports'])
        for u in sorted(urls)[-12 if parse==weekly else -2:]:
            try:
                with pymupdf.open(stream=request(u),filetype='pdf') as doc:rows=parse(doc[2])
                if parse==monthly:
                    latest=max(r[1] for r in rows)
                    rows=[r for r in rows if r[1]==latest]
                cache[u+'#page=3']=rows;loaded+=1
            except Exception as exc:errors.append([u,str(exc)[:150]])
    STORE.parent.mkdir(exist_ok=True,parents=True)
    tmp=STORE.with_suffix('.tmp')
    tmp.write_text(json.dumps(cache,ensure_ascii=False),encoding='utf8')
    tmp.replace(STORE)
    status=dict(checked=str(today),reports=len(cache),errors=errors)
    STORE.with_name('levels_status.json').write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf8')
    print(status)
    if errors and not loaded:raise RuntimeError('水位の資料を取得できません。前回の値を保持します')
if __name__=='__main__':update_levels()
