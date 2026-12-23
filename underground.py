"""Frozen-soil wall, subdrain pits and groundwater bypass added to the 3D models at build time.

Local metres (+x south, +z west) as in data/viewer.html.gz; heights here are O.P. (T.P. + 1.44 m).
Positions are read from TEPCO figures. Depths are not published per well, so the ones below are schematic.
"""
import json,math,re
import seawall
from pathlib import Path
ROOT=Path(__file__).resolve().parent
# d261126_15-j.pdf page 20, blue line (vector); 1.49 km against the published "about 1,500 m"
RING=[(-264.9,-2.8),(-265.2,58.5),(-271.5,75.8),(-271.5,156.8),(-252.8,156.9),(-241.8,165.4),(-241.8,193.3),(-238.3,197.2),(-238.3,219.1),(-217.3,233.4),(-217.3,241.2),(-28.5,241.6),(-11.3,247.9),(55.5,247.6),(61.0,249.1),(70.5,249.1),(73.2,247.6),(89.2,247.6),(93.3,251.3),(170.4,251.3),(176.4,246.7),(176.4,240.6),(221.2,240.6),(221.5,231.8),(250.5,231.8),(250.6,97.0),(247.4,92.2),(247.4,69.0),(221.2,32.0),(142.6,32.3),(135.3,30.8),(-193.0,30.5),(-193.0,23.7),(-265.2,24.0)]
SPURS=[[(-286.2,-3.1),(-264.9,-2.8)],[(250.6,102.8),(293.6,102.8),(293.6,75.6)]]
TOP,BOTTOM=10,-20                  # published depth: about 30 m
SEA={1,2,201,202,23,24,25,26,27,30,31,32,33,34,53,55,56,57,58,59}
PIPES=[(27,26),(26,25),(25,24),(24,23),(18,19),(51,52),(56,55),(55,53)]      # d261126_14-j.pdf page 2
PIT_BOTTOM=0                       # schematic: just below the pump stop level T.P. -0.65 m
WELL_BOTTOM=8                      # T.P., schematic
# 140520b.pdf page 3 (May 2014), fitted on the twelve wells; numbers are well names
BYPASS=[[1,2,3,4],[1,(-199.5,274.1),(-217.5,506.3),(-75.4,511.0),(-7.5,543.4),(3.1,533.4),(23.8,534.1)],
 [5,(-30.4,350.4),(-8.9,351.1),(0.2,325),6,7,8,(105,367),9,10],[(105,367),(26.6,474.7),(44.7,475.3),(25.2,492.8)],
 [11,12,(299.6,432.9),(297.7,489.7),(25.2,492.8)],[(25.2,492.8),(23.8,534.1),(20,640)]]
OUTFALL=[(20,640),(27.5,534.1),(29,496),(330.3,494.3),(404.6,385.5),(405.6,356.2),(484.0,358.8),(489.0,206.4),(588.9,209.7),(591.9,120.2),(572.6,78.1),(439.2,72.8)]
def pits():
    text=(ROOT/'site_pins.js').read_text(encoding='utf-8-sig')
    table=re.search(r'const sd=\{(.*?)\};',text)[1]
    out={int(n):((int(x)-438)/1.44,(int(z)-189)/1.44) for n,x,z in re.findall(r'(\d+):\[(\d+),(\d+)\]',table)}
    assert len(out)>=40 and SEA<=set(out)
    return out
def walls(path,step=7):
    parts=[]
    for (x,z),(u,v) in zip(path,path[1:]):
        L=math.hypot(u-x,v-z);bar=[(x+u)/2,(z+v)/2,L];rot=math.atan2(z-v,u-x)
        for w,lo,hi,color,alpha in ((1.25,BOTTOM,TOP,'#6595ff',.16),(1.45,TOP-.45,TOP,'#9bbcff',.95),(1.45,BOTTOM,BOTTOM+.4,'#6595ff',.8)):
            parts.append([*bar,w,lo,hi,rot,'box',color,alpha])
        n=max(1,round(L/step))
        parts+=[[x+(u-x)*i/n,z+(v-z)*i/n,.48,.48,BOTTOM,TOP,0,'box','#6595ff',.4] for i in range(n)]
    return [[round(q,3) if isinstance(q,float) else q for q in p] for p in parts]
