// Station locations were scaled from the 2019 report relative to both turbine halls.
// Groundwater concentrations represent the historical pre-pumping samples only.
const gwGroup=new T.Group();world.add(gwGroup);
const pits=[
 [71,-813,93,'2017-07',1.7,170,2],
 [74,-715,96,'2018-03',2.5,'<120',4.8],
 [76,-735,165,'2017-05','<0.75','<110',1.8],
 [88,-911,264,'2017-05',1.9,'<120',2.9],
 [93,-961,167,'2017-05','<1','<110',4.2],
 [94,-960,106,'2018-03',2.7,'<120',2.2],
 [95,-929,91,'2017-07','<0.89',250,1.4]
];
let pitIndex=0;
const gwKey=document.createElement('div');gwKey.id='gwKey';stage.append(gwKey);
const dots=pits.map(([n,x,z],i)=>{
 let o=new T.Mesh(cyl,new T.MeshBasicMaterial({color:0xffffff}));o.position.set(x,6,z);o.scale.set(7,3,7);gwGroup.add(o);
 pin('gw','No.'+n,x,7,z,'gw','terrain');const m=marks.at(-1);
 m.b.onclick=()=>{pitIndex=i;recalc()};o.userData.pit=i;targets.push(o);return o
});
const grid=new T.BufferGeometry(),shade=new T.Mesh(grid,new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,transparent:true,opacity:.94}));
gwGroup.add(shade);
const verts=[],cols=[],indexes=[],weights=[];
for(let j=0;j<=17;j++)for(let i=0;i<=25;i++){
 let x=-963+10*i,z=92+10*j,k=j*26+i;
 verts.push(x,0,z);cols.push(0,0,0);
 weights.push(pits.map(p=>1/Math.max(1,(p[1]-x)**2+(p[2]-z)**2)));
 if(i&&j)indexes.push(k-27,k-1,k,k-27,k,k-26)
}
grid.setAttribute('position',new T.Float32BufferAttribute(verts,3));grid.setAttribute('color',new T.Float32BufferAttribute(cols,3));grid.setIndex(indexes);
const arrows=[];
for(let x of [-919,-837,-757])for(let z of [38,214]){
 let arrow=new T.ArrowHelper(new T.Vector3(0,0,-1),new T.Vector3(x,5,z),70,0xffffff,13,10);
 gwGroup.add(arrow);arrows.push([arrow,z])
}
const par=[['landH','陸水頭 m',1,9,.5,5],['seaH','海水頭 m',-1,1,.1,0],['perm','K ×10⁻⁴ m/s',.1,3,.1,1],['pumping','揚水 m³/日',0,500,10,250],['sink','建屋 m³/日',0,60,5,30],['reach','港内移行 %',0,100,1,10]];
for(let [id,label,min,max,step,v] of par)$('params').insertAdjacentHTML('beforeend','<label>'+label+'<input type="range" id="'+id+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+v+'"><output id="'+id+'Val"></output></label>');
const yr=m=>+m.slice(0,4)-(+m.slice(5,7)<4?1:0);
const years=[...new Set(northData.flows.map(a=>yr(a[0])))].reverse();
for(let y of years)$('fy').add(new Option(y+'年度'+(northData.flows.filter(a=>yr(a[0])===y).length<24?'（途中）':''),y));
const num=(x,n=2)=>x==null?'欠測':x.toLocaleString('ja-JP',{maximumFractionDigits:n});
const avg=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
const val=v=>String(v).startsWith('<')?+v.slice(1)*+$('nd').value:+v;
const table=(cols,rows)=>'<table><thead><tr>'+cols.map(s=>'<th>'+s+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(s=>'<td>'+s+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
const nuNames=['Cs-137','H-3','全β','Sr-90'];
function pairs(year,j,key){
 function grouped(site){
  let d=new Map;
  for(let r of northData.sea[site]){
   if(yr(r[0])!==year||r[j]==null)continue;
   let s=String(r[j]).trim().replace('＜','<'),v=+s.replace('<','');
   if(!Number.isFinite(v)||v<0||s==='')continue;
   let a=d.get(r[0])||[0,0,0];a[0]+=s.startsWith('<')?0:v;a[1]+=v;a[2]++;d.set(r[0],a)
  }
  return d
 }
 let a=grouped('port_5_in'),b=grouped(key),up=0,down=0,same=0,delta=[];
 for(let [date,[lo,hi,n]] of a){
  if(!b.has(date))continue;
  let [l,h,m]=b.get(date);
  if(lo/n>h/m)up++;else if(hi/n<l/m)down++;else same++;
  delta.push((lo+hi)/2/n-(l+h)/2/m)
 }
 return [nuNames[j-1],delta.length,up,down,same]
}
function recalc(){
 const n=$('nu').selectedIndex,year=+$('fy').value,rows=northData.samples.filter(a=>yr(a[0])===year);
 for(let [id] of par)$(id+'Val').textContent=$(id).value;
 let [land,sea,k,p,b,f]=par.map(([id])=>+$(id).value);
 const D=k*.0001*86400*250*10,q=(D*(land-sea)-180*(p+b))/340,node=sea+q*160/D;
 const head=z=>z<=120?sea+q*(z+40)/D:node+(land-node)*(z-120)/180;
 const a=pits.map(r=>val(r[n+4])),lo=Math.min(...a),hi=Math.max(...a);
 weights.forEach((weights,i)=>{
 let q=weights.reduce((s,x,j)=>s+a[j]*x,0)/weights.reduce((s,x)=>s+x,0),v=(q-lo)/(hi-lo||1);
 let c=new T.Color(0x3679ab).lerp(new T.Color(0x55ddd1),Math.min(1,v*2)).lerp(new T.Color(0xffcb57),Math.max(0,v*2-1));
 grid.attributes.color.setXYZ(i,c.r,c.g,c.b);
 grid.attributes.position.setY(i,head(verts[3*i+2]))
 });
 grid.attributes.color.needsUpdate=grid.attributes.position.needsUpdate=true;grid.computeBoundingSphere();
 arrows.forEach(([o,z])=>{let flux=z<120?q:q+p+b,sign=Math.sign(flux);o.visible=Math.abs(flux)>.01;
 o.position.set(o.position.x,head(z)+3,z+sign*35);o.setDirection(new T.Vector3(0,0,-sign));o.setColor(sign>0?0xf8ffff:0xff8c99)});
 dots.forEach((o,i)=>{o.position.y=head(pits[i][2])+1;o.material.color.set(i===pitIndex?0xff7333:0xffffff)});
 const t=pits[pitIndex];
 $('sampleInfo').textContent='No.'+t[0]+' ｜ '+t[3]+' ｜ '+nuNames[n]+' '+t[n+4]+' Bq/L';
 gwKey.innerHTML='復旧前の参考分布 ｜ '+nuNames[n]+'（Bq/L）<div id="ramp"></div>'+num(lo)+' 〜 '+num(hi)+'　白矢印＝海向き　桃＝陸向き';
 $('pairResult').innerHTML=table(['取水口','日数','高い','低い','不明'],[1,2].map(j=>pairs(year,j,$('seaSite').value)));
 const samples=(key,j)=>rows.filter(r=>r[1].startsWith(key)&&r[2+j]!=='');
 const details=nuNames.map((nu,j)=>{let d=samples($('series').value,j),det=d.filter(x=>!x[2+j].startsWith('<'));return [nu,det.length+'/'+d.length,d.length?d.at(-1)[0].slice(2):'—',d.length?d.at(-1)[2+j].replace('<','＜'):'—']});
 $('raw56').innerHTML=table(['Bq/L','検出/測定','最終日','直近値'],details);
 let m=northData.flows.filter(r=>yr(r[0])===year&&r[1]==='Cs-137');
 const days=m.reduce((s,r)=>s+r[2],0);
 const flows=nuNames.slice(0,2).map((nu,j)=>{
 let d=samples('SD',j),c=$('source').value==='pit'?avg(pits.map(r=>val(r[j+4]))):avg(d.map(r=>val(r[j+2])));
 let ms=northData.flows.filter(r=>yr(r[0])===year&&r[1]===nu),idx=+$('area').value;
 let gross=ms.length&&ms.every(r=>r[idx]!=null)?ms.reduce((s,r)=>s+r[idx],0):null;
 let load=c==null?null:Math.max(0,q)*c*days/1e5;
 return {nu,c,gross,load,pct:rate=>load==null||!gross?'—':num(load*rate/gross,4)+'%'}
 });
 $('answer').innerHTML='<small>'+m[0][0]+' 〜 '+m.at(-1)[0]+' ・ '+days+'日換算</small><strong>'+num(Math.abs(q),1)+' m³/日</strong> '+(q>0?'海向き':q<0?'陸向き':'均衡')+'<br>揚水域の仮想水頭 T.P. '+num(node)+' m<br>港内到達 '+num(Math.max(0,q)*f/100)+' m³/日'+(node<0?'<br>負の水頭。過大揚水の可能性。':'')+table(['核種','Bq/L','億Bq','寄与率'],flows.map(d=>[d.nu,num(d.c),d.load==null?'—':num(d.load*f/100,4),d.pct(f)]))+'<small>総移出（億Bq） '+flows.map(d=>d.nu+' '+num(d.gross)).join(' ／ ')+'</small>';
 let oq=+$('otherQ').value;
 $('otherAnswer').textContent=oq>=1&&oq<=100000?flows.map(d=>d.nu+' '+(d.gross?num(d.gross*1000/days/oq)+' Bq/L':'欠測')).join(' ／ '):'1〜100000の範囲で入力';
 $('sensitivity').innerHTML=table(['到達率','Cs-137','H-3'],[0,10,50,100].map(x=>[x+'%',...flows.map(d=>d.pct(x))]))+'<p>各核種が総移出の1%に達するための港内到達流量（m³/日）</p>'+flows.map(d=>d.nu+' '+(d.c&&d.gross?num(d.gross*1000/days/d.c,1):'—')).join(' ／ ');
 draw();
}
function resetNorth(){$('otherQ').value=100;$('seaSite').selectedIndex=0;$('series').selectedIndex=0;for(let [id,l,a,b,s,v] of par)$(id).value=v;$('fy').value=years.includes(2025)?2025:years[0];$('area').value=3;$('source').value='pit';$('nd').value=.5;$('nu').selectedIndex=0;recalc()}
$('restore').onclick=resetNorth;
$('northPanel').oninput=recalc;resetNorth();
