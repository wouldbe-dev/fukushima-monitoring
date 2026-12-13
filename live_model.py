import json, math, datetime
from pathlib import Path
from scipy.spatial import Delaunay
from live_flow import sampled
from fetch_levels import SD,GD
import numpy as np,json,sys
from pathlib import Path
from statistics import median
from live_flow import depths,solve,origin,step,map_coordinates

# Trace all starts together, using the same cells and step as the manual cases.
def routes(v,wells):
    p=np.array([[a,b,f] for o in wells for a,b,_,_,lo in [o['parts'][0][:5]] for f in depths(o["label"],4-lo) for sign in (-1,1)])
    stack=[p]
    live=np.ones(len(p),bool)
    for _ in range(130):
        c=((p-origin)/step).T
        u=np.column_stack([map_coordinates(w,c,order=1,mode='nearest') for w in v])
        u[::2]*=-1
        speed=np.linalg.norm(u,axis=1)
        q=p+1.6*u/np.maximum(speed[:,None],1e-10)
        live &= (speed>1e-9)&np.all((q>=[-277.5,-90,0])&(q<=[147.5,90,20]),axis=1)
        if len(stack)>1:live &= np.linalg.norm(q-stack[-2],axis=1)>=1
        if not live.any():break
        p=np.where(live[:,None],q,p)
        stack.append(p)
    a=np.array(stack)[:,:,[0,2,1]]
    a[:,:,1]=4-a[:,:,1]
    out=[]
    for line in a.transpose(1,0,2):
        n=1+np.count_nonzero(np.diff(line,axis=0).any(axis=1))
        out.append(line[:n:3].round(2).tolist()+([] if (n-1)%3==0 else [line[n-1].round(2).tolist()]))
    return {o['label']:[out[i*8+j:i*8+j+2] for j in [0,2,4,6]] for i,o in enumerate(wells)}

walls=[]
for name,pts in [('1・2',[(239,140),(234,102),(248,87),(354,84),(369,102),(369,160)]),
                 ('2・3',[(438,176),(438,126),(433,103),(448,83),(563,82),(583,101),(583,180)]),
                 ('3・4',[(646,145),(653,131),(653,80),(689,80),(690,101),(697,101),(697,153)])]:
    walls.append((np.asarray(pts)-[510,220])*100/167)
def mesh_groups(items, valid, adjusted=False):
    groups = []
    for area in range(4):
        indices = []
        points = []
        for idx, obj in enumerate(items):
            if not obj['label'].startswith(f'No.{area}'):
                continue
            if idx not in valid:
                continue
            x,z,_,_,y = obj['parts'][0][:5]
            indices.append(idx)
            points.append([x,y+int(adjusted and obj["label"] in sampled),z])
        coords = np.asarray(points)
        cells = []
        if len(points) >= 4 and np.linalg.matrix_rank(coords - coords[0]) == 3:
            for simplex in Delaunay(coords).simplices:
                vertices = coords[simplex]
                if abs(np.linalg.det(vertices[1:] - vertices[0])) > 1e-7:
                    cells.append([indices[i] for i in simplex])
        groups.append(cells)
    return groups