def extend(model):
    ice=[o for o in model if o['layer']=='ice'];assert len(ice)==1
    ice[0].update(title='陸側遮水壁（凍土壁・全周）',fact='凍土方式。延長約1,500 m、深さ約30 m（東電公表）。1〜4号機の建屋を囲みます。',
        note='平面の線は東電の2026年11月の図から読み取り。上端・下端は一律の模式値で、凍結管の間隔は省略。凍結の状態は示していません。',parts=[p for path in [RING+RING[:1],*SPURS] for p in walls(path)])
    sea=[o for o in model if o['layer']=='sea'];assert len(sea)==1
    sea[0].update(fact='鋼管矢板594本、全長約780 m。長さ約21〜26 m。東電の推定断面では、下端は互層部の下面より数 m下の泥質部にあります（2016年8月）。',
        note='平面の線、上端・下端の段差は東電の2016年8月の図から読み取り。鋼管1本ごとの形は省略。地層はボーリング約10本の間をつないだ推定で、壁の下を回り込む流れがないことまでは確かめられていません。',parts=seawall.parts())
    have={o['title']:o for o in model};old=have['海側サブドレン 1'];place=pits();spot={}
    fact='建屋まわりの地下水をくみ上げる井戸（サブドレンピット）。';note='位置は東電の図の概読。ポンプの停止水位 T.P.−0.65 m（2021年5月以降）を下回る所まで模式的に描いています。実際の底の深さと口径は未確認。'
    for n,(x,z) in sorted(place.items()):
        title=('海側' if n in SEA else '山側')+f'サブドレン {n}';o=have.get(title)
        if o is None:
            o={**old,'title':title,'parts':[[round(x,3),round(z,3),*p[2:]] for p in old['parts']]};model.append(o)
        x,z=o['parts'][0][:2];spot[n]=(x,z);color='#f2d357' if n in SEA else '#7ee081'
        o['parts'][0][8]=color;o['parts'].append([x,z,1.8,1.8,PIT_BOTTOM,10,0,'round',color,.75]);o.update(fact=fact,note=note)
    parts=[]
    for a,b in PIPES:
        (x,z),(u,v)=spot[a],spot[b];parts.append([(x+u)/2,(z+v)/2,math.hypot(u-x,v-z),.9,2,2.9,math.atan2(z-v,u-x),'box','#ff7a7a',1])
    model.append({**old,'title':'サブドレン横引き管','fact':'隣り合うピットをつなぐ集水管。つながりは東電の2026年11月の図。','note':'高さ・口径・経路の細部は未確認のため、ピットの間を直線で結んでいます。','parts':[[round(q,3) if isinstance(q,float) else q for q in p] for p in parts]})
    return model
def patch(viewer):
    """Rewrite the model table inside the detailed viewer page."""
    page=viewer.read_text(encoding='utf8');mark='const data=[';at=page.rindex(mark)+len(mark)-1
    model,size=json.JSONDecoder().raw_decode(page[at:])
    page=page[:at]+json.dumps(extend(model),ensure_ascii=False).replace('</','<\\/')+page[at+size:]
    link='seawall/index-j.html" target="_blank" rel="noopener">海側遮水壁</a>';assert page.count(link)==1
    page=page.replace(link,link+' <a href="https://www.tepco.co.jp/nu/fukushima-np/handouts/2016/images2/handouts_160818_03-j.pdf#page=11" target="_blank" rel="noopener">海側遮水壁の深さと地質</a>')
    viewer.write_text(page,encoding='utf8')
def bypass(wells):
    path=lambda p:[wells[str(q)] if isinstance(q,int) else list(q) for q in p]
    return {'pipes':[path(p) for p in BYPASS],'out':path(OUTFALL),'low':WELL_BOTTOM}
