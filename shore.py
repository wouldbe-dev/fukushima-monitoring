"""Shared monthly inputs for the offshore mass-balance sensitivity viewer."""
import json,collections,base64
from pathlib import Path
ROOT=Path(__file__).resolve().parent
FRONT='0-1 0-3-1 1-9 2-7 3-5'.split()
BELT=FRONT+' 0-1-2 0-3-2 1-8 1-11 2-6 2-8 3-4'.split()
def payload(water):
    s=water.read_text(encoding='utf8')
    marker='const [urls,D]='
    _,series=json.JSONDecoder().raw_decode(s,s.index(marker)+len(marker))[0]
    src=next(ROOT/p/'parsed_port_leakage.json' for p in ('cache','data') if (ROOT/p/'parsed_port_leakage.json').is_file())
    port=json.loads(src.read_bytes())
    wells=collections.defaultdict(dict)
    for prefix in ('護岸履歴｜護岸観測孔 No.','護岸原表｜No.','港湾｜港湾口北東側','港湾｜港湾口東側','港湾｜港湾口南東側'):
        for key,rr in series.items():
            if not key.startswith(prefix):continue
            n=prefix[3:] if prefix.startswith('港湾') else key[len(prefix):].split('(')[0]
            if n not in BELT and not n.startswith('港湾'):continue
            for r in sorted(rr,key=lambda r:sum(r[i]!=None for i in (2,3,5))):
                for i,j in enumerate([5,2]):
                    if r[j]!=None:wells[n].setdefault(r[0],[None,None])[i]=r[j]
    by=collections.defaultdict(dict)
    for n,days in wells.items():
        for d,row in days.items():
            for i,v in enumerate(row):
                if v!=None:by[d[:7]].setdefault(n,[[],[]])[i].append(v)
    levels={d[:7]:v for d,_,v in series.get('水位 T.P. 図読｜地下水ドレン観測井',[])}
    acc=json.loads((ROOT/'data/accident_base.json').read_bytes())
    rain=dict(acc['rain_m'])
    aux=collections.defaultdict(lambda:collections.defaultdict(list))
    cols={'sr18':('護岸履歴｜護岸観測孔 No.1-8',4),'srNorth':('港湾｜港湾内 北側',4),'srMouth':('港湾｜港湾口（1F港湾口）',4),'cl19':('護岸原表｜No.1-9(深掘)',10),'cl27':('護岸原表｜No.2-7',10),'transfer':(None,2)}
    for key,(site,j) in cols.items():
        for rec in series.get(site,[]) if site else acc['gwd']:
            if len(rec)>j and isinstance(rec[j],(float,int)):
                aux[rec[0 if site else 1][:7]][key].append(rec[j])
    from source_split import split
    splits=split(port)
    rows=[]
    for r in port['monthly']:
        m=r['ym']
        if m<'2014-01':continue
        x=dict(m=m,split=splits[m],rain=rain.get(m),days=r['nd'],samples=by[m],head=levels.get(m),sub=r.get('sub_h3'))
        for k,nuc in [('h','H-3'),('c','Cs-137')]:
            v=r['vor'].get(nuc);d=r['drain'].get(nuc)
            if v:x[k]=[v['min'],v['max'],v['st']]
            if d:x[k+'d']=[d['in_min'],d['in_max'],d['days']]
            if k=='c' and d:x['K']=[d['ch_min'].get('K排水路'),d['ch_max'].get('K排水路')]
        x['aux']={k:sum(aux[m][k])/len(aux[m][k]) if aux[m][k] else None for k in cols}
        rows.append(x)
    from sediment import get_inputs
    return dict(sed=get_inputs(),front=FRONT,belt=BELT,rows=rows,stamp=port['updated_at'][:10])

