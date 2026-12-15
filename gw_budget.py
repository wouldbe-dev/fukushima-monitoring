"""Port budget with channel baseflow as an attribution inside the recorded total."""
import csv, json, statistics as st
from pathlib import Path
from collections import defaultdict
from mono import make, fy, wet, mix, save, read, supplement, compute_all, parse_val, ratio
from compute_port_leakage import VORONOI_CELLS, EXCHANGE_RATE
from build_water_points import read_cache
from fetch_levels import merge
ROOT=Path(__file__).resolve().parent
ROUTES=['K','A','BC','物揚場','D']
NU=['Cs-137','H-3']
ND=[.5,.1,1]
def mean(xs):
    a=list(xs)
    return st.mean(a) if a else None
def add(*a):return None if None in a else sum(a)
def cmean(xs,f):
    return mean(v if det else f*v for det,v in map(parse_val,xs) if v is not None)
def direct_inputs():
    urls,water,*_=read_cache()
    merge(urls,water)
    a=defaultdict(list);sd=defaultdict(list);heads=defaultdict(dict)
    for d,src,*v in water.get('地下水ドレン｜観測井 A',[]):
        if len(v)>=4:a[d[:7]].append((v[0],v[3]))
    for s,k in [('SD','海側サブドレン平均'),('GD','地下水ドレン観測井')]:
        for d,src,v,*_ in water.get('水位 T.P. 図読｜'+k,[]):heads[d[:7]][s]=v
    for d,name,cs,h,*_ in list(csv.reader((ROOT/'north56.csv').read_text(encoding='utf-8-sig').splitlines()))[1:]:
        if name.startswith('SD') and h:sd[fy(d)].append(h)
    return a,sd,heads
def observed_routes(folder,full,port,sea,ref):
    data=defaultdict(dict);monthly=[];annual=[];daily=[];audit=[]
    for k in ROUTES:
        s,d,m,a,c=make(folder,sea,k+'排水路',(full,port))
        for nu,day,q,rain,r3,r5,nam,src,lo,hi,url in d:
            daily.append([k,nu,day,q,rain,r3,r5,nam,src,lo,hi,url])
        for src,dest in [(m,monthly),(a,annual),(c,audit)]:dest.extend([[k,*r] for r in src])
        for tag,(params,rows,cap) in s.items():
            nu,y,i,f=tag.split('|')
            for row in rows:
                data[(row[0],nu,float(f),int(i))][k]=[row[5],row[6],row[7],row[10],row[2],row[3],params[5],params[6]]
    head='系統 年度 核種 無雨基準 ND倍率 無雨流量日 無雨実測日 うちND 無雨Q中央値_m3秒 無雨濃度中央値BqL 降雨濃度中央値BqL '
    end=' 対象日 積算日 当日採水日 雨量判定日 排水路負荷億Bq 基底分億Bq 無雨日基底億Bq 全排水路億Bq 既知計億Bq 基底水量m3 対各路pct 対排水路pct 対既知pct'
    save(folder/'gw-routes.csv',head+'月'+end,monthly)
    save(folder/'gw-routes-annual.csv',head+'月数'+end,annual)
    save(folder/'gw-check.csv','系統 核種 月 最大負荷日 採水日 日負荷億Bq 月内比pct 日積算後の月換算億Bq 共通計算億Bq 補完前または同値',audit)
    save(folder/'gw-daily.csv','系統 核種 日 Q_m3秒 東電mm 東電3日mm 東電5日mm 浪江3日mm 採水日 濃度下端BqL 濃度上端BqL 週報',daily)
    outside=[]
    for d,r in sorted(full['5・6号機排水路'].items()):
        if d<'2021-04':continue
        for nu,j in zip(NU,[2,4]):
            det,v=parse_val(r[j]);q=r[0]
            rain=ref.get(d,[None])[0]
            outside.append([nu,d,q,rain,r[j],q*.864*v*(1 if det else .5) if v!=None and q!=None else None])
    save(folder/'gw-outside.csv','核種 採水日 流量m3秒 東電mm 濃度BqL 採水日のみ日換算億Bq_港外参考',outside)
    site={d:v[0] for d,v in ref.items()}
    review=[]
    for y in sorted(set(fy(r[1]) for r in outside)):
        for nu in NU:
            rows=[r for r in outside if fy(r[1])==y and r[0]==nu and r[2]!=None and r[4]!=None]
            dry=[r for r in rows if wet(r[1],site,3)==0 and r[2]>0]
            q=st.median(r[2] for r in dry) if len(dry)>=5 else None
            c=st.median(cmean([r[4]],.5) for r in dry) if q!=None else None
            review.append([y,nu,len(rows),len(dry),q,c,q*c*.864 if c!=None else None])
    save(folder/'gw-outside-dry.csv','年度 核種 測定日数 無雨測定日 無雨Q中央値m3秒 ND半値濃度中央値BqL 参考日負荷億Bq_疎なため港内計外',review)
    return data
