"""Build site-map.json: whole-site terrain, structures, drainage and point positions.

Run by hand only when the source drawings change. Sources
  GSI  : experimental vector tiles z16, DEM5A z15 (DEM10B where 5A is empty)
  TEPCO: site layout (d261126_11-j.pdf), tank list (d261126_07-j.pdf),
         drainage map (data/maps/map_site.jpg), seawater points (seawater_map_form-j.pdf)
Local frame is the one used by coast-template.html: metres, +x south, +z west (inland).
Positions read from drawings are approximate, about 5-30 m.
"""
import json,math,struct,sys,time,urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT=Path(__file__).resolve().parent
TILE=40075016.686*math.cos(math.radians(37.421))/65536      # metres per z16 tile
OX,OZ=607.06,-273.2                                          # origin inside tile 58442/25411
X0,X1,Z0,Z1,STEP=-1750,1500,-150,1750,25
LAYOUT='https://www.tepco.co.jp/decommission/information/committee/roadmap_progress/pdf/2026/d261126_11-j.pdf'
# layout page points -> local metres, fitted so that the drawn tank areas enclose the GSI tank outlines
AFF=((3.282338,.045796,-2490.5349),(.009698,3.793154,-873.4391))
lay=lambda p:(AFF[0][0]*p[0]+AFF[0][1]*p[1]+AFF[0][2],AFF[1][0]*p[0]+AFF[1][1]*p[1]+AFF[1][2])

def get(url,cache):
    p=cache/url.split('//',1)[1].replace('/','_')
    if not p.exists():
        for n in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=30) as r:p.write_bytes(r.read());break
            except urllib.error.HTTPError as e:
                if e.code==404:p.write_bytes(b'');break
                if n==2:raise
            except OSError:
                if n==2:raise
            time.sleep(1+n)
    return p.read_bytes()

# --- minimal vector tile reader -------------------------------------------------
def varint(b,i):
    r=s=0
    while True:
        c=b[i];i+=1;r|=(c&127)<<s;s+=7
        if c<128:return r,i
def fields(b):
    i=0
    while i<len(b):
        k,i=varint(b,i);w=k&7
        if w==0:v,i=varint(b,i)
        elif w==2:n,i=varint(b,i);v=b[i:i+n];i+=n
        else:n=4 if w==5 else 8;v=b[i:i+n];i+=n
        yield k>>3,v
def packed(b):
    i=0;o=[]
    while i<len(b):v,i=varint(b,i);o.append(v)
    return o
def features(b,tx,ty):
    for f,l in fields(b):
        if f!=3:continue
        L=list(fields(l));name=next(v for k,v in L if k==1).decode();ext=next((v for k,v in L if k==5),4096)
        keys=[v.decode() for k,v in L if k==3];vals=[next(iter(fields(v)),(0,None)) for k,v in L if k==4]
        for k,v in L:
            if k!=2:continue
            F=list(fields(v));tags=packed(next((q for e,q in F if e==2),b''));code=None
            for i in range(0,len(tags),2):
                if keys[tags[i]]=='ftCode':
                    kind,raw=vals[tags[i+1]];code=raw if isinstance(raw,int) and kind in(4,5) else (raw>>1)^-(raw&1) if kind==6 else int(struct.unpack('<f',raw)[0]) if kind==2 else int(struct.unpack('<d',raw)[0]) if kind==3 else int(raw)
            g=packed(next(q for e,q in F if e==4));cx=cy=i=0;R=[]
            while i<len(g):
                c,m=g[i]&7,g[i]>>3;i+=1
                if c==7:continue
                for _ in range(m):
                    cx+=(g[i]>>1)^-(g[i]&1);cy+=(g[i+1]>>1)^-(g[i+1]&1);i+=2
                    if c==1:R.append([])
                    R[-1].append(((ty-25411+cy/ext)*TILE-OX,-(tx-58442+cx/ext)*TILE-OZ))
            yield name,next((q for e,q in F if e==3),0),code,R
# --- plane geometry --------------------------------------------------------------
def area(p):return sum(p[i-1][0]*p[i][1]-p[i][0]*p[i-1][1] for i in range(len(p)))/2
def centre(p):
    a=area(p);x0,z0=p[0];u=v=0
    if abs(a)<1e-6:return tuple(sum(q[k] for q in p)/len(p) for k in(0,1))
    for i in range(len(p)):
        x,z,s,t=p[i-1][0]-x0,p[i-1][1]-z0,p[i][0]-x0,p[i][1]-z0;c=x*t-s*z;u+=(x+s)*c;v+=(z+t)*c
    return x0+u/6/a,z0+v/6/a
