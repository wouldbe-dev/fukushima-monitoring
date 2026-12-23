"""Build the offline navigation and evidence register. No network or third-party dependencies."""
import csv, json, re, html, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
CSV={
'H3-known-check':'H-3 排水路と浄化水の変動を差し引く試算',
'gw-346':'34(6)の先行降雨と出口','gw-reentry':'H-3 放出回別の同日比較','gw-reentry-check':'H-3 戻り量の仮定別比較',
'gw-k-stats':'K出口・無雨日と季節','gw-k-samples':'K調査と同日の出口','gw-h-pairs':'港外H-3・同時刻の分析計画比較','gw-boundary':'港外通常・日別と潮位傾向','gw-return':'港外候補別の月間残差','gw-kfit':'H-3交換率・学習と検証',
'gw-sensitivity':'港外水・在庫とND条件別の残差','gw-outside-dry':'5・6号機排水路の無雨時参考','gw-annual':'地下水と港湾収支・年度計','gw-balance':'地下水と港湾収支・月別','gw-routes-annual':'5排水路の基底成分・年度計','gw-routes':'5排水路の基底成分・月別','gw-recovered':'5排水路の週報補完','gw-daily':'5排水路の日別照合','gw-outside':'5・6号機排水路・採水日参考','gw-check':'5排水路の月別検算',
'mono-tracer':'⑫が高濃度を保つ仮定の水量比','mono-annual':'物揚場排水路・年度別の基底流試算','mono-monthly':'物揚場排水路・月別の寄与','mono-daily':'物揚場排水路・降雨と採水日の照合','mono-check':'物揚場排水路・復元前後と最大負荷日','mono-recovered':'週報で追加した流量',
'Building-wells':'建屋滞留水と周辺観測孔の水質','drainage-by-route':'排水路別の月間負荷','exchange-daily':'潮位・取水・気象の日別集計','exchange-events':'放出前後の港湾口 H-3','exchange-groups':'潮位・雨・風・放出期間別の比較','exchange-monthly':'海水交換と月間収支の比較','No1-6-autumn':'No.1-6 秋の降雨・水位・濃度','No1-6-fractions':'No.1-6 定例と調査分析の照合','No1-6-paired':'No.1-6 依頼番号ごとの分析','No1-6-reviewed':'No.1-6 調査済み資料・ページ一覧','No1-6-water':'No.1-6 塩化物・水質・浮遊物質','October9-pairs':'10月9日と過去の3孔の変動','shore-monthly':'護岸地下水からの逆算・保存時点の設定','source-budget':'経路別の供給収支・保存時点の設定','SS-Cs137':'浮遊物質・Cs-137 の原表抜粋','Station-index':'観測点と3D位置・深度の根拠'}
# IDs are stable across revisions. New assessments append dated records.
def issue_rows(entries):
    """Accept URL/error pairs and plan/year/error triples from the water fetcher."""
    for item in entries:
        fields=list(map(str,item)) if isinstance(item,(list,tuple)) else [str(item)]
        url=fields.pop(0) if fields and fields[0].startswith("https://") else ""
        yield [html.escape(url,quote=True),html.escape(" ・ ".join(fields),quote=True)]

def records():
    return list(csv.DictReader((ROOT/'hypotheses.csv').open(encoding='utf-8-sig')))
def bridge(folder):
    p=folder/'Integrated-dashboard.html'
    code="""<script id="portalRoute">
function portalTab(){const id=location.hash.slice(1);if(!id)return;if(typeof window.activateTab==='function'){window.activateTab(id);return;}for(const b of document.querySelectorAll('button[data-tab]'))if(b.dataset.tab===id)b.click()}
addEventListener('load',portalTab);addEventListener('hashchange',portalTab);
</script>"""
    if p.exists():
        s=p.read_text(encoding='utf8')
        if 'id="portalRoute"' not in s:
            i=s.lower().rfind('</body>')
            p.write_text(s[:i]+code+s[i:] if i>=0 else s+code,encoding='utf8')
    p=folder/'Fukushima-1F-3D.html'
    if p.exists():
        s=p.read_text(encoding='utf8')
        if 'id="portalRoute"' not in s:
            code="""<script id="portalRoute">
addEventListener('load',()=>requestAnimationFrame(()=>{
 const x=location.hash.slice(1),click=id=>document.getElementById(id)?.click();
 if(['toLocal','bwOpen','studyOpen','audit16','pathsOpen','methodOpen','auOpen','refs'].includes(x))click(x);
 if(x==='oct'){click('auOpen');click('auFocus')}
 if(x==='flow'){areaView(-1);click('follow')}
}));
</script>"""
            i=s.lower().rfind('</body>')
            p.write_text(s[:i]+code+s[i:] if i>=0 else s+code,encoding='utf8')
