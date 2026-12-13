"""Inject the same standalone explorer into an existing local 3D viewer."""
import base64
import gzip
from pathlib import Path

def embed(html,water):
    from live_model import recalculate
    html=recalculate(html,water)
    for tag in ('ATLAS','PINS'):
        a,b='<!--'+tag+'-BEGIN-->','<!--'+tag+'-END-->'
        if a in html:html=html[:html.index(a)]+html[html.index(b)+len(b):]
    if '<button id="bwOpen"' not in html or 'new ResizeObserver(resize)' not in html:
        raise ValueError('Unsupported 3D template')
    blob=base64.b64encode(gzip.compress(water.read_bytes(),mtime=0)).decode()
    ui="""<!--ATLAS-BEGIN--><style>
#sitePins{position:absolute;inset:0;pointer-events:none;z-index:5;overflow:hidden}
#sitePins .waterPin{position:absolute;pointer-events:auto;white-space:nowrap;font:bold 12px/17px sans-serif;padding:2px 6px;background:#0e4449;color:#e3fffa;border:1px solid #68ddc7;border-radius:10px}
#sitePins .waterPin:hover{background:#875521;z-index:6}
.waterPin:before{content:"";position:absolute;top:50%;left:50%;height:1px;background:#7ee4d7;transform-origin:0 0;transform:rotate(var(--angle));width:var(--length);z-index:-1;pointer-events:none}
#pinGroup,#pinPick{width:100%;margin:3px 0}
</style>
<button style="width:100%;margin-bottom:5px;background:#146965" onclick="openAtlas()">水質・水位 ｜ 全地点を検索</button>
<select id="pinGroup" aria-label="3D採水点の分類"><option value="">3D採水点を表示（分類を選択）</option></select>
<select id="pinPick" aria-label="採水地点"><option value="">地点を選んで拡大</option></select>
<button id="pinView" style="width:100%">選択地点の濃度・水位</button>
<p class="hint">地点名をクリックで履歴を表示。図から読んだ概略位置・区域代表を含みます。</p>
<dialog id="atlasDialog" style="width:96vw;max-width:1420px;height:94dvh;padding:9px"><div class="row"><b>観測記録</b><button class="push" onclick="this.closest('dialog').close()">3Dに戻る</button></div><iframe id="waterAtlas" title="水質と水位" style="border:none;width:100%;height:calc(100% - 42px)"></iframe></dialog>
<script>
let atlasReady;
async function openAtlas(site){
 if(typeof stopMonths==='function')stopMonths();
 const dlg=document.getElementById('atlasDialog'),f=document.getElementById('waterAtlas');
 if(dlg.parentElement!==document.body)document.body.appendChild(dlg);
 if(!dlg.open)dlg.showModal();
 if(!atlasReady)atlasReady=(async()=>{
   const bytes=Uint8Array.from(atob('PAYLOAD'),c=>c.charCodeAt(0));
   const html=await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
   await new Promise(resolve=>{f.onload=resolve;f.srcdoc=html})
 })();
 await atlasReady;
 if(site)f.contentWindow.showSite(site);else f.contentWindow.change(0)
}
</script><!--ATLAS-END-->""".replace('PAYLOAD',blob)
    html=html.replace('<button id="bwOpen"',ui+'<button id="bwOpen"',1)
    if 'window.drawSitePins?.()' not in html:
        html=html.replace('if(!localView)drawSamples();','if(!localView)drawSamples();window.drawSitePins?.();')
        html=html.replace("dot.onclick=()=>{select(data.indexOf(o));","dot.onclick=()=>{if(window.visitObject?.(o))return;select(data.indexOf(o));")
        html=html.replace('select(hit?hit.object.userData.index:-1);','if(hit&&window.visitObject?.(data[hit.object.userData.index]))return;select(hit?hit.object.userData.index:-1);')
        html=html.replace("$('find').onclick=()=>select(i,true);","window.linkSeries?.(o);$('find').onclick=()=>select(i,true);")
        html=html.replace("function reset(){\n    closeLocal();","function reset(){\n    if($('pinGroup')?.value){$('pinGroup').value='';$('pinGroup').onchange()}\n    closeLocal();")
    script=Path(__file__).with_name('site_pins.js').read_text(encoding='utf-8-sig')
    from shore import install
    html=install(html,water,True)
    return html.replace('</html>','<!--PINS-BEGIN--><script>'+script+'</script><!--PINS-END--></html>')

def attach(viewer,water):
    fresh=embed(viewer.read_text(encoding='utf8'),water)
    tmp=viewer.with_suffix('.new')
    tmp.write_text(fresh,encoding='utf8')
    tmp.replace(viewer)
