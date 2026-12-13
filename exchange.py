"""Independent port exchange check. No inferred leakage enters the calibration."""
import json,math,calendar,datetime as dt,statistics as st,csv
from pathlib import Path
from collections import defaultdict
from compute_port_leakage import VORONOI_CELLS, EXCHANGE_RATE
D=Path(__file__).resolve().parent
def data(file):
    p=D/'cache'/file
    return json.loads((p if file!='accident_base.json' and p.exists() and p.stat().st_size>10000 else D/'data'/file).read_bytes())
def mean(v):
    a=[x for x in v if x is not None]
    return st.fmean(a) if a else None
def point(a,f=.5):return a[0]*(1-f)+a[1]*f
def observations():
    sea=data('parsed_seaside.json')['stations']
    keys=[x[0] for x in VORONOI_CELLS]+['port_5_in','port_14_north','port_14_south','port_mouth_ne','port_mouth_e','port_mouth_se','port_north_bw','port_south_bw','port_shikiritei']
    bins=defaultdict(list)
    dates=[set(r[0] for r in sea['port_center']['media']['seawater'] if r[j]!=None) for j in [4,2]]
    for i,k in enumerate(keys):
        for r in sea[k]['media']['seawater']:
            for j,v in enumerate([r[4],r[2]]):
                if r[0]<'2014-01' or v is None:continue
                try:
                    nd=str(v).startswith(('<','＜'))
                    x=float(str(v).lstrip('<＜'))
                    if x>=0:bins[r[0][:7],i,j].append((0 if nd else x,x,int(not nd)))
                    if i in (11,12,13) and r[0] in dates[j] and x>=0:bins[r[0][:7],i+100,j].append((0 if nd else x,x,int(not nd)))
                except ValueError:pass
    def get(m,i,j):
        a=bins.get((m,i,j))
        if a:return [mean(x[0] for x in a),mean(x[1] for x in a),len(a),sum(x[2] for x in a)]
    return [sea[k]['label'] for k in keys],get