def coastal_view(folder,viewer):
    # Keep the wide view and legacy geometry in sync without relying on a CDN.
    template=ROOT/"coast-template.html"
    if not template.exists():return
    page=viewer.read_text(encoding="utf8")
    start=page.rindex("const data=[")
    lib=page[page.rindex("<script>",0,start-15)+8:].split("</script>",1)[0]
    if "three.js authors" not in lib:raise ValueError("Embedded Three.js missing")
    data=json.JSONDecoder().raw_decode(page[start+len("const data="):])[0]
    model=data;group=lambda o:"uIce" if o["layer"]=="ice" else "uSea" if o["layer"]=="sea" else "uSub" if "サブドレン" in o["title"] else o["layer"]
    geometry=json.dumps([[group(o),o["parts"]] for o in data],separators=(",",":"))
    arch=page[page.index("function archGeometry("):page.index("const edges=new T.EdgesGeometry(")]
    result=template.read_text(encoding="utf8").replace("/*THREELIB*/",lib).replace("/*ARCH*/",arch).replace("/*LOCALPARTS*/",geometry)
    import calendar
    from exchange import observations, VORONOI_CELLS, point
    _,get=observations()
    raw=(ROOT/'north56.csv').read_bytes()
    (folder/'north56.csv').write_bytes(raw)
    rows=list(csv.reader(raw.decode('utf-8-sig').splitlines()))[1:]
    flows=[]
    for row in csv.DictReader((folder/'exchange-monthly.csv').read_text(encoding='utf-8-sig').splitlines()):
        month=row['z']
        if month<'2022-04':continue
        j=int(row['nu']=='Cs-137')
        days=calendar.monthrange(*map(int,month.split('-')))[1]
        cells=[get(month,i,j) for i in range(7)]
        seven=sum(point(x)*cell[2] for x,cell in zip(cells,VORONOI_CELLS))*days*float(row['k'])/1e5 if all(cells) else None
        flows.append([month,row['nu'],days,seven,float(row['gross']) if row['gross'] else None,float(row['known']) if row['known'] else None])
    from exchange import data
    sea=data('parsed_seaside.json')['stations']
    def co_samples(key):
        return [[d,cs,h] for d,_,cs,_,h,*rest in sea[key]['media']['seawater'] if d>='2022-04' and (cs is not None or h is not None)]
    sites={k:co_samples(k) for k in ['port_5_in','port_in_north','port_shikiritei','port_mouth']}
    bundle=dict(sea=sites,dem=json.loads((ROOT/'north-dem.json').read_bytes()),samples=[a[:6] for a in rows],flows=flows)
    result=result.replace('/*NORTH_UI*/',(ROOT/'north-panel.html').read_text(encoding='utf8')).replace('/*NORTH_MODEL*/',(ROOT/'north-model.js').read_text(encoding='utf8')).replace('/*NORTH_DATA*/',json.dumps(bundle,separators=(',',':')).replace('<',r'\u003c'))
    from quay import render as render_quay
    result=render_quay(result,folder,sea,flows)
    from mono import render as render_mono
    result=render_mono(result,folder,sea)
    from gw_budget import inject
    result=inject(result,folder,coast=True)
    from site_map import inject as inject_site
    result=inject_site(result,model,sea)
    (folder/"Fukushima-Coast-3D.html").write_text(result,encoding="utf8")
    if 'id="wideCoast"' not in page:
        tag='<nav id="views">'
        assert tag in page
        page=page.replace(tag,tag+"""<button id="wideCoast" style="background:#09695e;color:white" onclick="location.href='Fukushima-Coast-3D.html'">敷地全体の3Dマップ</button>""",1)
        viewer.write_text(page,encoding="utf8")