def build(folder,shore,ex):
    folder=Path(folder)
    full=read('parsed_drain_flow.json')['records']
    # Reconstruct the former accounting scope from the same revision of observations.
    old={r['ym']:r for r in compute_all(flow_override={k:v for k,v in full.items() if k!='D排水路'})['monthly']}
    added=supplement(full)
    ref=json.loads((ROOT/'mono-rain.json').read_bytes())
    save(folder/'gw-recovered.csv','系統 日 Q_m3秒 東電週報YYMMDD',[[k,d,q,ref[d][1]] for k,d,q in added])
    port=read('parsed_port_leakage.json')['monthly']
    counts=defaultdict(int)
    for k,records in full.items():
        for d,v in records.items():
            if v[0]!=None:counts[k,d[:7]]+=1
    channel_rows=[]
    for record in port:
        m=record['ym']
        for nu in NU:
            a=record['drain'].get(nu,{})
            for name in ['K排水路','A排水路','BC排水路','物揚場排水路','D排水路','C排水路','港湾内合計','港湾外参考計']:
                if name.startswith('港湾'):
                    prefix='in_' if '内' in name else 'out_'
                    lo,hi=a.get(prefix+'min'),a.get(prefix+'max')
                    count=None
                else:
                    lo,hi=a.get('ch_min',{}).get(name),a.get('ch_max',{}).get(name)
                    count=counts[name,m]
                channel_rows.append([m,nu,name,lo,(lo+hi)/2 if hi!=None else None,hi,count,record['nd']])
    save(folder/'drainage-by-route.csv','月 核種 港湾内区分 NDゼロ_億Bq ND半値_億Bq ND限界_億Bq 流量記録日数_当月 月日数',channel_rows)
    routes=observed_routes(folder,full,port,read('parsed_seaside.json')['stations'],ref)
    a,sd,heads=direct_inputs()
    shore_rows={r['m']:r for r in shore['rows']}
    result=[];out=[];prev={};sensitivity=[]
    volume=sum(v for _,_,v in VORONOI_CELLS)
    # Same uncalibrated assumptions as the existing quay and northern panels.
    resistance=120/3e-5+30/2.8e-5
    north=max(0,(1e-4*86400*250*10*5-180*(250+30))/340)
    for r in port:
        m=r['ym']
        if m<'2021-03':continue
        days=r['nd'];y=fy(m)
        for nu,j in zip(NU,[0,1]):
            for nd in ND:
                def bound(obj,l,h):return mix([obj[l],obj[h]],nd) if obj else None
                dr=bound(r['drain'].get(nu),'in_min','in_max')
                sub=r.get('sub_h3') if j else 0
                gross=bound(r['vor'].get(nu),'min','max')
                outside=ex['rows'][m][str(1-j)]['outside']
                bg=mix(outside,nd)
                prevB=prev.get((nu,nd))
                B=gross/(days*EXCHANGE_RATE) if gross!=None else None
                prev[nu,nd]=B
                if m<'2021-04' or dr is None:continue
                pair=mix(ex['rows'][m][str(1-j)]['pair'],nd)
                change=B-prevB if None not in (B,prevB) else None
                factor=volume*EXCHANGE_RATE*days/1e5
                paired=gross+change-factor*pair if None not in (gross,change,pair) else None
                olddr=bound(old[m]['drain'].get(nu),'in_min','in_max')
                target=gross-(bg*volume*EXCHANGE_RATE*days/1e5)+B-prevB if None not in (gross,bg,prevB) else None
                ca=cmean((v[j] for v in a[m]),nd)
                cp=cmean(sd[y],nd) if j else 14.
                cn=cmean([170,'<120','<110','<120','<110','<120',250] if j else [1.7,2.5,'<0.75',1.9,'<1',2.7,'<0.89'],nd)
                # Coast-facing wells, one vote per zone. No No.1-6.
                wf=[cmean(shore_rows[m]['samples'].get(k,[[],[]])[1-j],nd) for k in ['0-1','1-8','2-7','3-4']]
                wall=mean(wf) if None not in wf else None
                def quay(head):
                    if head is None:return None
                    if head<=0:return 0.
                    return None if None in (cp,ca) else (cp*200+ca*60)*86400*6*head/resistance*days/1e5
                direct=[quay(h) for h in [.5,heads[m].get('SD'),heads[m].get('GD')]]
                northload=north*cn*days/1e5
                unit=wall*days/1e5 if wall!=None else None
                active=ROUTES if m>='2022-08' else ROUTES[:-1]
                options=[routes[m,nu,nd,t] for t in range(3)]
                ok=all(k in options[0] for k in active)
                known=add(dr,sub)
                gap=gross-known if ok and None not in (gross,known) else None
                dload=options[0].get('D',[None if 'D' in active else 0])[0]
                correction=dr-olddr-dload if ok and None not in (olddr,dload) else None
                result.append(dict(m=m,y=y,n=nu,f=nd,days=days,g=gross,t=target,p=paired,r=options,old=olddr,fix=correction,d=dload,
                                   chg=change,a=dr,s=sub,q=direct,b=northload,w=unit,ok=ok))
                z=direct[0]
                if ok:
                    bas=add(*(options[0].get(k,[None,None])[1] for k in active))
                    for model,need in [('総移出',gross),('外海月平均',target),('港湾中央同日',paired)]:
                        diff=need-known if None not in (need,known) else None
                        after=diff-z if None not in (diff,z) else None
                        sensitivity.append([y,m,nu,nd,model,bg,pair,change,need,known,bas,z,diff,after,
                                            ratio(z,diff) if diff and diff>0 else None])
                if nd==.5:
                    base=add(*(options[0].get(k,[None,None])[1] for k in active))
                    v=add(*(options[0].get(k,[None]*4)[3] for k in active))
                    z=direct[0]
                    rest=gap-z if None not in (gap,z) else None
                    out.append([y,m,nu,days,gross,olddr,correction,dload,dr,sub,known,base,v,z,northload*.1,unit,gap,rest,add(base,z),
                                ratio(z,gap) if gap and gap>0 else None,target,target-known if ok and None not in (target,known) else None,
                                int(ok),cp,ca,cn,wall,direct[1],direct[2]])
    header='年度 月 核種 日数 総移出 旧排水路合計 週報補完差 D全量 修正排水路合計 浄化水 既知流入 基底分内数 基底水量m3 壁外直接 56号機10pct別案 壁経由1m3日当り 修正残差 直接差引後 基底と壁外の合計 壁外対正残差pct 外海在庫補正必要量 補正残差 系統完備 物揚場代替BqL 北端代替BqL 56代替BqL 壁代替BqL SD水頭別案 GD水頭別案'
    save(folder/'gw-balance.csv',header,out)
    save(folder/'gw-sensitivity.csv','年度 月 核種 ND倍率 必要量方式 港外月平均BqL 港外同日BqL 在庫差億Bq 必要量 既知 基底内数 直接 残差 差引後 説明率pct',sensitivity)
    annual=[]
    for year in sorted(set(r[0] for r in out)):
        for nu in NU:
            group=[r for r in out if r[0]==year and r[2]==nu]
            good=[r for r in group if r[17]!=None and r[11]!=None]
            def tot(i):return add(*(r[i] for r in good)) if good else None
            pos=sum(max(0,r[16]) for r in good)
            explained=sum(min(max(0,r[16]),r[13]) for r in good)
            annual.append([year,nu,len(group),len(good),sum(r[16]<=0 for r in good),*[tot(i) for i in range(3,19)],
                           ratio(tot(13),tot(16)) if good and tot(16)>0 else None,ratio(explained,pos),*[tot(i) for i in (20,21,27,28)]])
    save(folder/'gw-annual.csv','年度 核種 月数 同時比較月数 非正残差月数 '+' '.join(header.split()[3:19])+' 壁外対正残差pct 月別正残差充足pct 外海在庫補正必要量 補正残差 SD水頭別案 GD水頭別案',annual)
    import tracer
    tracer.attach(folder,result,volume)
    return result


_cached={}
def inject(html,folder,shore=None,ex=None,coast=False):
    folder=Path(folder)
    key=(folder.resolve(),(ROOT/'cache/parsed_port_leakage.json').stat().st_mtime_ns if (ROOT/'cache/parsed_port_leakage.json').exists() else 0)
    if key not in _cached:
        if shore is None:
            from shore import payload
            from exchange import build_exchange
            shore=payload(folder/'water.html')
            ex=build_exchange(read('parsed_port_leakage.json'))
        series=build(folder,shore,ex)
        _cached[key]=json.dumps(series,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    js=(ROOT/'gw-audit.js').read_text(encoding='utf-8-sig').replace('/*GW_SERIES*/[]',_cached[key])
    if coast:js=(ROOT/'gw-map.js').read_text(encoding='utf-8-sig')+'\n'+js
    return html.replace('/*GW_PANEL*/',(ROOT/'gw-panel.html').read_text(encoding='utf-8-sig')).replace('/*GW_SCRIPT*/',js)
