"""Sampling bias and sensitivity diagnostics. Rebuild from bundled data."""
from exchange import *
import re
def check(dest,ex=None):
    quiet=ex is not None
    ex=ex or build_exchange(data('parsed_port_leakage.json'))
    rows=ex['rows']
    ev=set();windows=[]
    for _,year,span,*rest in data('accident_base.json')['discharge']:
        nums=re.findall('[0-9]+',str(span))
        if len(nums)!=4:continue
        x,y,z,t=map(int,nums)
        d=dt.date(year,x,y)
        windows.append((d,dt.date(year+(z<x),z,t)))
        while d<=dt.date(year+(z<x),z,t):
            ev.add(str(d));d+=dt.timedelta(days=1)
    g=defaultdict(list)
    daily={d[0]:d for r in rows.values() for d in r['daily']}
    stop=max(rows)
    tides=[d[1] for d in daily.values() if d[1]!=None and '2023-09'<=d[0]<stop]
    q1,_,q3=st.quantiles(tides,n=4)
    if not tides:return []
    for k,r in data('parsed_seaside.json')['stations'].items():
        if k not in ['port_mouth','port_center','port_14_south','port_5_in','port_mouth_ne','port_mouth_e','port_mouth_se']:continue
        for a in r['media']['seawater']:
            d=a[0]
            if not '2023-09'<=d<stop:continue
            if d not in daily:continue
            for j,nu in [(4,'H3'),(2,'Cs137')]:
                if a[j]==None:continue
                val=float(str(a[j]).lstrip('<＜'));det=not str(a[j]).startswith(('<','＜'))
                _,ebb,pump,rain,wind,_=daily[d]
                groups=['ALPS_window' if d in ev else 'outside_window']
                if ebb!=None:groups+=['small' if ebb<=q1 else 'large' if ebb>=q3 else 'medium']
                if rain!=None:groups+=['rain20' if rain>=20 else 'dry' if rain==0 else 'rain1']
                if wind!=None:groups+=['wind3' if wind>=3 else 'windlow']
                for name in groups:g[k,nu,name].append((val if det else 0,val,det))
    with (dest/'exchange-groups.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['station','nu','event','N','detected','mean_lower','mean_upper','ND_median_limit'])
        for k,a in sorted(g.items()):
            limits=[x[1] for x in a if not x[2]]
            row=[*k,len(a),sum(x[2] for x in a),round(mean(x[0] for x in a),5),round(mean(x[1] for x in a),5),st.median(limits) if limits else None]
            w.writerow(row)
            if not quiet and k[1]=='H3' and k[2] in ['ALPS_window','outside_window','small','large'] and k[0] in ['port_center','port_mouth_e','port_mouth','port_5_in']:print(row)
    mouth={r[0]:r[4] for r in data('parsed_seaside.json')['stations']['port_mouth']['media']['seawater'] if r[4]!=None}
    def interval(start,stop,on):
        a=[x for d,x in mouth.items() if str(start)<=d<=str(stop) and (d in ev)==on]
        if not a:return [0,None,None]
        return [len(a),mean(float(x) if type(x)!=str else 0 for x in a),mean(float(str(x).lstrip('<＜')) for x in a)]
    events=[]
    with (dest/'exchange-events.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['first','last','on_n','on_low','on_high','off_n','off_low','off_high','min_diff','max_diff'])
        a=[]
        for begin,end in windows:
            if str(begin)<'2023-09' or str(end)>=stop or str(end+dt.timedelta(days=14))>max(mouth,default=''):continue
            on=interval(begin,end,True)
            off=interval(begin-dt.timedelta(days=14),end+dt.timedelta(days=14),False)
            if on[0] and off[0]:
                delta=[on[1]-off[2],on[2]-off[1]];a.append(delta)
                events.append([str(begin),str(end),*on,*off,*delta]);w.writerow(events[-1])
        if quiet:return events
        print('paired',len(a),sum(x>0 for x,y in a),sum(y<0 for x,y in a),[mean(v) for v in zip(*a)])
    print('ebb thresholds',q1,q3)
    for start,end in [('2014-02','2015-10'),('2015-11','2018-01'),('2018-01','2023-08'),('2023-09','2026-11'),('2025-04','2026-04')]:
        a=[d for d in daily.values() if start<=d[0]<end]
        v=[d[1]*254000/1469692 for d in a if d[1]!=None]
        print(start,end,len(v),mean(v),st.quantiles(v,n=4),sum(d[2]!=None for d in a),sum(d[2] or 0 for d in a),sum(d[0] in ev for d in a))
    for j in ['0','1']:
        a=[r for m,r in rows.items() if '2025-04'<=m<'2026-04']
        for key in ['inside','outside','pair']:
            print(j,key,[round(mean(r[j][key][i] for r in a if r[j][key]),5) for i in (0,1)])
    print('fit',ex['fits'][2][1])
if __name__=='__main__':check(D.parent/'outputs')
