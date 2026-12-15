"""Independent boundary observations and K-channel samples. No extra loads added."""
from collections import defaultdict
import csv,math,statistics as st
from mono import fy,save,wet
from fetch_tracer import OUT
from exchange import data,mean
from compute_port_leakage import EXCHANGE_RATE
def value(x,f):
    if not x:return None
    return float(x.lstrip('<'))*(f if x.startswith('<') else 1)
def median(values):
    a=[v for v in values if v!=None]
    return st.median(a) if a else None
def phase(obs,d,t):
    a=obs.get(d[:7],[])
    if not t:return ''
    j=(int(d[8:])-1)*24+int(t[:2])
    if not 0<j<len(a)-1 or None in a[j-1:j+2]:return ''
    return '上げ' if a[j+1]>a[j-1] else '下げ' if a[j+1]<a[j-1] else ''
def channel(folder,samples):
    rain={};flow={};out=defaultdict(lambda:[[],[],[]]);branches=[]
    with (folder/'gw-daily.csv').open(encoding='utf-8-sig') as f:
        for k,n,d,q,mm,*_ in list(csv.reader(f))[1:]:
            if k=='K':
                if mm:rain[d]=float(mm)
                if q:flow[d]=float(q)
    for g,k,d,t,i,p,c,h,b,u in samples:
        if g=='K定例':
            for j,x in enumerate([c,h]):
                if x:out[d][j].append(x)
            out[d][2].append(t)
    groups=defaultdict(list)
    for d,(c,h,t) in sorted(out.items()):
        y=fy(d)
        for days in (3,5,7):
            mm=wet(d,rain,days)
            if mm==None:continue
            for j,v in enumerate((c,h)):
                if not v:continue
                for f in (.1,.5,1):
                    a=[mean(value(x,f) for x in v),flow.get(d),int(all(x.startswith('<') for x in v))]
                    for m in [str(y),d[:7]]:
                        groups[m,days,j,f,'無雨' if mm==0 else '雨あり'].append(a)
                    if mm==0:groups[str(y),days,j,f,'夏期' if 6<=int(d[5:7])<=9 else '夏期以外'].append(a)
    stats=[];summary=defaultdict(list)
    for (m,days,j,f,label),a in sorted(groups.items()):
        r=[len(a),sum(x[2] for x in a),median(x[0] for x in a),median(x[1] for x in a),
           median(x[0]*x[1]*86400/1e5 for x in a if x[1]!=None)]
        stats.append([m,days,['Cs-137','H-3'][j],f,label,*r])
        summary[m,j,f].append([days,label,*r])
    save(folder/'gw-k-stats.csv','年度又は月 遡及日数 核種 ND倍率 雨況又は無雨季節 採水日数 ND日数 濃度中央値BqL Q中央値m3秒 同日負荷中央値億Bq日',stats)
    tagged=defaultdict(list)
    for g,k,d,t,i,p,c,h,b,u in samples:
        if g!='K調査':continue
        cs,h3,times=out.get(d,([],[],[]))
        row=[d,t,k,c,h,b,wet(d,rain,3),'/'.join(sorted(set(times))),'/'.join(cs),'/'.join(h3),flow.get(d),i,u]
        # Constant branch concentration, complete mixing, no attenuation, other sources zero.
        limit=None
        if k=='34(6)' and c and not c.startswith('<') and len(cs)==1 and not cs[0].startswith('<') and float(c)>0:
            limit=float(cs[0])/float(c)
        row.extend([100*limit if limit!=None else None,limit*flow[d]*86400 if limit!=None and d in flow else None])
        branches.append(row);tagged[d[:7]].append(row[:10]+[i,row[-1]])
    save(folder/'gw-k-samples.csv','日 時刻 地点 Cs137_BqL H3_BqL 全β_BqL 3日雨mm 同日出口時刻 出口Cs137 出口H3 出口Qm3秒 依頼番号 URL 34_6単独全量仮定流量比pct 同必要m3日',branches)
    return summary,tagged
def boundary(folder,samples):
    obs=data('exchange_obs.json')
    rapid={(k,d,t):(i,h) for g,k,d,t,i,p,c,h,b,u in samples if g=='迅速' and h}
    pairs=[];groups=defaultdict(list)
    for g,k,d,t,i,p,c,h,b,u in samples:
        if g not in ('通常','港口'):continue
        ph=phase(obs,d,t)
        if g=='通常' and h and t and (k,d,t) in rapid:
            r,v=rapid[k,d,t]
            pairs.append([fy(d),d,t,k,ph,h,v,i,r])
        for j,x in enumerate((c,h)):
            if x:groups[d,j,k].append((x,ph))
    save(folder/'gw-h-pairs.csv','年度 日 時刻 地点 小名浜潮位傾向 通常BqL 迅速BqL 通常依頼番号 迅速依頼番号',pairs)
    import re,datetime as dt
    events=set()
    for _,y,span,*_ in data('accident_base.json')['discharge']:
        a=list(map(int,re.findall('[0-9]+',str(span))))
        if len(a)!=4:continue
        x,b,z,t=a
        day=dt.date(y,x,b)
        while day<=dt.date(y+(z<x),z,t):
            events.add(str(day));day+=dt.timedelta(days=1)
    daily=[];bins=defaultdict(list)
    for d,j in sorted(set((d,j) for d,j,k in groups)):
        for f in (.1,.5,1):
            def station(k,phase=None):
                return mean(value(x,f) for x,p in groups.get((d,j,k),[]) if not phase or p==phase)
            def sites(ph=None):return [station(k,ph) for k in ('北東','東','南東')]
            a=sites();b=[x for x in a if x!=None]
            def avg(a):return mean(a) if sum(x!=None for x in a)>=2 else None
            row=[avg(a),median(b) if len(b)==3 else None,station('港湾口'),avg(sites('上げ')),avg(sites('下げ'))]
            for l,v in enumerate(row):
                if v!=None:bins[d[:7],j,f,l].append(v)
            daily.append([d,['Cs-137','H-3'][j],f,*a,*row,int(d in events)])
    save(folder/'gw-boundary.csv','日 核種 ND倍率 北東 東 南東 港外平均 3点中央値 港湾口 上げ時港外平均 下げ時港外平均 保存版放出日程内',daily)
    observations=defaultdict(list)
    for d,n,f,ne,e,se,avg,med,port,up,down,on in daily:
        if n=='H-3' and avg!=None:observations[d[:7],f].append([d,ne,e,se,avg,med,port,on])
    return bins,observations