def inside(x,z,p):
    c=False
    for i in range(len(p)):
        (a,b),(u,v)=p[i-1],p[i]
        if (b>z)!=(v>z) and x<(u-a)*(z-b)/(v-b)+a:c=not c
    return c
def edge(x,z,p):
    best=1e9
    for i in range(len(p)):
        (a,b),(u,v)=p[i-1],p[i];L=(u-a)**2+(v-b)**2;t=max(0,min(1,((x-a)*(u-a)+(z-b)*(v-b))/L)) if L else 0
        best=min(best,math.hypot(x-a-t*(u-a),z-b-t*(v-b)))
    return best
def thin(p,eps):
    if len(p)<3:return p
    (a,b),(u,v)=p[0],p[-1];L=math.hypot(u-a,v-b);far=max(range(1,len(p)-1),key=lambda i:abs((u-a)*(b-p[i][1])-(a-p[i][0])*(v-b))/L if L else math.hypot(p[i][0]-a,p[i][1]-b))
    d=abs((u-a)*(b-p[far][1])-(a-p[far][0])*(v-b))/L if L else math.hypot(p[far][0]-a,p[far][1]-b)
    return thin(p[:far+1],eps)[:-1]+thin(p[far:],eps) if d>eps else [p[0],p[-1]]
R=lambda p:[[round(x,1),round(z,1)] for x,z in p]
def opened(p):return p[:-1] if len(p)>1 and math.dist(p[0],p[-1])<.05 else p

# layout drawing numbers (page.get_drawings order) -> tank areas: name, number, capacity per tank m3
AREAS={175:('G3・G4・G5',118,[(69,1000),(49,1356)]),176:('G1',66,[(66,1356)]),177:('G1南',23,[(8,1160),(15,1330)]),178:('G7',10,[(10,700)]),
179:('G6',38,[(38,1330)]),182:('J2',42,[(42,2400)]),183:('J1',100,[(100,1000)]),184:('H6',35,[(11,1200),(24,1356)]),185:('H5',32,[(32,1200)]),
192:('J3',22,[(22,2400)]),193:('J4',35,[(30,2900),(5,1160)]),194:('J5',35,[(35,1235)]),195:('J6',38,[(38,1200)]),196:('J7',42,[(42,1200)]),
197:('H2',44,[(44,2400)]),198:('H4',86,[(35,1200),(13,1060),(38,1140)]),200:('H3',10,[(10,1356)]),201:('D',41,[(41,1000)]),203:('H1',87,[(87,1220)]),
207:('H8',16,[(16,1000)]),230:('K1南',10,[(10,1160)]),231:('K1北',12,[(12,1200)]),232:('K2',28,[(28,1057)]),244:('K3',12,[(12,700)]),245:('K4（測定・確認用）',35,[(35,1000)]),
304:('B南',7,[(7,1330)]),303:('B',37,[(10,1330),(27,700)])}
GONE={206:'E（解体済み）',191:'J9（解体済み）',190:'J8（解体中）'}
# facilities: drawing number(s) or a point on the layout page, schematic height
PLACES=[('乾式キャスク仮保管設備',[243],8),('サブドレン浄化設備',[239],10),('多核種除去設備（既設ALPS）',[237],12),('増設多核種除去設備',[233],12),('高性能多核種除去設備',[234],12),
('大型機器除染設備',[246],10),('地下水バイパス一時貯留タンク',[202],10),('大型廃棄物保管庫 第一棟',[332],15),('固体廃棄物貯蔵庫 第10棟',[148,146,147],15),('減容処理設備',[151],15),
('雑固体廃棄物焼却設備',[43],20),('増設雑固体廃棄物焼却設備',[137],25),('固体廃棄物貯蔵庫 第3〜8棟',[47],8),('固体廃棄物貯蔵庫 第9棟',[46],10),('車両用スクリーニング・除染場',[221],8),
('JAEA分析施設 第1棟',[225],15),('JAEA分析施設 管理棟',[224],12),('協力企業棟',[160],12),('新事務本館',[161],12),('大型休憩所',[168],30),('入退域管理棟',[171],10),('車両整備場',[250],8),
('使用済セシウム吸着塔一時保管施設',[66,67,68],5),('使用済セシウム吸着塔一時保管施設（西）',[65],5),('廃スラッジ一時保管施設',[69],8),
('免震重要棟',(652,340),0),('共用プール',(817,306),0),('高温焼却炉建屋（第二セシウム吸着装置）',(840,301),0),('サイトバンカ建屋（第三セシウム吸着装置）',(858,284),0),('プロセス主建屋（除染装置）',(855,267),0),('焼却工作建屋（セシウム吸着装置）',(843,267),0)]
MP={'MP-1':155,'MP-2':156,'MP-3':325,'MP-4':157,'MP-5':158,'MP-6':159,'MP-7':324,'MP-8':174}
WASTE={'ff0000':'瓦礫類','00b050':'伐採木','ffff00':'使用済保護衣等'}
WASTE_IDS=[*range(27,43),44,45,48,49,50,51,52,*range(53,65),117,118,122,123,124,126,127,130,131,208]
# drainage traced on the TEPCO map after matching its roads to the GSI roads
trace=lambda pts:[(-1100+.85*x,-250+.85*y) for x,y in pts]
DRAINS={'A排水路':trace([(685,1400),(685,625),(655,560),(655,310),(637,245)]),
'D排水路':trace([(1175,1764),(1175,1500),(1035,1230),(990,1110),(985,665),(745,560),(675,320),(665,262)]),
'物揚場排水路':trace([(945,590),(940,310),(880,292),(730,290),(701,245)]),
'K排水路':trace([(995,665),(1000,512),(1235,510),(1290,524),(1500,520),(1560,505),(1755,500),(1890,296),(1595,302),(1510,115),(1475,75)]),
'BC排水路（C側）':trace([(1185,1764),(1330,1480),(1565,1040),(1750,657),(1878,655),(1878,612),(1850,470),(1862,300)]),
'BC排水路（B側）':trace([(790,1764),(985,1370),(1090,1180),(1100,882),(1330,868),(1660,828)]),
'5・6号機排水路':trace([(640,560),(500,490),(490,567),(190,567),(152,500),(140,330),(72,288)])}
OUTLETS={'drain_K':(1755,500),'drain_BC':(1878,612),'drain_A':(637,245),'drain_D':(665,262),'drain_mono':(701,245),'drain_56':(72,288)}
SEA_PT=lambda X,Y:(-811+(Y-319.6)*21.9,-1030-(X-313.4)*21.9)       # 3.5 km x 1.5 km area sets the scale
SEA={'T-1':(263,308.6),'T-2':(263.8,388.2),'T-0-1':(289,311.2),'T-0-1A':(315.7,311.2),'T-0-2':(315.7,348.8),'T-0-3':(290.6,386.5),'T-0-3A':(314.9,386.5),'T-A1':(331.6,255.9),'T-A2':(331.6,335.5),'T-A3':(331.6,415.8),'T-2-1':(260.6,442.5)}
WELLS={1:(236,569),2:(297,570),3:(369,574),4:(431,575),5:(499,628),6:(567,690),7:(639,695),8:(714,707),9:(790,744),10:(861,781),11:(966,825),12:(1031,839)}

