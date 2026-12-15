"""Concentration contrasts across the harbour. Never add the exchange proxy as a new source."""
import csv,re,datetime as dt,statistics as st
from collections import defaultdict
from exchange import data
from compute_port_leakage import VORONOI_CELLS
from mono import fy,save,wet
D=dt.date.fromisoformat
day=dt.timedelta(days=1)
cells=VORONOI_CELLS[:7]
vol=sum(v for k,l,v in cells)
inner=vol-next(v for k,l,v in cells if k=='port_mouth')
def read(folder,stem):
    with (folder/('gw-'+stem+'.csv')).open(encoding='utf-8-sig') as f:return list(csv.reader(f))[1:]
def series(folder,samples):
    a=defaultdict(dict)
    def add(d,k,x):
        t=str(x).replace('＜','<')
        v=float(t.lstrip('<'))
        a[D(d)][k]=(0 if t.startswith('<') else v,v)
    for g,k,d,t,i,p,c,h,b,url in samples:
        if g=='港口' and h:add(d,'port_mouth',h)
    sea=data('parsed_seaside.json')['stations']
    for k,_,v in cells:
        if k=='port_mouth':continue
        for r in sea[k]['media']['seawater']:
            if r[0]>='2023-04-01' and r[4]!=None:add(r[0],k,r[4])
    # Site means for all conventional offshore samples are recomputed for both ND endpoints.
    ext=defaultdict(list)
    for g,k,d,t,i,p,c,h,b,url in samples:
        if g=='通常' and h:
            v=float(h.lstrip('<'))
            ext[D(d),k].append((0 if h.startswith('<') else v,v))
    for (d,k),arr in ext.items():a[d][k]=tuple(st.mean(vals) for vals in zip(*arr))
    offshore=['北東','東','南東']
    for d,row in a.items():
        if all(k in row for k in offshore):
            row['outside']=tuple(st.mean(row[k][j] for k in offshore) for j in (0,1))
        if all(k in row for k,_,_ in cells):
            row['basin']=tuple(sum(row[k][j]*v for k,_,v in cells)/vol for j in (0,1))
            row['inner']=tuple(sum(row[k][j]*v for k,_,v in cells if k!='port_mouth')/inner for j in (0,1))
    return a
def dates():
    events=[]
    for i,y,span,tbq,*_ in data('accident_base.json')['discharge']:
        x,b,z,t=map(int,re.findall('[0-9]+',span))
        events.append((i,dt.date(y,x,b),dt.date(y+(z<x),z,t),float(tbq)))
    return events
def compare(a,lag=3,window=28,common=True):
    events=dates()
    eligible=sorted(d for d,r in a.items() if all(k in r for k in (['outside','port_mouth','basin'] if common else ['port_mouth'])))
    off=[d for d in eligible if not any(s<=d<=e+lag*day for i,s,e,t in events)]
    for i,s,e,t in events:
        on=[d for d in eligible if s<=d<=e]
        # Avoid making a short gap between successive releases the only baseline.
        left,right=s,e
        for _,x,z,_ in reversed(events):
            if z<left and (left-z).days<=8:left=x
        for _,x,z,_ in events:
            if x>right and (x-right).days<=8:right=z
        before=[d for d in off if left-window*day<=d<left]
        after=[d for d in off if right<d<=right+window*day]
        record=dict(i=i,s=str(s),e=str(e),y=fy(str(s)),days=(e-s).days+1,t=t,pre=list(map(str,before)),on=list(map(str,on)),post=list(map(str,after)),v=vol)
        if before and after and on:
            def avg(group,k,j):return st.mean(a[d][k][j] for d in group)
            def diff(k):
                during=[avg(on,k,j) for j in (0,1)]
                bg=[(avg(before,k,j)+avg(after,k,j))/2 for j in (0,1)]
                return [during[0]-bg[0],during[1]-bg[1],during[0]-bg[1],during[1]-bg[0],*during,*bg]
            record['delta']={k:diff(k) for k in (['outside','inner','basin']+[k for k,_,v in cells] if common else ['port_mouth'])}
        yield record
def val(x,f=.5):return (1-f)*x[0]+f*x[1]