def build_exchange(port,dest=None):
    obs=data('exchange_obs.json')
    labels,get=observations()
    rows={};daily=[];prev=None
    vols=[v for _,_,v in VORONOI_CELLS]
    for r in port['monthly']:
        m=r['ym']
        if m<'2014-01':continue
        y,n=map(int,m.split('-'));days=calendar.monthrange(y,n)[1]
        h=obs.get(m,[None]*(24*days))
        weather=obs.get('w'+m,[[None,None,None]]*days)
        daily_m=[]
        for i in range(days):
            d=f'{m}-{i+1:02}'
            hours=h[i*24:i*24+24]
            dif=[a-b for a,b in zip([prev]+hours,hours) if None not in (a,b)]
            prev=hours[-1]
            ebb=sum(max(0,x) for x in dif)/100 if len(dif)==24 else None
            pump=sum(obs[d]) if d in obs else None
            a=[d,ebb,pump,*weather[i]]
            daily.append(a);daily_m.append(a)
        sites=[[get(m,i,j) for i in range(len(labels))] for j in range(2)]
        a={'days':days,'sites':sites,'daily':daily_m,'sub':r.get('sub_h3')}
        for j,key in enumerate(['H-3','Cs-137']):
            arr=sites[j];vv=vols[:7] if m>='2023-08' else vols
            a['V']=sum(vv);a['area']=254000*sum(vv)/sum(vols)
            cells=arr[:7]+[arr[7] or arr[8]]
            ext=[x for x in arr[11:14] if x]
            pair=[v for v in [get(m,i,j) for i in range(111,114)] if v]
            drain=r['drain'].get(key)
            a[str(j)]=dict(inside=[sum(x[k]*v for x,v in zip(cells,vv))/sum(vv) for k in (0,1)] if all(cells[:len(vv)]) else None,
                pair=[mean(x[k] for x in pair) for k in (0,1)] if len(pair)>=2 else None,
                outside=[mean(x[k] for x in ext) for k in (0,1)] if len(ext)>=2 else None,
                allDrain=[drain['in_min'],drain['in_max']] if drain else None,
                drain=[drain['in_min'],drain['in_max']] if drain and drain['days']>=days/2 else None,
                old=[r['vor'][key][k] for k in ('min','max')] if r['vor'].get(key) else None)
        a['tides']=[d[1]*a['area']/a['V'] if d[1]!=None else None for d in daily_m]
        a['t']=mean(a['tides']) if a['tides'].count(None)<=2 else None
        rows[m]=a
    if dest:
        with (dest/'exchange-daily.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f);w.writerow(['JST','Onahama_ebb_sum_m','pump_sample_sum_m3','Namie_rain_mm','Namie_wind_ms','direction']);w.writerows(daily)
    obj=dict(rate=EXCHANGE_RATE,volume=sum(vols),labels=labels,rows=rows,fits=[[fit(rows,f,bg) for f in (.5,None)] for bg in (None,0,.2,.5,"pair")])
    if dest:
        from exchange_audit import check
        obj['events']=check(dest,obj)
        with (dest/'exchange-monthly.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f)
            w.writerow('z nu vol t k inside out pump pumpDays B gross net known old change need gap'.split())
            for j,nu in enumerate(['H-3','Cs-137']):
                prev=vol=None
                for m,r in rows.items():
                    b=r[str(j)]
                    # Canonical uncorrected eight-cell reference, also used by the browser.
                    gross=point(b['old']) if b['old'] else None
                    B=gross/(EXCHANGE_RATE*r['days']) if gross!=None else None
                    ins=B*1e5/sum(vols) if B!=None else None
                    ps=[d[2] for d in r['daily'] if d[2]!=None]
                    known=point(b['allDrain'])+(0 if j else r['sub']) if b['allDrain'] and (j or r['sub']!=None) else None
                    w.writerow([m,nu,sum(vols),r['t'],EXCHANGE_RATE,ins,0,sum(ps) if ps else None,len(ps),B,gross,gross,known,gross,0,gross,gross-known if gross!=None and known!=None else None])
    return obj
def fit(rows,f,bg):
    # Mean response in one month with constant input and ambient concentration.
    # Linear in the additional supply U (hundred million Bq/day).
    sample=[]
    for m,r in rows.items():
        b=r['0']
        if not ('2023-09'<=m<max(rows) and all(b[k] for k in ('inside','outside','drain')) and r['t'] and r['sub'] is not None):continue
        if bg=="pair":
            if not b['pair']:continue
            b=dict(b,outside=b['pair'])
        sample.append((m,r,b))
    if sum(m<'2025-04' for m,_,_ in sample)<6:return None
    def evaluate(k,mode):
        train=[];test=[]
        for m,r,b in sample:
            v=r['V']/1e5
            # unknown initial state approximated by prior monthly mean
            prior=rows[str(dt.date.fromisoformat(m+'-01')-dt.timedelta(days=1))[:7]]['0']['inside']
            if not prior:continue
            p=q=u=0.;a=1.;n=0
            for d,t in zip(r['daily'],r['tides']):
                rate=k*((t if t!=None else r['t'])/.23 if mode else 1)
                if mode==2 and d[4]!=None:rate*=max(.5,1+.1*(d[4]-2))
                decay=math.exp(-rate)
                a0,u0=a,u
                a*=decay;u=u*decay+(-math.expm1(-rate)/rate if rate else 1)/v
                p+=(a+a0)/2;q+=(u+u0)/2;n+=1
            p/=n;q/=n
            def diff(h,g):
                return point(b['inside'],h)-p*point(prior,g)-(1-p)*(point(b['outside'],g) if bg in (None,'pair') else bg)-q*(r['sub']+point(b['drain'],g))/n
            lo,hi=(diff(0,1),diff(1,0)) if f is None else (diff(f,f),)*2
            (train if m<'2025-04' else test).append((lo,hi,q))
        def loss(group,U):
            return math.sqrt(mean(max(lo-q*U,q*U-hi,0)**2 for lo,hi,q in group)) if group else None
        l=0;h=max(0,max(hi/q for _,hi,q in train))
        for _ in range(36):
            mid=(l+h)/2
            if sum(q*(max(0,q*mid-hi)+min(0,q*mid-lo)) for lo,hi,q in train)>0:h=mid
            else:l=mid
        U=(l+h)/2
        return [k,U,loss(train,U),loss(test,U),len(train),len(test)]
    out=[]
    for mode in range(3):
        curve=[evaluate(i/100,mode) for i in range(3,81)]
        best=min(curve,key=lambda x:x[2])
        close=[x[0] for x in curve if x[2]<=best[2]+.05]
        out.append(best+[min(close),max(close)])
    return out+[evaluate(.44,0)]
if __name__=='__main__':
    a=build_exchange(data('parsed_port_leakage.json'),D.parent/'outputs')
    for b in a['fits']:print(b[1][0] if b[1] else None)