def build(folder,failed=()):
    folder=Path(folder)
    bridge(folder)
    (folder/'No1-6.html').write_bytes((ROOT/'No1-6.html').read_bytes())
    viewer=folder/'Fukushima-1F-3D.html'
    if viewer.exists():
        page=viewer.read_text(encoding='utf8')
        if 'id="case16Menu"' not in page:
            menu="""<script id="case16Menu">
{
const waterPanel=document.getElementById('waterPanel');
if(waterPanel){
 const entry=document.createElement('div');
 entry.innerHTML='<a href="No1-6.html" target="_top" style="display:block;color:#9be7d7;font-weight:bold;padding:6px 0">No.1-6の長期上昇を読む →</a><details><summary>個別の調査・断面を開く</summary></details>';
 waterPanel.prepend(entry);
 const drawer=entry.querySelector('details');
 for(const selector of ['#studyOpen','#showEvidence','#audit16','.waterOpen','#toLocal','#pathsOpen','#auOpen','#bwOpen']){
   const button=waterPanel.querySelector(selector);
   if(button){drawer.append(button);button.style.width='100%'}
 }
}
}
</script>"""
            end=page.lower().rfind('</html>')
            viewer.write_text(page[:end]+menu+page[end:] if end>=0 else page+menu,encoding='utf8')
        coastal_view(folder,viewer)
    # Frozen comparison map; include it in local output as well as the Pages artifact.
    snapshot=ROOT/'data/research/map3d.html'
    if not (folder/'map3d.html').exists():
        (folder/'map3d.html').write_bytes(snapshot.read_bytes())
    def read(name):return (folder/name).read_text(encoding='utf-8-sig')
    def table(name):return list(csv.reader((folder/name).open(encoding='utf-8-sig',newline='')))
    files=[]
    for stem,title in CSV.items():
        p=folder/(stem+'.csv')
        if not p.exists():continue
        a=table(p.name)
        files.append([title,p.name,len(a)-1,'再集計' if stem.startswith(('exchange-','gw-','mono-','drainage-by-route','H3-known-check')) else '保存版',' ・ '.join(a[0][:7])])
    reg=records()
    (folder/'hypotheses.csv').write_bytes((ROOT/'hypotheses.csv').read_bytes())
    a=table('exchange-monthly.csv')[1:]
    recent=[r for r in a if r[1]=='H-3']
    events=table('exchange-events.csv')[1:]
    meta=json.loads(next(ROOT/p/'water_status.json' for p in ('cache','data') if (ROOT/p/'water_status.json').exists()).read_bytes())
    status=meta[0];issues=meta[1]
    from fetch_water_points import read_cache
    _,_,*used=read_cache()
    status=dict(status,used=used[0].get('checked') if used else None,usedCount=used[0].get('loaded') if used else None)
    def safe(s):return html.escape(s,quote=True)
    def report(s):
        out=[];tab=False
        for line in s.splitlines():
            if line.startswith('|'):
                if not tab:out.append('<div class="scroll"><table>');tab=True
                if not line.startswith('|---'):out.append('<tr>'+''.join('<td>'+safe(v)+'</td>' for v in line.strip('|').split('|'))+'</tr>')
                continue
            if tab:out.append('</table></div>');tab=False
            tag='h2' if line.startswith('##') else 'h1' if line.startswith('#') else 'p'
            t=re.sub(r'\[([^\]]+)\]\((https://[^)]+|[a-z-]+\.[a-z]+)\)',r'<a href="\2" target="_blank" rel="noopener">\1</a>',safe(line.lstrip('# ')))
            if t:out.append(f'<{tag}>{t}</{tag}>')
        return ''.join(out)
    data=dict(files=files,reg=reg,review=report(read('exchange-review.md')),guide=read('更新について.txt'),status=status,issues=list(issue_rows(issues)),failed=[safe(x) for x in failed],
        first=recent[0][0],last=recent[-1][0],tide=next((r[0] for r in reversed(recent) if r[3]),'—'),sites=len(table('Station-index.csv'))-1,
        events=len(events),rise=sum(float(r[-2])>0 for r in events),drop=sum(float(r[-1])<0 for r in events),
        graph=[[r[0],float(r[3]) if r[3] else None] for r in recent[-36:]],
        imageNames=sorted(p.name for p in folder.glob('*.png')),glb=(folder/'Fukushima-1F-3D.glb').exists())
    template=(ROOT/'portal.html').read_text(encoding='utf-8-sig')
    from theme import themed
    template=themed(template,'portal')
    page=template.replace('/*DATA*/',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c'))
    tmp=folder/'index.html.tmp';tmp.write_text(page,encoding='utf8');tmp.replace(folder/'index.html')
    print('Index',len(files),'datasets',len(reg),'assessments')
if __name__=='__main__':
    import sys
    build(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT.parent/'outputs')