def branch(folder):
    rain={};namie={}
    for r in read(folder,'daily'):
        if r[0]=='K' and r[4]:rain[r[2]]=float(r[4])
    with (folder/'exchange-daily.csv').open(encoding='utf-8-sig') as f:
        for r in list(csv.reader(f))[1:]:
            if r[3]:namie[r[0]]=float(r[3])
    rows=[];look={}
    for r in read(folder,'k-samples'):
        if r[2]!='34(6)':continue
        d=r[0]
        gap=None
        for j in range(366):
            v=rain.get(str(D(d)-day*j))
            if v is None:break
            if v>0:gap=j;break
        x=[gap,wet(d,rain,7),wet(d,rain,14),wet(d,rain,30),wet(d,namie,3)]
        rows.append([*r[:7],*x,*r[7:]])
        look[d]=x
    save(folder/'gw-346.csv','日 時刻 地点 Cs137 H3 全β 構内3日mm 連続0mm日数 構内7日mm 構内14日mm 構内30日mm 浪江3日mm 出口時刻 出口Cs137 出口H3 出口Qm3秒 依頼番号 原表URL 全量仮定比pct 全量仮定m3日',rows)
    return look

def build(folder,samples):
    a=series(folder,samples)
    events=list(compare(a))
    labels={'outside':'港外3点','port_mouth':'港口','inner':'港奥6区画','basin':'全7区画',**{k:l for k,l,v in cells if k!='port_mouth'}}
    rows=[];sensitivity=[]
    for r in events:
        for k,label in labels.items():
            x=r.get('delta',{}).get(k)
            tail=[None]*10 if x==None else [st.mean(x[6:]),st.mean(x[4:6]),val(x),x[2],x[3],val(x,.1),val(x,1),
                          *[val(x)*rate*r['days']*vol/1e5 if k in ('port_mouth','basin') else None for rate in (.2,.44,.8)]]
            rows.append([r['y'],r['i'],r['s'],r['e'],r['t'],label,*['/'.join(r[j]) for j in ('pre','on','post')],*tail])
    save(folder/'gw-reentry.csv','年度 通算 開始 終了 放出兆Bq 地点 前採水日 期間内採水日 後採水日 基準BqL 期間内BqL 上昇BqL ND区間下端 ND区間上端 差_ND10pct 差_ND100pct 換算億Bq_k020 換算億Bq_k044 換算億Bq_k080',rows)
    for w in [14,28,42]:
        for lag in [0,3,7]:
            tests=list(compare(a,lag,w))
            for y in sorted(set(r['y'] for r in tests)):
                ar=[r for r in tests if r['y']==y and 'delta' in r]
                if not ar:continue
                n=sum(r['days'] for r in ar)
                for k in ['port_mouth','basin']:
                    amounts=[sum(r['days']*r['delta'][k][i] for r in ar)*vol*.44/1e5 for i in range(4)]
                    mid=st.mean(amounts[:2]);t=sum(r['t'] for r in ar)
                    sensitivity.append([y,w,lag,labels[k],len(ar),'/'.join(str(r['i']) for r in ar),n,t,mid*1e5/(vol*.44*n),mid,mid/(100*t),*amounts])
    save(folder/'gw-reentry-check.csv','年度 前後日数 終了後除外日数 仮定 対象回数 通算番号 放出日数 放出兆Bq 加重差BqL 半値換算億Bq 対放出pct ND共通0端億Bq ND共通100端億Bq ND別下端億Bq ND別上端億Bq',sensitivity)
    check_internal(folder)
    return dict(events=events,rain=branch(folder))


def check_internal(o):
    """Internal input changes over sample days, an independent sensitivity check."""

    daily=defaultdict(dict)
    for k,nu,d,q,r,r3,r5,nam,s,c0,c1,url in read(o,'daily'):
     if nu=='H-3' and q and c0 and c1:
      daily[d][k]=float(q)*86400*(float(c0)+float(c1))/2/1e5
    sub={r[1]:float(r[9])/int(r[3]) for r in read(o,'balance') if r[2]=='H-3' and r[9]}
    out=[]
    for x in read(o,'reentry'):
     if x[5]!='全7区画' or not x[11]:continue

     n=(D(x[3])-D(x[2])).days+1
     for length in [1,3,7]:
      byperiod=[]
      for date_list in x[6:9]:
       a=[];b=[]
       for d in date_list.split('/'):
        for j in range(length):
         t=str(D(d)-j*day)
         if len(daily[t])!=5 or t[:7] not in sub:continue
         a.append(sum(daily[t].values()));b.append(sub[t[:7]])
       if len(a)==len(date_list.split('/'))*length:byperiod.append([st.mean(a),st.mean(b)])
      if len(byperiod)!=3:continue
      rates=[n*(on-(before+after)/2) for before,on,after in zip(*byperiod)]
      out.append([x[0],x[1],length,n,*rates,*[float(x[i]) for i in (16,17,18)],*[float(x[i])-sum(rates) for i in (16,17,18)]])
    save(o/'H3-known-check.csv','年度 回 平滑日数 放出日数 5排水路差 浄化水差 港内020 港内044 港内080 差引020 差引044 差引080',out)
