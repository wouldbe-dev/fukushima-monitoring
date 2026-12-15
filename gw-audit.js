(()=>{
const data=/*GW_SERIES*/[],el=id=>document.getElementById('g'+id),val=id=>+el(id).value,ix=id=>el(id).selectedIndex;
const names=['K','A','BC','物揚場','D'],fmt=(x,n=2)=>x==null?'—':x.toLocaleString('ja-JP',{maximumFractionDigits:n,minimumFractionDigits:n}),sum=a=>!a.length||a.some(x=>x==null)?null:a.reduce((s,x)=>s+x,0),pct=(a,b)=>a==null||!(b>0)?'—':fmt(a*100/b,3)+'%';
const table=(head,rows)=>'<table><tr>'+head.map(h=>'<th>'+h+'</th>').join('')+'</tr>'+rows.map(row=>'<tr>'+row.map(t=>'<td>'+t+'</td>').join('')+'</tr>').join('')+'</table>';
const years=[...new Set(data.map(d=>d.y))].sort().reverse();
let selected='K',csv=[];
for(const y of years)el('Year').add(new Option(y+'年度',y));
function months(){
 el('Month').replaceChildren(new Option('年度計',''));
 for(let m of new Set(data.filter(d=>d.y===val('Year')).map(d=>d.m)))el('Month').add(new Option(+m.slice(5)+'月',m));
}
function need(d,mode){
 if(d.g==null)return null;
 const k=val('Rate'),gross=d.g*k/.44;
 if(!mode)return gross;
 if(d.chg==null)return null;
 if(mode<=2){
  const old=mode===1?d.t:d.p;
  return old==null?null:(old-d.chg)*k/.44+d.chg;
 }
 const bg=d.ext[mode-2];
 return bg==null?null:gross+d.chg-k*d.days*d.vol*bg;
}
function compare(part,nu,m,year){
 const opts=[1,3,4,5],labels=['旧混合','通常平均','3点中央値','港湾口'];
 const lines=opts.map((mode,j)=>{
  const a=part.filter(d=>d.ok&&d.known!=null&&need(d,mode)!=null);
  const gap=sum(a.map(d=>need(d,mode)-d.known)),bg=sum(a.map(d=>d.ext[mode===1?0:mode-2]*d.days));
  return ['<button data-mode="'+mode+'" aria-pressed="'+(ix('Mode')===mode)+'">'+labels[j]+'</button>',a.length,fmt(bg==null?null:bg/sum(a.map(d=>d.days)),3),fmt(gap,1)];
 });
 el('Summary').innerHTML='<b>戻り水の仮定を比較　'+val('Rate')+' / 日</b>'+table(['採用する値','月数','Bq/L','残差 億Bq'],lines)+'<small>月の日数で加重。直接流入を引く前の差です。ボタンで収支と3Dに反映します。負値は既知量が必要量を上回る条件です。</small>';
 el('Summary').querySelectorAll('button').forEach(b=>b.onclick=()=>{el('Mode').selectedIndex=+b.dataset.mode;render()});
 const fits=labels.slice(0,3).map((name,j)=>{
  const a=data[0].profile[val('Nd')+'|'+j];if(!a)return [name,'—','—','—'];
  const [best,fixed,lo,hi]=a;
  return [name,fmt(best[0])+(best[0]===2?'*':''),fmt(lo)+'–'+fmt(hi),fmt(fixed[3],3)+' → '+fmt(best[3],3)];
 });
 el('Fit').innerHTML=table(['H-3','学習最小','近い範囲','検証誤差'],fits)+'<small>2023/9〜25/3で定常追加量と交換率を同時推定。25/4〜26/10の共通月で検証。誤差は0.44/日 → 学習最小のRMSE（Bq/L）。近い範囲は学習誤差差0.05以内、*は探索上限。実績値は未確定です。護岸の別案は学習に含めません。</small>';
 const datesH=new Set(part.map(d=>d.m)),samples=data.filter(d=>d.n==='H-3'&&datesH.has(d.m)&&d.f===val('Nd')).flatMap(d=>d.observedH);
 const periods=[1,0].map(flag=>{
   const obs=samples.filter(r=>r[7]===flag),paired=obs.filter(r=>r[6]!=null);
   const avg=j=>paired.length?fmt(sum(paired.map(r=>r[j]))/paired.length,3):'—';
   return [flag?'期間内':'期間外',obs.filter(r=>r[4]>1).length+' / '+obs.length,paired.length,avg(4),avg(6)];
 });
 el('Observed').innerHTML=!samples.length?'この期間は港外の通常分析データがありません。':'<small>港外平均が1 Bq/Lを超えた日数と、港湾口と同じ日に採った試料の平均（Bq/L）。1は比較用の目安です。</small>'+table(['放出','超過 / 日','同日','港外','港口'],periods)+'<small>放出開始日・終了日を含みます。放出日程との重なりだけでは港内へ戻る量は決まりません。以下は港外平均の高い順に最大5日。●は期間内。</small>'+table(['日','北東','東','南東','港口'],samples.sort((a,b)=>b[4]-a[4]).slice(0,5).map(r=>[(r[7]?'●':'')+r[0].slice(2),...[1,2,3,6].map(j=>fmt(r[j]))]));
 const stats=(m?part[0]?.stats:year.find(d=>d.annualK)?.annualK)||[];
 el('Kstats').innerHTML='<small>出口の実測日だけを集計。単位は Bq/L。無雨は当日を含む東電日雨量の合計が0 mm。夏は6〜9月の3日無雨日です。</small>'+table(['日雨量','日数','ND日','中央値'],stats.filter(x=>x[0]===3||x[1]==='無雨').map(([days,l,n,nd,c])=>[days+'日 '+l,n,nd,fmt(c)]));
 const dates=el('Dates'),prev=dates.value,aa=data.filter(d=>d.branches&&d.y===part[0]?.y&&(!m||d.m===m)).flatMap(d=>d.branches);
 dates.replaceChildren(...[...new Set(aa.map(x=>x[0]))].sort().reverse().map(d=>new Option(d,d)));
 if(aa.some(x=>x[0]===prev))dates.value=prev;
 const v=x=>!x?'—':(x.startsWith('<')?'&lt;':'')+fmt(+x.replace('<',''),3);
 const bb=aa.filter(x=>x[0]===dates.value),r=bb[0];
 el('Local').innerHTML=!r?'この期間の調査試料なし。':table(['時刻','地点','Cs-137','H-3'],bb.map(x=>[x[1],x[2],v(x[3]),v(x[4])]).concat([[r[7],'出口',r[8].split('/').map(v).join('/'),r[9].split('/').map(v).join('/')]]))+'<small>3日雨量 '+fmt(r[6],1)+' mm。時刻・依頼の異なる試料を分けました。未測定は —。枝の位置・流量は確定していません。</small>'+bb.filter(x=>x[11]!=null).map(x=>'<small>34(6)の水だけで出口のCs-137全量を賄うなら '+fmt(x[11])+' m³/日が必要。濃度一定・損失なしを仮定した参考値です。</small>').join('');
}
function row(d){
 const a=d.r[ix('Weather')],c={},target=need(d,ix('Mode'));
 for(const k of names){
  const s=a[k];if(!s)continue;
  const base=s[1+ix('Dry')];c[k]={L:s[0],v:base==null?null:base*val('Share')/100,Q:s[3],n:s[4],t:s[5],dry:s[6],nd:s[7]};
 }
 let known=d.ok?sum([d.a,d.s]):null,base=d.ok?sum(Object.values(c).map(x=>x.v)):null;
 let gap=known!=null&&target!=null?target-known:null;
 let side=ix('Head')===3?0:d.q[ix('Head')],wall=val('Wall')===0?0:d.w==null?null:d.w*val('Wall'),north=d.b*val('North')/100,direct=sum([side,wall,north]);
 let rest=gap!=null&&direct!=null?gap-direct:null;
 return {...d,c,target,known,base,gap,side,wall,north,direct,rest}
}
function render(){
 const y=val('Year'),nu=el('Nu').value,m=el('Month').value,all=data.filter(d=>d.n===nu&&d.f===val('Nd')).map(row),year=all.filter(d=>d.y===y),part=year.filter(d=>!m||d.m===m);
 let usable=d=>d.rest!=null&&d.base!=null,good=part.filter(usable),items=good.length?good:part;
 const total=(key,ar=items)=>sum(ar.map(x=>x[key])),btn=k=>'<button data-k="'+k+'" aria-pressed="'+(selected===k)+'">'+k+'</button>';
 const direct=total('direct'),gap=total('gap'),base=total('base'),rest=total('rest');
 compare(part,nu,m,year);
 el('Pct').textContent=val('Share')+'%';
 el('Call').innerHTML=(m||y+'年度')+'　'+nu+'　比較 '+good.length+' / '+part.length+'か月<strong>'+pct(direct,gap)+'　直接流入の説明率</strong>残差 '+fmt(gap)+' → '+fmt(rest)+' 億Bq<br>地下水の仮定分計 '+fmt(sum([direct,base]))+' 億Bq';
 el('Warn').textContent=(good.length!==part.length?'欠測 '+part.filter(x=>!usable(x)).map(d=>d.m).join('・')+'。'+(good.length?'以下は比較月の合計。':'以下は計算可能な項目のみ。'):'')+(gap!=null&&gap<=0?' 既知流入が必要量以上です。港外濃度や交換率の仮定を要検討。':'')+(part.some(d=>d.m==='2026-11')?' 2026年11月は26日までの流量を月換算。':'');
 el('Break').innerHTML=table(['収支の項目','億Bq'],[
 [ix('Mode')?'補正後の必要量':'総移出（基準）',fmt(total('target'))],['排水路計 ＋ 浄化水',fmt(total('a'))+' ＋ '+fmt(total('s'))],
 ['排水路のうち地下水',fmt(base)],['護岸から直接',fmt(direct,3)],...(val('Wall')||val('North')?[[ '壁外 ／ 壁 ／ 北側', [total('side'),total('wall'),total('north')].map(v=>fmt(v)).join(' ／ ')]]:[])])+'<small>排水路の地下水分は計上済み。旧排水路計 '+fmt(total('old'))+' に週報補完差 '+fmt(total('fix'))+' とD全量 '+fmt(total('d'))+' を反映。</small>';
 el('MonthBars').replaceChildren();let max=Math.max(.001,...year.map(d=>Math.abs(d.rest||0)));
 for(const d of year){
  const b=document.createElement('button'),h=27*Math.abs(d.rest||0)/max;b.title=d.m+'　'+fmt(d.rest)+' 億Bq';
  b.setAttribute('aria-pressed',m===d.m);b.innerHTML=(d.rest==null?'×':'<i class="'+(d.rest<0?'neg':'')+'" style="height:'+h+'px;bottom:'+(d.rest<0?45-h:45)+'px"></i>')+(+d.m.slice(5));
  b.onclick=()=>{el('Month').value=m===d.m?'':d.m;render()};el('MonthBars').append(b)
 }
 const values={},rows=[];
 for(let k of names){
  let a=items.filter(d=>k!=='D'||d.m>='2022-08').map(r=>r.c[k]),get=j=>sum(a.map(v=>v?.[j]));
  values[k]=get('v');rows.push([btn(k),fmt(get('L')),fmt(get('v')),fmt(get('t'),0)]);
  if(selected===k){
   let r=a.find(Boolean),vol=get('Q'),q=vol==null?null:vol/sum(items.filter(d=>k!=='D'||d.m>='2022-08').map(d=>k==='D'&&d.m==='2022-08'?2:d.days));
   el('Tip').textContent=r?k+'排水路　基底水量の仮定 '+fmt(q,0)+' m³/日（雨天持続時）。年度の無雨時 '+r.dry+'件中 ND '+r.nd+'件。濃度と流量は出口での観測。':'供用前または測定不足。'
  }
 }
 el('Route').innerHTML=table(['系統','全量','仮定分','同日採水'],rows)+'<small>採水は流量と揃う日数。H-3は同月の最近接値で補間。</small>';
 el('Route').querySelectorAll('button').forEach(b=>b.onclick=()=>{selected=b.dataset.k;if(selected==='K')el('Trace').open=true;render()});
 el('Years').innerHTML=table(['年度','月数','基底分','残差','説明率'],years.map(t=>{
  let ar=all.filter(d=>d.y===t&&usable(d));
  return ['<button data-y="'+t+'">'+t+'</button>',ar.length,fmt(total('base',ar)),fmt(total('gap',ar)),pct(total('direct',ar),total('gap',ar))]
 }));
 el('Years').querySelectorAll('button').forEach(b=>b.onclick=()=>{el('Year').value=b.dataset.y;months();render()});
 if(window.paintGW)window.paintGW(values,selected,total('side'),total('wall'),total('north'),nu,(m||y+'年度'),pct(direct,gap),good.length);
 explore(y,m);
 csv=[['月','核種','ND倍率','無雨','持続','地下水率pct','水頭','壁Q','北側pct','必要量方式','交換率毎日','必要量','排水路計','浄化水',...names.map(k=>k+'基底割当'),'排水路内数','壁外','壁','北側','直接合計','残差','直接差引後','説明率pct'],...all.map(d=>[d.m,nu,d.f,...['Weather','Dry'].map(k=>el(k).selectedOptions[0].text),val('Share'),el('Head').selectedOptions[0].text,val('Wall'),val('North'),el('Mode').selectedOptions[0].text,val('Rate'),d.target,d.a,d.s,...names.map(k=>d.c[k]?.v),d.base,d.side,d.wall,d.north,d.direct,d.gap,d.rest,d.gap>0&&d.direct!=null?100*d.direct/d.gap:null])];
}
const research=data[0].coast;
let view='routes';
for(const [id,copy] of [['Rate','SeaRate'],['Nd','SeaNd']]){
 for(const op of el(id).options)el(copy).add(new Option(op.text,op.value));
 el(copy).oninput=()=>{el(id).value=el(copy).value};
}
function setView(v){
 view=v;
 if(v==='sea')el('Nu').value='H-3';
 if(v==='branch'){selected='K';el('Nu').value='Cs-137'}
 render();
}
el('Switch').querySelectorAll('button').forEach(b=>b.onclick=()=>setView(b.dataset.v));
function fill(id,options){
 const e=el(id),previous=e.value;
 e.replaceChildren(...options.map(([title,v])=>new Option(title,v)));
 if(options.some(x=>String(x[1])===previous))e.value=previous;
 e.disabled=!options.length;
}
function explore(y,m){
 const sea=view==='sea',branch=view==='branch';
 for(const b of el('Switch').children)b.setAttribute('aria-pressed',view===b.dataset.v);
 el('Invest').hidden=view==='routes';el('Sea').hidden=!sea;el('Branch').hidden=!branch;
 el('SeaRate').value=el('Rate').value;el('SeaNd').value=el('Nd').value;
 let delta={},tag='';
 if(branch){
   const list=data.filter(d=>d.y===y&&d.branches&&(!m||d.m===m)).flatMap(d=>d.branches).filter(r=>r[2]==='34(6)');
   fill('BranchDate',[...new Set(list.map(r=>r[0]))].sort().reverse().map(d=>[d,d]));
   const date=el('BranchDate').value,rows=list.filter(r=>r[0]===date),rain=research.rain[date],r=rows[0];
   const c=x=>!x?'—':(x.startsWith('<')?'&lt;':'')+fmt(+x.replace('<',''),2);
   tag=date||'測定なし';
   el('Runoff').innerHTML=!r?'選択期間に調査なし。年度計または別の年度を選んでください。':
   '<small>依頼番号の末尾と採水時刻別　Bq/L</small>'+table(['時刻','依頼','Cs-137','H-3'],rows.map(x=>[x[1],x[10].slice(-7),c(x[3]),c(x[4])]).concat([[r[7],'出口',c(r[8]),c(r[9])]]))+
   '<b>構内で連続 '+fmt(rain[0],0)+' 日、日雨量0 mm</b><br>7日計 '+fmt(rain[1],1)+' ／ 30日計 '+fmt(rain[3],1)+' mm'+
   '<small>当日を含む。浪江の3日計 '+fmt(rain[4],1)+' mm。</small>'+
   (rows.filter(x=>x[11]!=null).length===1?'<p>出口の全Cs-137を賄う仮定で必要な枝流量<br><span class="big">'+fmt(rows.find(x=>x[11]!=null)[11])+' m³/日</span></p><small>濃度一定・損失なしの試算。枝の実流量は不明。</small>':'');
 }
 if(sea){
   const releases=research.events.filter(r=>r.y===y);
   fill('Event',[['年度内の比較可能分',''],...releases.map(r=>['第'+r.i+'回　'+r.s,r.i])]);
   const id=val('Event'),req=releases.filter(r=>!id||r.i===id),rs=req.filter(r=>r.delta);
   const days=sum(rs.map(r=>r.days)),tbq=sum(rs.map(r=>r.t));
   tag=id?'第'+id+'回':y+'年度';
   let html='<b>'+tag+'　比較 '+rs.length+' / '+req.length+'回</b>';
   if(rs.length){
    const f=val('Nd'),k=val('Rate');
    const weighted=(key,ix)=>sum(rs.map(r=>{const a=r.delta[key];return r.days*(ix==null?a[0]*(1-f)+a[1]*f:a[ix])}))/days;
    for(let key of Object.keys(rs[0].delta))delta[key]=weighted(key);
    const q=days*rs[0].v*k/1e5;
    html+='<small>計 '+days+'日 ／ 放出約 '+fmt(tbq,1)+' 兆Bq　ND '+fmt(f*100,0)+'%</small>'+
      table(['同日比較','上昇分 Bq/L'],[['港外3点',fmt(delta.outside,3)],['港湾口',fmt(delta.port_mouth,3)],['港内6区画',fmt(delta.inner,3)],['港口を含む7区画',fmt(delta.basin,3)]])+
      table(['換算方法','億Bq','対放出量'],[['港口案',fmt(delta.port_mouth*q,1),pct(delta.port_mouth*q,tbq*10000)],['港内案',fmt(delta.basin*q,1),pct(delta.basin*q,tbq*10000)]])+
      '<small>NDを期間内と前後で逆の端に置いた場合（億Bq）<br>'+['port_mouth','basin'].map((key,i)=>(i?'港内 ':'港口 ')+fmt(q*weighted(key,2),1)+' 〜 '+fmt(q*weighted(key,3),1)).join('<br>')+'</small>'+
      (id?'<p>'+rs[0].s+' 〜 '+rs[0].e+'<br>前・期間内・後の採水日数　'+['pre','on','post'].map(x=>rs[0][x].length).join(' / ')+'</p>':'');
   }else html+='<p>前・期間内・後の同日試料が揃いません。</p>';
   el('Returned').innerHTML=html;
 }
 if(window.paintStudy)window.paintStudy(view,delta,tag);
}
window.gwStudy=setView;

function reset(){view='routes';for(const x of ['Nu','Weather','Dry','Nd','Head','Wall','North','Mode','Rate'])el(x).selectedIndex=0;el('Year').value=years.includes(2025)?2025:years[0];el('Share').value=100;months();selected='K';el('Trace').open=false;render()}
el('Reset').onclick=reset;
el('Csv').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+csv.map(r=>r.join(',')).join('\r\n')],{type:'text/csv'}));a.download='groundwater-'+el('Nu').value+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};
document.getElementById('gwAudit').oninput=e=>{if(e.target===el('Year'))months();render()};
window.gwPick=k=>{selected=k;if(k==='K')el('Trace').open=true;render()};window.gwRefresh=render;reset()
})();