def build(water):
    data=payload(water)
    from exchange import build_exchange
    data['ex']=build_exchange(json.loads(next(ROOT/p/'parsed_port_leakage.json' for p in ('cache','data') if (ROOT/p/'parsed_port_leakage.json').is_file()).read_bytes()),water.parent)
    html=(ROOT/'shore.html').read_text(encoding='utf-8-sig').replace('/*INPUT*/',json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c'))
    for suffix in ('html','js'):
        html=html.replace('/*EXCHANGE.'+suffix+'*/',(ROOT/('exchange.'+suffix)).read_text(encoding='utf-8-sig'))
        html=html.replace('/*MULTI.'+suffix+'*/',(ROOT/('multi.'+suffix)).read_text(encoding='utf-8-sig'))
    from theme import themed
    from gw_budget import inject
    html=inject(html,water.parent,data,data['ex'])
    html=themed(html,'shore')
    dest=water.with_name('shore.html')
    tmp=dest.with_suffix('.tmp')
    tmp.write_text(html,encoding='utf8');tmp.replace(dest)
    return html

def install(html,water,three):
    a,b='<!--SHORE-BEGIN-->','<!--SHORE-END-->'
    if a in html:html=html[:html.index(a)]+html[html.index(b)+len(b):]
    raw=build(water)
    blob=base64.b64encode(raw.encode()).decode()
    button='<button type="button" style="background:#126565;color:white;padding:7px;border-radius:6px;cursor:pointer" onclick="showShore()">港湾収支・海底被覆</button>'
    button+='<button type="button" style="background:#15537a;color:white;padding:7px;border-radius:6px;cursor:pointer" onclick="showShore(true)">広域3D・海水交換</button>'
    button+='<button type="button" style="background:#08786b;color:white;padding:7px;border-radius:6px" onclick="showShore(false,true)">地下水の寄与</button>'
    extra=''
    if three:
        marker='<button id="bwOpen"'
        extra=(ROOT/'shore3d.js').read_text(encoding='utf-8-sig')
        if 'window.shoreScene?.()' not in html:html=html.replace('  updateFlow();','  updateFlow();window.shoreScene?.();',1)
        button+='<div id="shoreState" class="hint"></div>'
    else:
        marker='<a id="waterExplorer"'
    if marker not in html:raise ValueError('missing shore anchor')
    ui=button+'''<dialog id="shoreDialog" style="width:96vw;height:94vh;max-width:1450px;background:#102330;padding:5px;border:1px solid #567;color:white"><button style="float:right;background:#225368;color:white;padding:6px" onclick="document.getElementById('shoreDialog').close()">閉じる ×</button><iframe title="地下水と港湾収支" id="shoreFrame" style="width:100%;height:calc(100% - 36px);border:none"></iframe></dialog>
<script>
function showShore(wide=false,audit=false){
 const d=document.getElementById('shoreDialog'),f=document.getElementById('shoreFrame');
 if(d.parentNode!==document.body)document.body.append(d);d.showModal();
 const sync=()=>{if(window.shoreMonth)f.contentWindow.goMonth?.(window.shoreMonth());f.contentWindow.openWide?.(wide);if(audit){const a=f.contentDocument.getElementById('gwDetails');a.open=true;a.scrollIntoView()}};
 if(!f.srcdoc){f.onload=sync; f.srcdoc=new TextDecoder().decode(Uint8Array.from(atob('''+repr(blob)+'''),c=>c.charCodeAt(0)))}else sync()
}
window.addEventListener('load',()=>{'''+extra+'''});
</script>'''
    from theme import themed
    return themed(html.replace(marker,a+ui+b+marker,1),'viewer' if three else 'dashboard')

def patch_dashboard(folder):
    dest=folder/'Integrated-dashboard.html'
    if dest.exists():
        html=install(dest.read_text(encoding='utf8'),folder/'water.html',False)
        # Update the embedded original dashboard as well as its common panel.
        token='"port_leakage":'
        if token in html:
            start=html.index(token)+len(token)
            _,end=json.JSONDecoder().raw_decode(html,start)
            from source_split import read
            html=html[:start]+json.dumps(read('parsed_port_leakage.json'),ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')+html[end:]
        tmp=dest.with_suffix('.tmp')
        tmp.write_text(html,encoding='utf8');tmp.replace(dest)
