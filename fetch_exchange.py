import datetime as dt,calendar,re,json,urllib.request as url,concurrent.futures as cf
from pathlib import Path
D=Path(__file__).resolve().parent/'data'
HEADERS={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-exchange/1.0'}
ERRORS={}
def fetch(u):
    return url.urlopen(url.Request(u,headers=HEADERS),timeout=12).read().decode('ascii','ignore')
def group(key):return "取水(東電)" if len(key)==10 else "潮位・気象(気象庁)"
def read(key):
    try:
        if key.startswith('w'):
            y,m=map(int,key[1:].split('-'))
            h=url.urlopen(url.Request(f'https://www.data.jma.go.jp/stats/etrn/view/daily_a1.php?prec_no=36&block_no=0295&year={y}&month={m}&day=&view=p1',headers=HEADERS),timeout=12).read().decode('utf8','ignore')
            if '浪江' not in h:return
            out=[]
            for tr in re.findall('<tr.*?</tr>',h,re.S):
                a=[re.sub('<[^>]+>','',td).strip() for td in re.findall('<td.*?>(.*?)</td>',tr,re.S)]
                if len(a)==18 and a[0]==str(len(out)+1):
                    out.append([float(a[i]) if re.fullmatch('[0-9.]+',a[i]) else None for i in (1,9)]+[a[14]])
            if len(out)==calendar.monthrange(y,m)[1]:return out
        elif len(key)==7:
            y,m=map(int,key.split('-'))
            h=fetch(f'https://www.data.jma.go.jp/kaiyou/db/tide/genbo/genbo.php?stn=ON&year={y}&month={m}')
            if not re.search(f'value="{y}" +selected',h) or not re.search(f'value="0?{m}" +selected',h):return
            a=dict((int(i),int(x)) for i,x in re.findall(r'\[(\d+), *(-?\d+)\]',h.split(';data=')[1].split('];')[0]) if -200<int(x)<500)
            if len(a)>24:return [a.get(i) for i in range(24*calendar.monthrange(y,m)[1])]
        else:
            d=key.replace('-','')
            h=fetch(f'https://www.tepco.co.jp/nu/fukushima-np/f1-rt/csv-j/f1-alps_fs-{d}23-j.csv')
            a={int(t[:2]):sum(map(float,v[:3])) for line in h.splitlines() if line.startswith(key.replace('-','/')+',') for _,t,*v in [line.split(',')] if all(re.fullmatch(r'[0-9.]+',x.strip()) for x in v[:3])}
            if len(a)==24 and max(a.values())<35000:return list(map(a.get,range(24)))
    except Exception as exc:
        # 404 はデータがまだ無い日。それ以外は取得の失敗として数える
        if getattr(exc,'code',None)!=404:ERRORS.setdefault(group(key),[]).append(key)
def update():
    p=D.parent/'cache'/'exchange_obs.json'
    p.parent.mkdir(exist_ok=True)
    if not p.exists():p.write_bytes((D/'exchange_obs.json').read_bytes())
    z={**json.loads((D/'exchange_obs.json').read_text()),**json.loads(p.read_text())}
    ERRORS.clear();got=set()
    end=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    dates=[end-dt.timedelta(days=i) for i in range((end-dt.date(2014,1,1)).days)]
    keys=sorted({str(d)[:7] for d in dates if d.day==1 and str(d)[:7]<str(end)[:7]}-set(z),reverse=True)+[str(d) for d in dates if d>=dt.date(2023,8,20) and d<end and str(d) not in z]
    last=max((d for d in z if len(d)==10),default='')
    keys=sorted({'w'+str(d)[:7] for d in dates if d.day==1 and str(d)[:7]<str(end)[:7]}-set(z),reverse=True)+[k for k in keys if len(k)==7 or k>str(end-dt.timedelta(days=14)) or k>last]
    with cf.ThreadPoolExecutor(4) as ex:
        for n,(key,a) in enumerate(zip(keys,ex.map(read,keys))):
            if a:z[key]=a;got.add(group(key))
            if n%40==0 or n+1==len(keys):
                print(key,len(z),flush=True)
                if z:
                    tmp=p.with_suffix('.part');tmp.write_text(json.dumps(z,separators=(',',':')));tmp.replace(p)
    if keys and not any(k in z for k in keys):print('No additional tide, weather or pump data available')
    lost=[f'{g} {len(v)}件' for g,v in ERRORS.items() if g not in got]
    if lost:raise RuntimeError('取得失敗: '+'、'.join(lost))
if __name__=='__main__':update()
