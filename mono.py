"""Split the existing Mono channel load, never add it again to the port."""
from collections import defaultdict
from statistics import median
import csv, json, calendar, datetime as dt
from pathlib import Path
from compute_port_leakage import parse_val, compute_all, supplement, DRAIN_SID_MAP
from source_split import read
ROOT=Path(__file__).resolve().parent
def fy(d):return int(d[:4])-(int(d[5:7])<4)
def wet(d,table,n):
    a=[table.get(str(dt.date.fromisoformat(d)-dt.timedelta(days=i))) for i in range(n)]
    return None if None in a else sum(a)
def mix(pair,w):
    return pair[0]+(pair[1]-pair[0])*w if pair else None
def save(p,header,data):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(header.split());w.writerows(data)
def rain_ref():
    """構内雨量 日付→[mm,週報YYMMDD]。固定表に無い日は、週報から読んだ値で補う"""
    table=json.loads((ROOT/'mono-rain.json').read_bytes())
    for d,v in read('parsed_drain_flow.json').get('rain',{}).items():table.setdefault(d,v)
    return table
def ratio(a,b):return 100*a/b if b and a is not None else None

def make(folder,sea,ch="物揚場排水路",inputs=None):
    def rows(name):
        with (folder/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.reader(f))[1:]
    rain={r[0]:float(r[3]) for r in rows('exchange-daily.csv') if r[3]}
    ref=rain_ref()
    site={d:r[0] for d,r in ref.items()}
    mono=ch=='物揚場排水路'
    if inputs is None:
        full=read('parsed_drain_flow.json')['records']
        recovered=supplement(full)
        save(folder/'mono-recovered.csv','排水路 日付 Q_m3毎秒 東電週報YYMMDD',[[k,d,q,ref[d][1]] for k,d,q in recovered if k!='D排水路'])
        port=compute_all(flow_override=full)['monthly']
    else:
        full,port=inputs
    flow=full[ch]
    raw=sea[DRAIN_SID_MAP[ch]]['media']['drain']
    old={a['ym']:a for a in port}
    before_port={a['ym']:a for a in compute_all(flow_override=read('parsed_drain_flow.json')['records'])['monthly']} if mono else old
    daily=[];monthly=[];annual=[]
    summary={};audit=[];bounds12=[]
    dates=sorted(d for d,v in flow.items() if d>='2021-04' and v[0]!=None)
    wx={d:(wet(d,site,3),wet(d,site,5),wet(d,rain,3)) for d in dates}
    byyear=defaultdict(list)
    for d in dates:byyear[fy(d)].append(d)
    for nu,col in [('Cs-137',2),('H-3',4)]:
        obs=defaultdict(dict)
        for d,r in list(flow.items())+[(r[0],r) for r in raw]:
            if len(r)<=col:continue
            det,v=parse_val(r[col])
            if v!=None:obs[d[:7]][d]=[v if det else 0,v]
        loads={}
        for row in port:
            m=row['ym'];a=row['drain'].get(nu,{})
            if m<'2021-04' or ch not in a.get('ch_max',{}):continue
            loads[m]=([a['ch_min'][ch],a['ch_max'][ch]],[a['in_min'],a['in_max']],0 if col==2 else old.get(m,{}).get('sub_h3'))
        for year,ds in byyear.items():
            matched=defaultdict(list)
            for d in ds:
                m=d[:7];p=obs[m];q=flow[d][0]
                src=d if col==2 or not p else min(sorted(p),key=lambda t:abs(int(t[-2:])-int(d[-2:])))
                if src not in p:continue
                matched[m].append((d,q,src,p[src]))
                pub=ref.get(d,[None,''])[1]
                url=f'https://www.tepco.co.jp/decommission/data/analysis/pdf_csv/20{pub[:2]}/{(int(pub[2:4])-1)//3+1}q/drainage_{pub}-j.pdf' if pub else ''
                daily.append([nu,d,q,site.get(d),*wx[d],src,*p[src],url])
            months=sorted(m for m in loads if fy(m)==year and matched[m])
            if not months:continue
            for i,method in enumerate(['東電3日','東電5日','浪江3日']):
                dry=[d for d in ds if wx[d][i]==0 and flow[d][0]>0]
                dryobs=[obs[d[:7]][d] for d in dry if d in obs[d[:7]]]
                wetobs=[obs[d[:7]][d] for d in ds if wx[d][i] and d in obs[d[:7]]]
                # A hypothetical conservative tracer with inlet >=65, never a measured pipe discharge.
                cap=None
                if mono and col==2 and dryobs:
                    cap=median(min(1,p[1]/65) for p in dryobs)*100
                    bounds12.append([year,method,len(dryobs),median(p[1] for p in dryobs),cap])
                q0=median(flow[d][0] for d in dry) if len(dry)>=15 else None
                for nd in [.5,.1,1]:
                    cs=median(mix(p,nd) for p in dryobs) if len(dryobs)>=5 else None
                    cw=median(mix(p,nd) for p in wetobs) if wetobs else None
                    tag=f'{nu}|{year}|{i}|{nd:g}'
                    ndn=sum(a!=b for a,b in dryobs)
                    param=[year,nu,method,nd,len(dry),len(dryobs),ndn,q0,cs,cw]
                    series=[]
                    for m in months:
                        bounds,allbounds,sub=loads[m]
                        total=mix(bounds,nd);dr=mix(allbounds,nd);known=dr+sub if sub!=None else None
                        days=2 if ch=="D排水路" and m=="2022-08" else calendar.monthrange(year+(int(m[-2:])<4),int(m[-2:]))[1]
                        pts=matched[m]
                        flux=[q*mix(p,nd) for d,q,src,p in pts]
                        s=sum(flux)
                        ok=cs!=None and q0!=None and s>0
                        base=[min(f,min(q,q0)*cs) for f,(d,q,src,p) in zip(flux,pts)] if ok else []
                        b=total*sum(base)/s if ok else None
                        dryonly=total*sum(f for f,(d,*_) in zip(base,pts) if wx[d][i]==0)/s if ok else None
                        volume=sum(min(q,q0) for d,q,*_ in pts)*86400*days/len(pts) if ok else None
                        nwet=sum(wx[d][i] is not None for d,*_ in pts)
                        series.append([m,days,len(pts),sum(d==src for d,q,src,p in pts),nwet,total,b,dryonly,dr,known,volume])
                        if i==0 and nd==.5:
                            ix=flux.index(max(flux))
                            before=before_port.get(m,{}).get('drain',{}).get(nu,{})
                            was=mix([before[t][ch] for t in ('ch_min','ch_max')],nd) if ch in before.get('ch_max',{}) else None
                            audit.append([nu,m,pts[ix][0],pts[ix][2],max(flux)*.864,ratio(max(flux),s),s*.864*days/len(pts),total,was])
                        monthly.append([*param,*series[-1],ratio(b,total),ratio(b,dr),ratio(b,known)])
                    def add(j):
                        return sum(r[j] for r in series) if all(r[j]!=None for r in series) else None
                    days,n,tests,nwx,total,b,only,dr,known,vol=map(add,range(1,11))
                    annual.append([*param,len(months),days,n,tests,nwx,total,b,only,dr,known,vol,ratio(b,total),ratio(b,dr),ratio(b,known)])
                    summary[tag]=[param,series,cap]
    if not mono:return summary,daily,monthly,annual,audit
    head='年度 核種 無雨基準 ND倍率 無雨流量日 無雨実測日 うちND日 無雨Q中央値_m3毎秒 無雨濃度中央値_Bq毎L 雨あり濃度中央値_Bq毎L '
    tail=' 日数 積算対象日 当日採水日 雨量判定可日 物揚場全体_億Bq 基底成分仮定_億Bq 無雨日のみ基底_億Bq 港内排水路計_億Bq 既知流入計_億Bq 基底水量仮定_m3 対物揚場_pct 対排水路計_pct 対既知流入_pct'
    save(folder/'mono-monthly.csv',head+'月'+tail,monthly)
    save(folder/'mono-annual.csv',head+'対象月数'+tail,annual)
    save(folder/'mono-daily.csv','核種 流量日 Q_m3毎秒 東電雨量mm 東電3日mm 東電5日mm 浪江3日mm 採水日 濃度下端Bq毎L 濃度上端Bq毎L 東電週報',daily)
    save(folder/'mono-tracer.csv','年度 無雨基準 Cs無雨日数 ND限界代入の中央値Bq毎L 65Bq毎L以上で保存混合した場合の水量比上限の日別中央値pct',bounds12)
    save(folder/'mono-check.csv','核種 月 最大負荷日 採水日 当日負荷億Bq 月内比率pct 月再計算億Bq 復元後億Bq 復元前億Bq',audit)
    return (summary,daily,monthly,annual,audit) if inputs is not None else summary

def render(page,folder,sea):
    d=make(folder,sea)
    return page.replace('/*MONO_PANEL*/',(ROOT/'mono-panel.html').read_text(encoding='utf8')).replace('/*MONO_JS*/',(ROOT/'mono.js').read_text(encoding='utf8')).replace('/*MONO_DATA*/{}',json.dumps(d,ensure_ascii=False,allow_nan=False,separators=(',',':')))
if __name__=='__main__':
    import sys
    make(Path(sys.argv[1]),read('parsed_seaside.json')['stations'])
