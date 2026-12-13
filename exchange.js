const drawExchange=(()=>{
 const {rows,labels}=input.ex,months=Object.keys(rows),can=$('xmap'),ctx=can.getContext('2d'),ts=$('xseries'),c=ts.getContext('2d');
 const pts=[[690,238,'南'],[548,235,'東'],[302,375,'北'],[373,300,'西'],[498,139,'港湾口'],[484,301,'中央'],[405,392,'物揚場'],[142,401,'6号前'],[226,401,'5号前'],[517,491,'開渠北'],[790,491,'開渠南'],[189,60,'北東'],[540,52,'東沖'],[838,73,'南東'],[130,252,'北堤外'],[864,269,'南堤外'],[302,449,'仕切堤南']];
 labels.forEach((v,i)=>$('xsite').add(new Option(v,i)));$('xsite').value=5;
 let m,ang=0,tilt=.77,hit=[],table=[],drag;
 const fix=(x,n=3)=>x==null?'—':Number(x.toFixed(n)).toLocaleString('ja-JP',{maximumFractionDigits:n}),get=k=>$(k).value,v=(x,f=+get('nd'))=>x?x[0]+f*(x[1]-x[0]):null,avg=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null;
 const metric=()=>$('xn').selectedIndex;
 const ev=input.ex.events||[];
 $('xeTitle').textContent='港湾口 H-3　｜　比較できた '+ev.length+' 回のうち、放出期間の平均が高い '+ev.filter(x=>x[8]>0).length+' 回・低い '+ev.filter(x=>x[9]<0).length+' 回・残りは判別困難';
 $('xeBody').innerHTML=ev.map(([a,b,n,l,h,N,L,H,p,q])=>'<tr style="cursor:pointer" onclick="goMonth(this.innerText.slice(0,7))"><td>'+a+' 〜 '+b+'</td><td>'+n+'</td><td>'+fix(l)+' 〜 '+fix(h)+'</td><td>'+N+'</td><td>'+fix(L)+' 〜 '+fix(H)+'</td><td style="color:'+(p>0?'#ffbf66':q<0?'#67e3cb':'#abc')+'">'+fix(p)+' 〜 '+fix(q)+'</td></tr>').join('');
 function map(){
  const j=metric(),r=rows[m],scale=x=>Math.min(1,Math.max(0,(Math.log10(Math.max(x,1e-8))+(j?3:1))/3)),proj=([x,y,z=0])=>[484+.83*((x-480)*Math.cos(ang)-(y-300)*Math.sin(ang)),292+.83*tilt*((x-480)*Math.sin(ang)+(y-300)*Math.cos(ang))-.83*z*Math.sqrt(1-tilt**2)];
  ctx.setTransform(1.5,0,0,1.5,0,0);ctx.fillStyle='#0c3449';ctx.fillRect(0,0,960,550);
  function poly(a,color,stroke=0){ctx.beginPath();for(const b of a)ctx.lineTo(...proj(b));ctx.strokeStyle=ctx.fillStyle=color;if(stroke){ctx.lineWidth=stroke;ctx.stroke()}else ctx.fill()}
  function label(b,x,color='#e7f6ff',sz=14){ctx.font='600 '+sz+'px system-ui';ctx.textAlign='center';ctx.fillStyle=color;ctx.fillText(x,...b)}
  function box(x,y,w,d,h,color){poly([[x,y,h],[x+w,y,h],[x+w,y+d,h],[x,y+d,h]],color);poly([[x,y+d,0],[x+w,y+d,0],[x+w,y+d,h],[x,y+d,h]],'#354e5c');poly([[x+w,y,0],[x+w,y+d,0],[x+w,y+d,h],[x+w,y,h]],'#547484')}
  for(let i=0;i<1000;i+=50){poly([[i,0],[i,650]],'#143e53',1);poly([[0,i],[950,i]],'#143e53',1)}
  poly([[85,475],[274,475],[274,340],[366,331],[473,141],[570,141],[784,325],[840,517],[85,517]],'#11566b');
  poly([[0,450],[305,450],[305,437],[420,437],[420,522],[1000,522],[1000,760],[0,760]],'#365462');
  poly([[90,449],[90,341],[305,341],[382,313],[470,166]],'#8da9af',6);poly([[521,117],[562,143],[788,333],[824,520]],'#8da9af',7);
  poly([[282,342],[282,450]],m>='2023-08'?'#ffbc6d':'#6c96a2',5);
  poly([[420,443],[795,443]],'#769aa7',7);
  for(const [u,x,y] of [[6,126,469],[5,204,469],[1,449,545],[2,542,545],[3,635,545],[4,728,545]]){
   box(x,y,67,54,27,'#92aeba');label(proj([x+33,y+34,28]),u+'号','#072433',15)
  }
  hit=[];const a=r.sites[j];
  pts.map((p,i)=>[p,i]).sort(([p],[q])=>proj(p.slice(0,2))[1]-proj(q.slice(0,2))[1]).forEach(([[x,y,n],i])=>{
   const d=a[i],q=v(d),t=scale(q||0),b=proj([x,y]),e=proj([x,y,d?14+t*90:0]),color=['#4b91de','#50ddd2','#ffc256','#ff7878'][Math.min(3,Math.floor(t*4))];
   if(d){ctx.lineWidth=13;ctx.strokeStyle=color;ctx.beginPath();ctx.moveTo(...b);ctx.lineTo(...e);ctx.stroke()}
   ctx.fillStyle=d?color:'#79919a';ctx.beginPath();ctx.ellipse(...e,d?7:4,d?5:3,0,0,Math.PI*2);ctx.fill();
   if(i===+$('xsite').value||d&&!d[3]){ctx.strokeStyle=i===+$('xsite').value?'#ffda77':'white';ctx.lineWidth=2;ctx.stroke()}
   label([e[0],e[1]-12],n,d?'#fff':'#99adb8',14);hit.push([i,b,e])
  });
  label([109,28],m+'    '+get('xn')+'   Bq/L','#c0f6ef',16);label(proj([38,426]),'北','#b7ced9',16);
  $('xlegend').innerHTML=(j?['≤0.001','0.01','0.1','≥1 Bq/L']:['≤0.1','1','10','≥100 Bq/L']).map(z=>'<small>'+z+'</small>').join('');
 }
 function series(){
  const i=+get('xsite'),j=metric(),a=months.map(z=>rows[z].sites[j][i]),d=a[months.indexOf(m)],max=Math.max(.0001,...a.filter(Boolean).map(x=>x[1])),X=k=>14+570*k/(a.length-1),Y=x=>203-175*Math.log1p(99*x/max)/Math.log(100);
  $('xsiteinfo').innerHTML='<h3>'+m+'　'+(d?fix(v(d),5)+' Bq/L':'欠測')+'</h3>'+(d?'検出 '+d[3]+' / '+d[2]+' 件　範囲 '+fix(d[0],5)+'〜'+fix(d[1],5):'この月の分析値なし');
  c.clearRect(0,0,600,245);c.fillStyle='#9abccd';c.font='20px system-ui';c.fillText('最大 '+fix(max,4)+'   log',13,21);
  c.beginPath();let prev=false;
  a.forEach((x,k)=>{if(!x){prev=false;return}c.fillStyle='#246977';c.fillRect(X(k)-1.9,Y(x[1]),3.8,Y(x[0])-Y(x[1]));c[prev?'lineTo':'moveTo'](X(k),Y(v(x)));prev=true});c.strokeStyle='#72e0cd';c.lineWidth=3;c.stroke();c.fillStyle='#fac575';c.fillRect(X(months.indexOf(m)),25,3,181);
  months.forEach((z,k)=>{if(z.endsWith('-01')&&+z.slice(0,4)%3===1)c.fillText(z.slice(0,4),X(k)-10,237)})
 }
 window.massTable=(nd=+get('nd'),bound=false)=>{
  const src=input.ex, fraction=bound?1-nd:nd;
  const zone=$('xzone').selectedIndex,mode=get('xrate'),f=get('xbg');
  const vol0=src.volume,rate=src.rate,stock=+get('stock'),trap=+get('particles')*+get('retain');
  function cell(z,j,weight){
   const r=rows[z], b=r[j],vol=zone?vol0:r.V;
   const B=zone?(b.old?v(b.old,weight)/rate/r.days:null):(b.inside?v(b.inside,weight)*vol/1e5:null);
   return {B,vol}
  }
  return [0,1].flatMap(j=>months.map((z,i)=>{
   const r=rows[z],n=r.days,b=r[j],t=r.t,{B,vol}=cell(z,j,nd);
   const inside=B==null?null:B*1e5/vol;
   const out=f==='zero'?0:f==='low'?[.2,.005][j]:f==='high'?[.5,.01][j]:v(b[f],fraction);
   const pumps=r.daily.map(d=>d[2]).filter(x=>x!=null),pump=pumps.reduce((s,x)=>s+x,0);
   let k=isFinite(+mode)?+mode:t==null?null:avg(r.tides.map((x,i)=>(x??t)*+get('xeff')*(mode==='w'?Math.max(.5,1+.1*((r.daily[i][4]??2)-2)):1)));
   if(k!=null&&+get('xpump'))k=pumps.length?k+pump/n/vol*+get('xpump'):null;
   const old=v(b.old,nd),gross=B==null||k==null?null:zone&&k===rate?old:B*n*k;
   const net=gross!=null&&out!=null?gross-k*n*out*vol/1e5:null;
   const known=b.allDrain&&(j||r.sub!=null)?v(b.allDrain,fraction)*(j?1-trap:1)+(j?0:r.sub):null;
   const p=i?cell(months[i-1],j,fraction):null;
   const change=!stock?0:p&&p.vol===vol&&B!=null&&p.B!=null&&Date.parse(z+'-01')-Date.parse(months[i-1]+'-01')<=32*864e5?B-p.B:null;
   const need=change!=null&&net!=null?net+change:null;
   return {z,nu:j?'Cs-137':'H-3',vol,t,k,inside,out,pump:pumps.length?pump:null,pumpDays:pumps.length,B,gross,net,known,old,change,need,gap:need!=null&&known!=null?need-known:null}
  }))
 };
 function run(){
  table=shared;
  const r=rows[m],o=table.find(x=>x.z===m&&x.nu===get('xn')),fy=z=>+z.slice(0,4)-(z.slice(5)<'04'),y=fy(m);
  const meanWind=avg(r.daily.map(x=>x[4]).filter(x=>x!=null));
  $('xweather').innerHTML='小名浜の下げ幅換算　'+fix(o.t)+' /日<br>浪江の平均風速　'+fix(meanWind,2)+' m/s<br>取水観測　'+o.pumpDays+' / '+r.days+' 日<br>観測分の積算　'+(o.pump==null?'—':fix(o.pump/10000,1))+' 万m³<br><small>欠測と停止を区別。仕切堤外からの取水を港内交換に直接加えません。</small>';
  $('xpanel').innerHTML=[['交換率仮定 /日',o.k],['港内 Bq/L',o.inside],['流入側 Bq/L',o.out],['水中在庫 億Bq',o.B],['従来の8区画流出 億Bq',o.old]].map(([s,x])=>'<div>'+s+'<b>'+fix(x,4)+'</b></div>').join('');
  $('xnote').textContent=(o.net<0?'外側の設定濃度が高く、正味は流入側。外側の全試料が港に入る水を代表するとは限りません。':'')+(+get('xpump')?' 取水寄与は記録日のみ。欠測日を含む月は部分集計。':'')+(o.gap==null?' 比較に必要な月データが不足、または境界変更月。':'');
  $('xrows').innerHTML=[...['H-3','Cs-137'].flatMap(nu=>{
   const ar=table.filter(x=>x.nu===nu&&fy(x.z)===y&&x.gap!=null);
   return [[m+' '+nu,table.filter(x=>x.z===m&&x.nu===nu)],[y+'年度 '+nu,ar]]
  })].map(([name,a])=>'<tr><td>'+name+'</td><td>'+a.length+'</td>'+['gross','net','change','need','known','gap'].map(k=>'<td>'+fix(a.length&&a.every(o=>o[k]!=null)?a.reduce((s,x)=>s+x[k],0):null,2)+'</td>').join('')+'</tr>').join('');
  const f=input.ex.fits[[0,4,1,2,3][$('xbg').selectedIndex]][+get('xfit')];
  $('xfitmsg').textContent=f?'学習 '+f[0][4]+' か月 ／ 検証 '+f[0][5]+' か月　　上限に達した候補は確定不可':'観測不足';
  $('xfitrows').innerHTML=(f||[]).map((x,i)=>'<tr><td>'+['一定','潮位連動','潮位＋風速','固定比較'][i]+'</td><td>'+fix(x[0])+(x[0]===.8?' ⚠ 上限':'')+'</td><td>'+(i===3?'固定':fix(x[6])+'〜'+fix(x[7]))+'</td><td>'+fix(x[1])+'</td><td>'+fix(x[2])+'</td><td>'+fix(x[3])+'</td></tr>').join('');
 }
 function draw(z){m=z;$('xmonth').textContent=m;map();series();run()}
 window.openWide=flag=>{$('wide').open=flag;if(flag)$('wide').scrollIntoView();else scrollTo(0,0)};
 $('xprev').onclick=()=>goMonth(months[Math.max(0,months.indexOf(m)-1)]);$('xnext').onclick=()=>goMonth(months[Math.min(months.length-1,months.indexOf(m)+1)]);
 $('xreset').onclick=()=>{ang=0;tilt=.77;map()};
 can.onpointerdown=e=>{can.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,ang,tilt]};
 can.onpointermove=e=>{if(!drag)return;ang=drag[2]+(e.clientX-drag[0])*.006;tilt=Math.min(.94,Math.max(.3,drag[3]+(e.clientY-drag[1])*.003));map()};
 can.onpointercancel=()=>drag=null;
 can.onpointerup=e=>{
  if(drag&&Math.hypot(e.clientX-drag[0],e.clientY-drag[1])<5){
   let near=36;for(const [i,[x,y],[,z]] of hit){let d=Math.hypot(x-e.offsetX*960/can.clientWidth,Math.max(0,z-24-e.offsetY*546.67/can.clientHeight,e.offsetY*546.67/can.clientHeight-y));if(d<near){near=d;$('xsite').value=i}}series();map()
  }drag=null
 };
 ts.onclick=e=>goMonth(months[Math.max(0,Math.min(months.length-1,Math.round((e.offsetX/ts.clientWidth*600-14)/570*(months.length-1))))]);
 document.querySelectorAll('#wide select').forEach(el=>el.onchange=()=>{if(el.id==='xbg')$('bg').value=el.value==='zero'?'0':'1';refresh()});
 window.exchangeCSV=()=>[Object.keys(table[0]),...table.map(x=>Object.values(x))].map(x=>x.join(',')).join('\r\n');
 $('xcsv').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+exchangeCSV()]));a.download='exchange-monthly.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};
 return draw
})();