def dem(cache):
    def tile(kind,z,x,y):
        t=get(f'https://cyberjapandata.gsi.go.jp/xyz/{kind}/{z}/{x}/{y}.txt',cache).decode()
        return [[None if v=='e' else float(v) for v in r.split(',')] for r in t.split()] if t else None
    jobs=set()
    def where(x,z,zoom):
        k=2**(16-zoom);u=(58442-(z+OZ)/TILE)/k;v=(25411+(x+OX)/TILE)/k
        return int(u),int(v),min(255,int(u%1*256)),min(255,int(v%1*256))
    nodes=[(x,z) for z in range(Z0,Z1+1,STEP) for x in range(X0,X1+1,STEP)]
    for x,z in nodes:jobs|={('dem5a',15,*where(x,z,15)[:2]),('dem',14,*where(x,z,14)[:2])}
    with ThreadPoolExecutor(4) as pool:T=dict(zip(jobs,pool.map(lambda j:tile(*j),jobs)))
    out=[]
    for x,z in nodes:
        v=None
        for kind,zoom in(('dem5a',15),('dem',14)):
            a,b,i,j=where(x,z,zoom);t=T[kind,zoom,a,b]
            if t:v=t[j][i]
            if v is not None:break
        out.append(None if v is None else round(v,1))
    return out

