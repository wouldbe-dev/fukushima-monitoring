const qInputs=/*QUAY_DATA*/{};
const qNames=['Cs-137','H-3'];
const qZones=[
 ['物揚場側',-480,-21,200,'従来の物揚場寄りの護岸。壁外の現地地下水濃度は不明です。'],
 ['北端外側',-337,-53,60,'1号機側の壁端より北の比較区間。壁内側の観測井Aを参照。新設ヤードを流出幅に含めません。'],
 ['南端外側',340,-91,80,'4号機側の壁端より南。観測井Eを参照。港外への流出と港内への移行を分けます。']
];
const qSeries=[['dh','水頭差 m',-1,2,.1,.5],['depth','飽和厚 m',1,15,1,6],['factor','砂岩K倍率',.2,3,.1,1],['sRate','南→港内 %',0,100,5,0],['pRate','物揚場→港内 %',0,100,5,100],['aRate','北端→港内 %',0,100,5,100]];
const qYears=[...new Set(Object.keys(qInputs).map(yr))].reverse();
for(let y of qYears)$('qYear').add(new Option(y+'年度'+(Object.keys(qInputs).filter(m=>yr(m)===y).length<12?'（途中）':''),y));
for(let [k,label,min,max,step,v] of qSeries)$('qSliders').insertAdjacentHTML('beforeend','<label>'+label+'<input type="range" id="qq'+k+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+v+'"><output id="qv'+k+'"></output></label>');
const qGroup=new T.Group();world.add(qGroup);
const qCaption=document.createElement('div');qCaption.id='qCaption';stage.append(qCaption);
let qActive=0,qCSV=[],qPins=[];
function qBox(x,y,z,w,b,d,color,opacity){
 const o=new T.Mesh(cube,new T.MeshLambertMaterial({color,transparent:true,opacity,depthWrite:false}));o.position.set(x,y,z);o.scale.set(w,b,d);qGroup.add(o);return o
}
const qPad=qBox(-222,2.8,-113,136,1,46,0xb4c8d8,.88);
const qArrows=qZones.map(([label,x,z,width],i)=>{
 let body=qBox(x,-2,z+90,width,6,120,0x4db8bd,.4);
 let fill=qBox(x,-2,z+15,width,6,30,0xf9c780,.56);
 let a=new T.ArrowHelper(new T.Vector3(0,0,-1),new T.Vector3(x,7,z+98),136,0x96ffee,18,15);
 qGroup.add(a);
 for(const m of [body,fill,a.cone]){m.userData.quay=i;targets.push(m)}
 pin('quay',label,x,5,z+67,'quay','terrain');let m=marks.at(-1);
 m.b.onclick=()=>{qActive=i;qUpdate()};qPins.push(m.b);
 return {a,body,fill}
});
pin('quay','新設ヤード',-222,3,-113,'quay','port');
pin('quay','物揚場前 海水',-370,0,-119,'quay','water');
pin('quay','海側遮水壁',24,5,-90,'quay','below');
pin('quay','観測井A',-250,6,-83,'quay','below');
pin('quay','観測井E',261,6,-3,'quay','below');
const qTips=['メガフロート着底後に背面を埋め立てた新設港湾ヤード。壁の前面を含むため独立した流出区間に加えません。','物揚場前は海水。降雨日別の比較は下の「物揚場排水路と海水の実測比較」から確認できます。','既設の1〜4号機前面。壁本体経由の流量は今回の3区間には含めません。',qZones[1][4],qZones[2][4]];
marks.slice(-5).forEach((m,i)=>m.b.onclick=()=>{if(i>=3)qActive=i-2;qUpdate();$('qDetail').textContent=qTips[i]});
function qMonths(){
 let sel=$('qMonth');sel.replaceChildren(new Option('期間全体','all'));
 for(let m in qInputs)if(yr(m)===+$('qYear').value)sel.add(new Option(m,m))
}
const qSum=a=>!a.length||a.some(x=>x==null)?null:a.reduce((s,x)=>s+x,0);
function qRun(opt,months){
 const lines=[];
 for(let m of months){
  let entry=qInputs[m],diff=opt.head==='fixed'?opt.dh:entry.level[opt.head],days=entry.days;
  let well=(k,j)=>avg((entry.well[k]||[]).map(r=>r[j]).filter(v=>v!=null).map(v=>String(v).startsWith('<')?+v.slice(1)*opt.nd:+v));
  let sd=avg(northData.samples.filter(a=>(opt.h==='annual'?yr(a[0])===yr(m):a[0].slice(0,7)===m)&&a[1].startsWith('SD')&&a[3]!=='').map(a=>a[3].startsWith('<')?+a[3].slice(1)*opt.nd:+a[3]));
  let source=[[opt.cs==='none'?null:opt.cs==='A'?well('A',0):14,opt.h==='none'?null:opt.h==='A'?well('A',1):sd],[well('A',0),well('A',1)],[well('E',0),well('E',1)]];
  let zones=qZones.map(([name,x,z,width],i)=>{
   let resistance=120/((i===2?1:30)*1e-6*opt.factor)+30/(opt.fill*1e-6)+({open:0,sheet:.8/1e-6,tight:.8/1e-8})[opt.barrier];
   let rate=[opt.pRate,opt.aRate,opt.sRate][i]/100;
   let q=diff==null?null:86400*width*opt.depth*diff/resistance;
   let port=rate===0?0:q==null?null:Math.max(q,0)*rate;
   let load=source[i].map(c=>port===0?0:port==null||c==null?null:c*port*days/1e5);
   return {name,q,port,load,c:source[i],rate}
  });
  lines.push({m,days,diff,zones,gross:qNames.map(n=>entry[n].gross[opt.area])})
 }
 let days=qSum(lines.map(r=>r.days)),mean=f=>{let t=qSum(lines.map(r=>f(r)==null?null:f(r)*r.days));return t==null?null:t/days};
 let gross=[0,1].map(j=>qSum(lines.map(l=>l.gross[j])));
 let zones=qZones.map((_,i)=>({q:mean(l=>l.zones[i].q),port:mean(l=>l.zones[i].port),load:[0,1].map(j=>qSum(lines.map(l=>l.zones[i].load[j])))}));
 let q=mean(l=>qSum(l.zones.map(r=>r.q==null?null:Math.max(0,r.q)))),port=qSum(zones.map(r=>r.port)),load=[0,1].map(j=>qSum(zones.map(r=>r.load[j])));
 return {lines,days,gross,zones,q,port,load,pct:load.map((v,j)=>v==null||!gross[j]?null:v*100/gross[j])}
}
function qFmt(v,n=3){return v==null?'—':v!==0&&Math.abs(v)<10**-n?v.toExponential(1):num(v,n)}
function qPercent(v){return v==null?'—':qFmt(v,4)+'%'}
function qUpdate(){
 const months=Object.keys(qInputs).filter(m=>yr(m)===+$('qYear').value&&($('qMonth').value==='all'||m===$('qMonth').value));
 const opt={head:$('qHead').value,nd:+$('qND').value,barrier:$('qBarrier').value,fill:+$('qFill').value,area:+$('qArea').value,cs:$('qCs').value,h:$('qH').value};
 for(let [k] of qSeries){opt[k]=+$('qq'+k).value;$('qv'+k).textContent=opt[k]}
 $('qqdh').disabled=opt.head!=='fixed';
 const a=qRun(opt,months),field=$('qField').selectedIndex,vals=a.zones.map(z=>field?z.load[field-1]:z.q);
 $('qResult').innerHTML='<small>3区間 → 港内　'+a.days+'日換算</small><br><strong>'+qFmt(a.port,2)+' m³/日</strong><br>海向き計 '+qFmt(a.q,2)+' m³/日（港外分含む）'+table(['億Bq','直接流入','総移出','寄与率'],qNames.map((n,j)=>[n,qFmt(a.load[j],4),qFmt(a.gross[j],2),qPercent(a.pct[j])]))+'<small>— は欠測または比較不能</small>';
 $('qRows').innerHTML=table(['区間','海向き¹','港内¹','Cs²','H-3²'],a.zones.map((z,i)=>['<button data-zone="'+i+'" class="'+(i===qActive?'selected':'')+'">'+qZones[i][0]+'</button>',qFmt(z.q,2),qFmt(z.port,2),...z.load.map(v=>qFmt(v,4))]))+'<small>¹ m³/日（負は陸向き） ² 億Bq</small>';
 for(let el of $('qRows').querySelectorAll('button'))el.onclick=()=>{qActive=+el.dataset.zone;qUpdate()};
 $('qDetail').textContent=qZones[qActive][4]+(qActive===0?' Csは'+$('qCs').selectedOptions[0].text+'、H-3は'+$('qH').selectedOptions[0].text+'。':'')+' 採用濃度の月平均（Bq/L） '+qNames.map((n,j)=>{let vs=a.lines.map(r=>r.zones[qActive].c[j]);return n+' '+(vs.includes(null)?'欠測あり':qFmt(avg(vs),2))}).join(' ／ ');
 let cases=[['現条件',{}],['海側SD水位',{head:'SD'}],['ドレン水位',{head:'GD'}],['既設矢板相当',{barrier:'sheet'}],['低透水壁相当',{barrier:'tight'}],['H-3にA水質',{h:'A'}],['物揚場にA水質',{cs:'A',h:'A'}],['NDを限界の10%',{nd:.1}],['NDを限界値',{nd:1}],['南も全量到達',{sRate:100}]];
 $('qCompare').innerHTML=table(['仮定','港内m³/日','Cs-137','H-3'],cases.map(([n,o])=>{let v=qRun({...opt,...o},months);return [n,qFmt(v.port,2),...v.pct.map(qPercent)]}));
 $('qThreshold').textContent='総移出の1%に必要な到達水の平均濃度（Bq/L） '+qNames.map((n,j)=>n+' '+(a.port>0&&a.gross[j]?num(a.gross[j]*1000/(a.days*a.port),1):'—')).join(' ／ ');
 $('qReference').textContent='水位の月代表値（図読・T.P. m） '+['SD','GD'].map(k=>{let vs=months.map(m=>qInputs[m].level[k]).filter(v=>v!=null);return (k==='SD'?'海側SD':'地下水ドレン')+' '+(vs.length?num(Math.min(...vs))+'〜'+num(Math.max(...vs)):'欠測')}).join(' ／ ')+'。壁内側の参考値で、壁外の実測ではありません。';
 let drainRows=qNames.map((nu,j)=>{let e=months.map(m=>qInputs[m][nu].drain);return [nu,qFmt(qSum(e.map(x=>x[0])),4),qSum(e.map(x=>x[1]))+'/'+a.days]});
 let results=[];
 for(let nu of qNames)for(let tag of ['無降雨','降雨あり','欠測']){
  let vs=months.flatMap(m=>qInputs[m][nu].paired.filter(x=>x[0]===tag).map(x=>x[1]));
  if(vs.length)results.push([nu+' '+tag,vs.length,...[1,-1,0].map(sign=>vs.filter(v=>v===sign).length)])
 }
 $('qSea').innerHTML=table(['排水路','億Bq・ND半値','流量記録日'],drainRows)+'<p>既存収支の排水路負荷。地下流出には加えません。</p>'+table(['物揚場前','日数','高','低','不明'],results);
 qCaption.innerHTML='<span style="color:#ffe498">■</span> 海側30 m　<span style="color:#8df6e3">■</span> 砂岩想定　｜　矢印は仮定<br>'+['海向き流量（m³/日）','Cs-137 港内負荷（億Bq）','H-3 港内負荷（億Bq）'][field]+' ・ 長さは相対値';
 let max=Math.max(1e-9,...vals.map(v=>Math.abs(v||0)));
 qArrows.forEach(({a:arrow,body,fill},i)=>{
  let val=vals[i],q=a.zones[i].q,sign=q<0?-1:1;
  let label=field?qFmt(val,4):qFmt(val,2);
  qPins[i].textContent=qZones[i][0]+'  '+label;
  qPins[i].setAttribute('aria-pressed',i===qActive);
  let len=val==null||val===0?0:28+Math.sqrt(Math.abs(val)/max)*120;
  arrow.visible=len>0;arrow.position.z=qZones[i][2]+32+sign*len/2;arrow.setDirection(new T.Vector3(0,0,-sign));if(len)arrow.setLength(len,15,10);
  arrow.setColor(sign<0?0xff9696:[0x73ffef,0xffc256,0xdfaeff][field]);
  for(let o of [body,fill]){o.scale.y=opt.depth;o.position.y=1-opt.depth/2;o.material.opacity=i===qActive?.86:.46}
 });
 qCSV=[['月','区間','水頭差m','海向きm3日','港内m3日','到達率','Cs_BqL','H3_BqL','Cs_億Bq','H3_億Bq','港内総移出Cs_億Bq','港内総移出H3_億Bq','幅m','条件JSON'],...a.lines.flatMap(r=>r.zones.map((z,i)=>[r.m,z.name,r.diff,z.q,z.port,z.rate,...z.c,...z.load,...r.gross,qZones[i][3],JSON.stringify(opt)]))];
 draw()
}
function qReset(){
 $('qYear').value=qYears.includes(2025)?2025:qYears[0];qMonths();
 for(let k of ['qHead','qField','qArea','qND','qFill','qCs','qH','qBarrier'])$(k).selectedIndex=0;
 for(let [k,,,,,v] of qSeries)$('qq'+k).value=v;
 qActive=0;qUpdate()
}
$('qDownload').onclick=()=>{
 const t=qCSV.map(r=>r.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n');
 const el=document.createElement('a');el.download='quay-'+$('qYear').value+'.csv';el.href=URL.createObjectURL(new Blob(['\ufeff'+t],{type:'text/csv'}));el.click();setTimeout(()=>URL.revokeObjectURL(el.href),5000)
};
$('qReset').onclick=qReset;
$('qPanel').oninput=e=>{if(e.target.id==='qYear')qMonths();qUpdate()};
qReset();
