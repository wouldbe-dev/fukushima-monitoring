"""Build the offline navigation and evidence register. No network or third-party dependencies."""
import csv, json, re, html, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
CSV={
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
function portalTab(){const id=location.hash.slice(1);for(const b of document.querySelectorAll('button[data-tab]'))if(b.dataset.tab===id)b.click()}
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
def build(folder,failed=()):
    folder=Path(folder)
    bridge(folder)
    def read(name):return (folder/name).read_text(encoding='utf-8-sig')
    def table(name):return list(csv.reader((folder/name).open(encoding='utf-8-sig',newline='')))
    files=[]
    for stem,title in CSV.items():
        p=folder/(stem+'.csv')
        if not p.exists():continue
        a=table(p.name)
        files.append([title,p.name,len(a)-1,'再集計' if stem.startswith('exchange-') else '保存版',' ・ '.join(a[0][:7])])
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
