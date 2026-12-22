"""Embed the whole-site layout and monthly point series in the wide 3D view."""
import json,re
from pathlib import Path
from fetch_water_points import read_cache
from underground import bypass
import geology
ROOT=Path(__file__).resolve().parent
NUCLIDES=('Cs-137','全β','Sr-90','H-3')
def month(d):return (int(d[:4])-2011)*12+int(d[5:7])-1
def compact(rows):
    """rows of [date, source, Cs-137, gross beta, Sr-90, H-3, ...] -> monthly maxima; a negative value is a detection limit"""
    out={}
    for i,name in enumerate(NUCLIDES,2):
        best={}
        for row in rows:
            v=row[i] if len(row)>i else None
            if v is None or v=='':continue
            nd=isinstance(v,str);x=float(v.lstrip('<')) if nd else float(v)
            if x<=0:continue
            m=month(row[0]);new=(not nd,x)
            if m>=0 and new>best.get(m,(False,0)):best[m]=new
        if best:out[name]=[q for m in sorted(best) for q in (m,float(f'{best[m][1]:.3g}')*(1 if best[m][0] else -1))]
    return out
def series(sea):
    _,water,*_=read_cache()
    out={k:compact(v) for k,v in water.items() if not k.startswith('水位')}
    for s in sea.values():
        for media,group in (('well','護岸履歴'),('drain','排水路'),('seawater','港湾')):
            if media=='seawater' and s['group']!='port' and not s['id'].startswith('T-A'):continue
            rows=s['media'].get(media)
            if rows:out[group+'｜'+s['label']]=compact([[d,0,cs,beta,sr,h] for d,_,cs,beta,h,sr in rows])
    from exchange import data
    dose=data('parsed_plant_ext.json').get('mp_dose') or {}
    for name,values in (dose.get('mps') or {}).items():
        by={}
        for d,v in zip(dose['dates'],values):
            if v is not None:by.setdefault(month(d),[]).append(v)
        if by:out['線量率｜'+name]={'空間線量率':[q for m in sorted(by) for q in (m,float(f'{sum(by[m])/len(by[m]):.3g}'))]}
    return {k:v for k,v in out.items() if v}
def inject(html,model,sea):
    dump=lambda v:json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    pins=(ROOT/'site_pins.js').read_text(encoding='utf-8-sig')
    start,end=pins.index('const root='),pins.index('window.samplingSites=M;')
    slim=[{k:o.get(k) for k in ('layer','title','label','unit','parts')} for o in model]
    site=json.loads((ROOT/'site-map.json').read_text(encoding='utf8'));site['bypass']=bypass(site['wells']);site['geology']=geology.data()
    js=(ROOT/'site-map.js').read_text(encoding='utf8')
    for tag,text in (('/*SITE_DATA*/null',dump(site)),('/*SITE_SERIES*/{}',dump(series(sea))),('/*SITE_MODEL*/[]',dump(slim)),('/*SITE_PINS*/',pins[start:end]+'samplingSites.push(...M);')):
        assert js.count(tag)==1,tag
        js=js.replace(tag,text)
    for tag,text in (('/*SITE_JS*/',js),('/*SITE_PANEL*/',(ROOT/'site-panel.html').read_text(encoding='utf8'))):
        assert html.count(tag)==1,tag
        html=html.replace(tag,text)
    return html