def pack(poly,groups,n):
    """Schematic tank positions for an area whose individual tanks are not on the GSI map."""
    cap=sum(k*c for k,c in groups)/sum(k for k,_ in groups);full=math.sqrt(cap/math.pi/12)
    for r,gap in [(full,2.2-.15*i) for i in range(9)]+[(full*(1-.03*i),1) for i in range(1,8)]:
        s=2*r+gap;best=[]
        x0=min(p[0] for p in poly);z0=min(p[1] for p in poly);x1=max(p[0] for p in poly);z1=max(p[1] for p in poly)
        ang=max(((math.dist(poly[i-1],poly[i]),math.atan2(poly[i][1]-poly[i-1][1],poly[i][0]-poly[i-1][0])) for i in range(len(poly))))[1]
        cx,cz=(x0+x1)/2,(z0+z1)/2;H=int(math.hypot(x1-x0,z1-z0)/s/1.5)+2
        for ou in range(4):
            for ov in range(4):
                a=[]
                for i in range(-H,H+1):
                    for j in range(-H,H+1):
                        u=(i+j%2/2+ou/4)*s;v=(j+ov/4)*s*.866;x=cx+u*math.cos(ang)-v*math.sin(ang);z=cz+u*math.sin(ang)+v*math.cos(ang)
                        if inside(x,z,poly) and edge(x,z,poly)>r*.7:a.append((x,z))
                if len(a)>len(best):best=a
        if len(best)>=n:break
    c=centre(poly);best.sort(key=lambda p:math.dist(p,c));return best[:n],r