def prepare(items,archive,series):
    wells={i:o['label'] for i,o in enumerate(items) if o['label'] in archive['records']}
    if len(wells)!=27:raise ValueError('unrecognized wells')
    months={}
    records=archive['records']
    for i,name in wells.items():
        rows={d:vals for d,*vals in records[name]}
        for group in ['護岸履歴','護岸原表']:
            for key,values in series.items():
                if key.split('(')[0] not in (group+'｜'+name,group+'｜護岸観測孔 '+name):continue
                # Rows with accompanying analyses take priority over single-analyte repeats.
                for row in sorted(values,key=lambda r:sum(r[j]!=None for j in (2,3,5))):
                    d=row[0]
                    datetime.date.fromisoformat(d)
                    for k,j in enumerate((2,3,5)):
                        v=row[j]
                        if v is None:continue
                        n=float(str(v).lstrip('<'))
                        if n>0 and math.isfinite(n):rows.setdefault(d,[None]*3)[k]=v
        records[name]=[[d,*vals] for d,vals in sorted(rows.items())]
        for pos,(d,*vals) in enumerate(records[name]):
            ids=months.setdefault(d[:7],{}).setdefault(i,[None]*3)
            for k,v in enumerate(vals):
                if v is not None:ids[k]=pos
    heads={}
    for name in [SD,GD]:
        for d,_,v in series.get('水位 T.P. 図読｜'+name,[]):
            heads.setdefault(d, {})[name]=v
    paired={d[:7]:[d,a[SD],a[GD]] for d,a in sorted(heads.items()) if SD in a and GD in a}
    archive['heads']=paired
    for month in paired:months.setdefault(month,{})
    shapes=[]; index={}
    def shape(ids):
        key=tuple(sorted(ids))
        if key not in index:
            index[key]=len(shapes)
            shapes.append([mesh_groups(items,set(key),flag) for flag in [False,True]])
        return index[key]
    frames={}
    for month,sites in sorted(months.items()):
        masks=[[shape(i for i,rr in sites.items() if rr[k]!=None and
                 (not skip or not isinstance(records[wells[i]][rr[k]][k+1],str)))
                 for skip in [False,True]] for k in range(3)]
        frames[month]=[sites,masks]

    archive.update(frames=frames,shapes=shapes,updated=max(rr[-1][0] for rr in records.values()))
    old=archive['env']
    def mid(rows,m,col,date=0):
        t=[r[col] for r in rows if r[date][:7]==m and isinstance(r[col],(float,int))]
        return median(t) if t else None
    wells=[o for o in items if o['label'] in archive['records']]
    cache={};env={};paths={}
    for m in archive['frames']:
        fy=int(m[:4])-int(m[5:]<'04')
        sd,coast={2019:(490,100),2020:(450,80),2021:(480,90),2022:(370,100),2023:(300,90),2024:(270,70),2025:(330,80)}.get(fy,(None,None))
        env[m]=old.get(m,[None,sd,coast,None,None,None])
        r,sd,coast=env[m][:3]
        pair=paired.get(m)
        closed=m>='2015-10'
        soil=m>='2015-03'
        frozen=.05 if m>='2018-03' else .35 if m>='2016-03' else 1.
        k=(closed,soil,frozen,m>='2015-09',sd,coast,bool(pair))
        if k not in cache:
            def run(t,delta=None):
                return np.array(solve(0,.35*(coast or 90)/90 if closed else 0,t,0,walls if soil else (),frozen,0 if closed else 2,.04*(sd or 400)/400 if m>='2015-09' else 0,delta))
            cache[k]=(None,None,run(0,0),run(0,1),run(.009,0)) if pair else (run(0),run(.009),None,None,None)
        base,wet,zero,unit,water=cache[k]
        if pair:
            base=zero+(unit-zero)*(pair[1]-pair[2])
            wet=base+(water-zero)
        frac=1 if m<'2014-09' else .25 if m<'2016-03' else .05
        v=base+(wet-base)*(r/150 if r is not None else 1)*frac
        paths[m]=routes(v,wells)
    archive.update(env=env,routes=paths)
    print('monthly scenarios',len(paths),len(cache),flush=True)
    from scipy.stats import spearmanr
    series={}; stats={}
    mm=list(env)
    for name,rows in archive['records'].items():
        by={}
        for row in rows:by.setdefault(row[0][:7],[]).append(row)
        vals=[[mid(by.get(m,[]),m,j) for j in (1,2,3)] for m in mm]
        series[name]=vals
        if name!='No.1-6':continue
        for j in range(3):
            stats[j]=[]
            for k in [0,3,4,5]:
                if k in (3,4):
                    stats[j].extend([[None,0],[None,0]])
                    continue
                for lag in [0,1]:
                    pairs=[(np.log10(vals[i][j]/vals[i-1][j]),env[mm[i-lag]][k]) for i in range(1,len(mm)-1)
                          if vals[i][j] and vals[i-1][j] and env[mm[i-lag]][k]!=None and
                          (int(mm[i][:4])*12+int(mm[i][5:]))-(int(mm[i-1][:4])*12+int(mm[i-1][5:]))==1]
                    stats[j].append([round(float(spearmanr(*zip(*pairs)).statistic),3),len(pairs)])
    archive.update(medians=series,stats=stats)

def recalculate(html,water):
    decoder=json.JSONDecoder()
    def extract(text,token):
        return decoder.raw_decode(text,text.index(token)+len(token))
    items,_=extract(html,'const data=')
    (urls,series),_=extract(water.read_text(encoding='utf8'),'const [urls,D]=')
    token='const archive='
    archive,end=extract(html,token)
    prepare(items,archive,series)
    print('Calculated',archive['updated'],len(archive['heads']),list(archive['frames'])[-1])
    fresh=json.dumps(archive,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    html=html[:html.index(token)+len(token)]+fresh+html[end:]
    html=html.replace('stopMonths();if(frame)changeMonth(0);','stopMonths();changeMonth(months.length);')
    html=html.replace("||reported[0];","||reported[0]||candidates.find(o=>o.label==='No.1-6')||candidates[0];")
    html=html.replace("保存データ更新 ","最新採水日 ")
    html=html.replace('施工・雨量・揚水の試算','水位等を用いた仮説')
    if '/*LIVE-BEGIN*/' in html:
        html=html[:html.index('/*LIVE-BEGIN*/')]+html[html.index('/*LIVE-END*/')+len('/*LIVE-END*/'):]
    code=Path(__file__).with_name('live_panel.js').read_text(encoding='utf-8-sig')
    return html.replace('  updateFlow();','  updateFlow();/*LIVE-BEGIN*/'+code+'/*LIVE-END*/',1)
