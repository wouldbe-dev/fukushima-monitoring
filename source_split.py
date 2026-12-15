"""Build channel-specific daily low-flow sensitivities. No fitted roof fractions."""
import json, statistics, collections
from pathlib import Path
from compute_port_leakage import DRAIN_PORT_IN_START,DRAIN_SID_MAP,parse_val,supplement
ROOT=Path(__file__).resolve().parent
def read(name):
    return json.loads(next(ROOT/x/name for x in ('cache','data') if (ROOT/x/name).exists()).read_bytes())
def split(port):
    flows=read('parsed_drain_flow.json')['records']
    supplement(flows)
    stations=read('parsed_seaside.json')['stations']
    result=collections.defaultdict(dict)
    for name,start in DRAIN_PORT_IN_START.items():
        if not start:continue
        short=name.removesuffix('排水路')
        flow=flows.get(name,{})
        raw=stations.get(DRAIN_SID_MAP[name],{}).get('media',{}).get('drain',[])
        years=collections.defaultdict(list)
        for d,r in flow.items():
            if r[0]!=None:years[d[:4]].append((d,r[0]))
        for k,nuc,col in [('Cs','Cs-137',2),('H','H-3',4)]:
            obs=collections.defaultdict(dict)
            for row in raw:
                if (v:=parse_val(row[col]))[1]!=None:obs[row[0][:7]][row[0]]=v
            for d,r in flow.items():
                if len(r)>col and (v:=parse_val(r[col]))[1]!=None:obs[d[:7]].setdefault(d,v)
            for y,days in years.items():
                if len(days)<30:continue
                data=collections.defaultdict(list)
                for d,q in days:
                    pts=obs[d[:7]]
                    if not pts:continue
                    source=d if col==2 else min(pts,key=lambda t:abs(int(t[-2:])-int(d[-2:])))
                    if source not in pts:continue
                    data[d[:7]].append((d,q,source,*pts[source]))
                qs=sorted(q for d,q in days)
                for percentile in (10,25,40):
                    threshold=qs[int((len(qs)-1)*percentile/100)]
                    low={src:(det,v) for a in data.values() for d,q,src,det,v in a if 0<q<=threshold}
                    if len(low)<3:continue
                    for m,a in data.items():
                        pairs=[r for r in a if r[0]>=start]
                        if not pairs:continue
                        entry=result[m].setdefault(k+short,dict(n=len(pairs),tests=len({r[2] for r in pairs})))
                        ratios=[]
                        for nd in (0,.25,.5,.75,1):
                            c=statistics.median(v if det else v*nd for det,v in low.values())
                            flux=[(q*(v if det else v*nd),min(q,threshold)*c) for d,q,src,det,v in pairs]
                            total=sum(t for t,_ in flux)
                            ratios.append(round(sum(min(t,b) for t,b in flux)/total,6) if total else 0)
                        entry[str(percentile)]=ratios
    for r in port['monthly']:
        for k,nuc in [('Cs','Cs-137'),('H','H-3')]:
            dr=r['drain'].get(nuc,{})
            for name,hi in dr.get('ch_max',{}).items():
                item=result[r['ym']].setdefault(k+name.removesuffix('排水路'),{})
                item['load']=[dr['ch_min'][name],hi]
    return result