def main(cache,pdf):
    import pymupdf
    if not pdf.startswith(b'%PDF'):raise SystemExit('layout PDF not available')
    page=pymupdf.open(stream=pdf,filetype='pdf')[0];D=page.get_drawings()
    assert len(D)==341 and '2026年11 月26 日' in page.get_text(),'layout drawing changed; review the drawing numbers'
    def shape(n):
        out=[]
        for it in D[n]['items']:
            if it[0]=='l':
                a,b=it[1:3]
                if not out or out[-1][-1]!=(a.x,a.y):out.append([(a.x,a.y)])
                out[-1].append((b.x,b.y))
            elif it[0]=='re':r=it[1];out.append([(r.x0,r.y0),(r.x1,r.y0),(r.x1,r.y1),(r.x0,r.y1),(r.x0,r.y0)])
            elif it[0]=='qu':q=it[1];out.append([(v.x,v.y) for v in(q.ul,q.ur,q.lr,q.ll,q.ul)])
            elif it[0]=='c':
                if not out or out[-1][-1]!=(it[1].x,it[1].y):out.append([(it[1].x,it[1].y)])
                out[-1].append((it[4].x,it[4].y))
        return [[lay(v) for v in p] for p in out]
    ring=lambda n:opened(max(shape(n),key=lambda p:abs(area(p))))
    limit=[shape(n) for n in range(10)];limit=[p for s in limit for p in s]
    flat=[q for p in limit for i in range(1,len(p)) for q in [(p[i-1][0]+(p[i][0]-p[i-1][0])*k/20,p[i-1][1]+(p[i][1]-p[i-1][1])*k/20) for k in range(21)]]
    zmax=lambda x:max([q[1] for q in flat if abs(q[0]-x)<30] or [-1e9])
    tiles=[(x,y) for x in range(58437,58444) for y in range(25408,25416)]
    with ThreadPoolExecutor(4) as pool:raw=list(pool.map(lambda t:get(f'https://cyberjapandata.gsi.go.jp/xyz/experimental_bvmap/16/{t[0]}/{t[1]}.pbf',cache),tiles))
    G=[f for t,b in zip(tiles,raw) for f in features(b,*t)]
    circles={};houses=[];roads=[];rivers=[];shore=[]
    for name,typ,code,rings in G:
        if name=='structurea':
            for p in map(opened,rings):
                a=abs(area(p));c=centre(p) if len(p)>2 else None
                if a>12 and c:
                    k=(round(c[0]/3),round(c[1]/3))
                    if not any((k[0]+i,k[1]+j) in circles for i in(-1,0,1) for j in(-1,0,1)):circles[k]=(*c,math.sqrt(a/math.pi))
        elif name=='building' and typ==3 and len(opened(rings[0]))>2:houses.append(opened(rings[0]))
        elif name=='road' and code in(2701,2703,2711):roads+=rings
        elif name=='river' and code==5201:rivers+=rings
        elif name=='coastline':shore+=rings
    circles=list(circles.values())
    site=lambda x,z:X0+60<x<X1-60 and -100<z<zmax(x)+15
    zones=[];tanks=[];outlines=[ring(n) for n in AREAS]
    for n,(name,count,groups) in AREAS.items():
        p=ring(n);own=[c for c in circles if inside(c[0],c[1],p) or edge(c[0],c[1],p)<4 and not any(inside(c[0],c[1],q) for q in outlines)]
        mapped=abs(len(own)-count)<=max(2,.1*count)
        if mapped:pos=[(x,z,r) for x,z,r in own]
        else:q,r=pack(p,groups,count);pos=[(x,z,r) for x,z in q]
        h=round(min(15,max(6,sum(k*c for k,c in groups)*len(pos)/count/sum(math.pi*r*r for *_,r in pos))),1)
        zones.append([name,count,sum(k*c for k,c in groups),int(mapped),R(p),len(pos)])
        for x,z,r in pos:
            tanks.append([len(zones)-1,round(x,1),round(z,1),round(r,1),h])
        print(name,count,'GSI',len(own),'mapped' if mapped else 'schematic',len(pos),'r',round(pos[0][2],1),'h',tanks[-1][4])
    known=outlines;gone=[ring(n) for n in GONE]+[ring(126),ring(127)]
    near=lambda x,z,ps,d:any(inside(x,z,p) or edge(x,z,p)<d for p in ps)
    other=[[round(v,1) for v in c] for c in circles if site(c[0],c[1]) and not near(c[0],c[1],known,6) and not near(c[0],c[1],gone,8)]
    units=[(-285,-95,290,215),(-945,-30,-725,232)]        # drawn by the existing unit models
    keep=[]
    def share(p,ps):
        xs=[q[0] for q in p];zs=[q[1] for q in p];g=[(min(xs)+(max(xs)-min(xs))*(i+.5)/8,min(zs)+(max(zs)-min(zs))*(j+.5)/8) for i in range(8) for j in range(8)];g=[q for q in g if inside(*q,p)]
        return sum(any(inside(*q,z) for z in ps) for q in g)/max(1,len(g))
    for p in houses:
        x,z=centre(p)
        if not site(x,z) or abs(area(p))<20 or any(a<x<c and b<z<d for a,b,c,d in units) or share(p,known+gone)>.2:continue
        q=opened(thin(p+[p[0]],1));a=abs(area(p));keep.append([4 if a<150 else 7 if a<900 else 11,R(q)] if len(q)>2 else None)
    keep=[k for k in keep if k]
    places=[]
    for name,ref,h in PLACES:
        if isinstance(ref,tuple):x,z=lay(ref);places.append([name,round(x,1),round(z,1),0,[]]);continue
        ps=[ring(n) for n in ref];new=[]
        for p in ps:
            xs=[q[0] for q in p];zs=[q[1] for q in p];grid=[(min(xs)+(max(xs)-min(xs))*(i+.5)/10,min(zs)+(max(zs)-min(zs))*(j+.5)/10) for i in range(10) for j in range(10)];grid=[g for g in grid if inside(*g,p)]
            cover=sum(any(inside(*g,k[1]) for k in keep) for g in grid)/len(grid)
            if cover<.35:
                keep=[k for k in keep if not inside(*centre(k[1]),p)];new.append(R(p))
        x,z=centre(max(ps,key=lambda p:abs(area(p))));places.append([name,round(x,1),round(z,1),h,new])
    waste=[]
    h6=lambda c:'%02x%02x%02x'%tuple(round(v*255) for v in c)
    for n in WASTE_IDS:
        p=ring(n)
        if abs(area(p))>120:waste.append([WASTE[h6(D[n]['color'])],R(p)])
    clip=lambda L,e:[R(thin(p,e)) for p in L if any(site(*q) for q in p)]
    data=dict(grid=[X0,X1,Z0,Z1,STEP],dem=dem(cache),zones=zones,tanks=tanks,other=other,buildings=keep,places=places,waste=waste,
        gone=[[v,*map(round,centre(ring(k)))] for k,v in GONE.items()],
        roads=clip(roads,1.2),rivers=clip(rivers,2),limit=[R(p) for p in limit],
        coast=[R(thin(p,1.5)) for p in shore if any(X0-300<q[0]<2100 for q in p)],
        drains={k:R(v) for k,v in DRAINS.items()},outlets={k:R(trace([v]))[0] for k,v in OUTLETS.items()},
        mp={k:R([centre(ring(n))])[0] for k,n in MP.items()},sea={k:R([SEA_PT(*v)])[0] for k,v in SEA.items()},
        wells={str(k):[round(-219.8+(x-170)*.56,1),round(147+(y-350)*.585,1)] for k,(x,y) in WELLS.items()})
    (ROOT/'site-map.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    print({k:len(v) for k,v in data.items()},'bytes',(ROOT/'site-map.json').stat().st_size)
if __name__=='__main__':
    cache=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'cache/site-map';cache.mkdir(parents=True,exist_ok=True)
    main(cache,get(LAYOUT,cache))
