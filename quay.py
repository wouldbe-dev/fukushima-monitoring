"""Build a traceable set of comparison inputs. No groundwater measurement is assigned to a port outfall."""
import csv,datetime as dt,json,statistics
from pathlib import Path
from collections import defaultdict
from build_water_points import read_cache
from fetch_levels import merge
R=Path(__file__).parent

def daily(samples,j):
    d=defaultdict(list)
    for row in samples:
        v=row[j]
        if v is None: continue
        t=str(v).strip().replace('＜','<')
        try:x=float(t.lstrip('<'))
        except ValueError:continue
        if x>=0:d[row[0]].append((0 if t.startswith('<') else x,x))
    return {k:tuple(map(statistics.mean,zip(*a))) for k,a in d.items()}

def make(folder,sea,flows):
    urls,water,*_=read_cache()
    merge(urls,water)
    raw=[];levels=defaultdict(dict);wells=defaultdict(lambda:defaultdict(list))
    for code,k in [('A','地下水ドレン｜観測井 A'),('E','地下水ドレン｜観測井 E'),('SD','水位 T.P. 図読｜海側サブドレン平均'),('GD','水位 T.P. 図読｜地下水ドレン観測井')]:
        for d,src,*v in water.get(k,[]):
            if d<'2022-04' or not v:continue
            if code in ('SD','GD'):
                if v[0] is None:continue
                levels[d[:7]][code]=v[0]
                raw.append([d,k,v[0],None,None,urls[src]])
            elif len(v)>=4 and (v[0]!=None or v[3]!=None):
                wells[d[:7]][code].append([v[0],v[3]])
                raw.append([d,k,None,v[0],v[3],urls[src]])
    with (folder/'quay-reference.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['日付（図読は月代表日）','比較地点・壁外の実測ではない','T.P.m','Cs-137 Bq/L','H-3 Bq/L','原表']);writer.writerows(sorted(raw,key=lambda row:row[:2]))
    def read(n):
        with (folder/n).open(encoding='utf-8-sig',newline='') as f:return list(csv.reader(f))[1:]
    rain={a[0]:float(a[3]) for a in read('exchange-daily.csv') if a[3]}
    drains={ (a[0],a[1]):[float(a[4]) if a[4] else None,int(a[6] or 0)] for a in read('drainage-by-route.csv') if a[2]=='物揚場排水路'}
    # Compare paired seawater concentrations on the same sampling day; ND intervals remain intact.
    pairs=defaultdict(list)
    for j,nu in [(2,'Cs-137'),(4,'H-3')]:
        a,b=[daily(sea[k]['media']['seawater'],j) for k in ('port_mono','port_mouth')]
        for d in sorted(a.keys()&b.keys()):
            if d<'2022-04':continue
            lag=[rain.get(str(dt.date.fromisoformat(d)-dt.timedelta(days=i))) for i in range(3)]
            tag='欠測' if None in lag else ('無降雨' if sum(lag)==0 else '降雨あり')
            sign=1 if a[d][0]>b[d][1] else -1 if a[d][1]<b[d][0] else 0
            pairs[(d[:7],nu)].append([d,tag,sign,*a[d],*b[d]])
    result={}
    with (folder/'quay-sea.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['核種','日付','浪江3日','物揚場前大=1 小=-1 不明=0','物揚場前下端 Bq/L','上端','港湾口下端 Bq/L','上端'])
        for m,nu,days,seven,eight,_ in flows:
            item=result.setdefault(m,dict(days=days,level=levels[m],well=wells[m]))
            vals=pairs[(m,nu)]
            w.writerows([[nu,*v] for v in vals])
            item[nu]=dict(gross=[seven,eight],drain=drains.get((m,nu),[None,0]),paired=[[v[1],v[2]] for v in vals])
    return result

def render(page,folder,sea,flows):
    result=make(folder,sea,flows)
    return page.replace('/*QUAY_PANEL*/',(R/'quay-panel.html').read_text(encoding='utf8')).replace('/*QUAY_JS*/',(R/'quay.js').read_text(encoding='utf8')).replace('/*QUAY_DATA*/{}',json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c'))