def fit(folder,records,v):
    # Linear response to a constant nonnegative residual input (100 million Bq/day).
    # Propagate end states, compare observed monthly averages with integrated predictions.
    rows=[];best={}
    for f in (.1,.5,1):
        sample=[d for d in records if d['n']=='H-3' and d['f']==f and '2023-09'<=d['m']<='2026-10'
                and d['ok'] and None not in [d['g'],d['s'],d['a'],d['chg'],*d['ext'][:3]]]
        for ix,label in enumerate(['旧混合','通常平均','3点中央値']):
            grid=[]
            for step in range(3,201):
                k=step/100;last=0;xy=[]
                for d in sample:
                    n=d['days'];m=d['m'];idx=int(m[:4])*12+int(m[5:7])
                    now=d['g']/(EXCHANGE_RATE*n*v)
                    if idx!=last+1:a,b=now-d['chg']/v,0
                    last=idx
                    loss=-math.expm1(-k*n);w=loss/(k*n)
                    eq=d['ext'][ix]+(d['s']+d['a'])/(n*k*v)
                    gain=1/(k*v)
                    xy.append((m,now-w*a-(1-w)*eq,w*b+(1-w)*gain))
                    a+=loss*(eq-a);b+=loss*(gain-b)
                train=[r for r in xy if r[0]<'2025-04'];test=xy[len(train):]
                if len(train)<10 or len(test)<6:break
                u=max(0,sum(y*x for _,y,x in train)/sum(x*x for _,y,x in train))
                def rmse(rs):return math.sqrt(mean((y-u*x)**2 for _,y,x in rs))
                grid.append([k,u,rmse(train),rmse(test),len(train),len(test)])
            if not grid:continue
            opt=min(grid,key=lambda a:a[2]);fixed=grid[41]
            near=[a[0] for a in grid if a[2]<=opt[2]+.05]
            best[str(f)+'|'+str(ix)]=[opt,fixed,min(near),max(near)]
            rows.extend([[label,f,*a,int(a==opt),int(a[0] in near)] for a in grid])
    save(folder/'gw-kfit.csv','港外方式 ND倍率 交換率日逆数 定常追加億Bq日 学習RMSE_BqL 検証RMSE_BqL 学習月数 検証月数 学習最小 学習差005以内',rows)
    return best
def attach(folder,records,volume):
    with OUT.open(encoding='utf-8-sig') as file:samples=list(csv.reader(file))[1:]
    summary,tagged=channel(folder,samples)
    bins,observations=boundary(folder,samples);rows=[];v=volume/1e5
    for d in records:
        j=int(d['n']=='H-3');f=d['f'];m=d['m'];n=d['days'];chg=d['chg']
        old=(d['g']+chg-d['t'])/(EXCHANGE_RATE*n*v) if d['t']!=None else None
        a=[bins[m,j,f,i] for i in range(5)]
        ext=[old]+[mean(x) if len(x)>=(3 if i<3 else 1) else None for i,x in enumerate(a)]
        d.update(ext=ext,counts=list(map(len,a)),vol=v,stats=summary[m,j,f])
        if m.endswith('-04'):d['annualK']=summary[str(d['y']),j,f]
        if j:d['observedH']=observations[m,f]
        if not j and f==.5:d['branches']=tagged[m]
        for i,bg in enumerate(ext):
            if bg==None or chg==None or not d['ok'] or None in (d['a'],d['s'],d['g']):continue
            for k in (.2,.44,.8):
                gross=d['g']*k/EXCHANGE_RATE;known=d['a']+d['s']
                gap=gross+chg-known-k*n*v*bg
                rows.append([m,d['y'],d['n'],f,['旧混合','通常平均','3点中央値','港湾口','上げ参考','下げ参考'][i],
                             k,len(a[i-1]) if i else None,bg,gross,chg,known,gap,(gross+chg-known)/(k*n*v)])
    save(folder/'gw-return.csv','月 年度 核種 ND倍率 港外方式 交換率日逆数 日数 戻り候補BqL 総移出億Bq 在庫差億Bq 既知億Bq 残差億Bq 収支均衡濃度BqL',rows)
    from return_flow import build as contrasts
    records[0]['coast']=contrasts(folder,samples)
    records[0]['profile']=fit(folder,records,v)
