const routes=['K','A','BC','物揚場','D','C'], labels=['屋根排水','地表流','排水路内の基底流','未分離排水','浄化水','壁体・壁下比較','範囲外地下水','底土再放出'], colorsM=['#59c8ed','#ebaf5b','#6ed1ae','#a7abb8','#b1a2fa','#f38384','#ea91d1','#c89266'];
$('roofControls').innerHTML=routes.map(n=>'<label>'+n+' 屋根<select id="roof'+n+'">'+[0,25,50,75,100].map(x=>'<option value="'+x+'" '+(x===50?'selected':'')+'>'+x+'%</option>').join('')+'</select></label>').join('');
const param=id=>$(id).value!==''&&$(id).checkValidity()?val(id):null;
const percent=(x,d)=>ok(x,d)&&d>0?fmt(x/d*100)+'%':'—';
let results;
function calculateSources(){
 let storeCs=0;
 results=A.map((a,i)=>{
  const info=R[i].split,month={m:a.m};
  for(const tag of ['Cs','H']){
   const cs=tag==='Cs',gross=cs?a.portCs:a.portH,inflow=cs?a.dep:a.drainH,rem=cs?a.C:a.H;
   const net=cs?1-a.trap:1,sub=cs?null:a.sub,con=cs?a.c:a.h;
   const chs=routes.map(n=>{
    const rec=info[tag+n],L=rec?.load,load=L?L[0]+a.nd*(L[1]-L[0]):null;
    const frac=rec?.[$('lowFlow').value]?.[Math.round(a.nd*4)],roofPct=val('roof'+n)/100;
    const base=ok(frac,load)?load*frac:null,wet=base==null?null:load-base;
    return {n,load,roof:wet==null?null:wet*roofPct,surface:wet==null?null:wet*(1-roofPct),base,unknown:base==null?load:0,days:rec?.n??null,tests:rec?.tests??null,roofPct}
   });
   const recorded=chs.filter(c=>ok(c.load)),total=sum(recorded,'load');
   const channelsNet=['roof','surface','base','unknown'].map(k=>!ok(inflow)?null:total>0?inflow*net*sum(recorded,k)/total:k==='unknown'?inflow*net:0);
   const wall=ok(a.ref,con)?a.ref*con*a.days/1e5:null;
   const oc=param('o'+tag),oq=param('oFlow'),out=ok(oc,oq)?oc*oq*a.days/1e5:null;
   const release=cs&&a.m>='2015-05'?storeCs*val('remob'):null;
   if(cs)storeCs=a.m==='2024-06'?0:(storeCs-(release??0))*Math.pow(.5,a.days/10976)+(a.settled??0);
   const values=[...channelsNet,sub,wall,out,release];
   const counted=ok(inflow,gross,rem)?values.reduce((s,v)=>s+(v??0),0):null;
   const target=ok(rem,inflow)?rem+inflow*net+(sub??0):null;
   month[tag]={chs,values,gross,target,counted,delta:counted==null?null:target-counted,stock:cs?storeCs:null};
  }
  return month
 })
}
const trM=c=>'<tr>'+c.map(v=>'<td>'+v+'</td>').join('')+'</tr>';
function drawSources(r,fy){
 const i=+$('date').value,tag=$('which').selectedIndex?'H':'Cs',z=results[i][tag],series=results.map(v=>v[tag]);
 const yr=annual[fy].map(v=>series[A.indexOf(v)]).filter(o=>ok(o.counted));
 $('fyName').textContent=fy+'年度 '+yr.length+'か月';
 $('channelRows').innerHTML=z.chs.filter(c=>c.n!=='C'||ok(c.load)).map(c=>trM([c.n,fmt(c.days)+' / '+fmt(c.tests),...['load','roof','surface','base','unknown'].map(k=>fmt(c[k]))])).join('');
 const names=[...labels,'供給計','港湾総流出','補正後の差額'];
 const vec=o=>[...o.values,o.counted,o.gross,o.delta],tot=yr.length?sum(yr,'gross'):null;
 $('componentRows').innerHTML=names.map((name,j)=>{
  const v=vec(z)[j],a=yr.map(o=>vec(o)[j]),y=a.length&&a.every(Number.isFinite)?a.reduce((s,u)=>s+u,0):null;
  return trM([j<8?'<span class="key" style="border-color:'+colorsM[j]+'">'+name+'</span>':name,fmt(v),percent(v,z.gross),fmt(y),percent(y,tot)])
 }).join('');
 $('coverage').textContent=r.m+'　'+$('which').value+'　計上分 '+percent(z.counted,z.gross)+'　差額 '+fmt(z.delta)+' 億Bq　｜　'+(z.values[6]==null?'範囲外は未設定。':'範囲外は仮定。')+(z.values[5]==null?'壁比較は未算入。':'壁比較を算入。')+' — は未算入・欠測。';
 const indices=annual[fy].map(o=>A.indexOf(o));
 $('sensitivity').innerHTML=routes.map((n,j)=>{
  const data=indices.filter(u=>ok(series[u].chs[j].load)&&['10','25','40'].every(b=>R[u].split[tag+n]?.[b]));
  if(!data.length&&n==='C')return '';
  const subset=data.map(u=>series[u].chs[j]),tot=sum(subset,'load'),ratios=['10','25','40'].map(b=>data.reduce((v,u)=>v+series[u].chs[j].load*R[u].split[tag+n][b][A[u].nd*4],0));
  return trM([n,data.length,...['roof','surface','base'].map(k=>data.length?fmt(sum(subset,k)):'—'),percent(sum(subset,'base'),tot),tot>0?percent(Math.min(...ratios),tot)+' ～ '+percent(Math.max(...ratios),tot):'—'])
 }).join('');
 const extras=sum(yr.map(x=>({v:x.values[6]||0})),'v'),releases=sum(yr.map(x=>({v:x.values[7]||0})),'v');
 const yrDays=indices.reduce((s,u)=>s+(ok(series[u].counted)?A[u].days:0),0);
 $('independent').textContent=yrDays?'年度の感度 ｜ 範囲外の直接流入を流量×濃度で 1,000 (m³/日)·(Bq/L) 増やすごとに '+fmt(yrDays/100)+' 億Bq 追加。'+(tag==='Cs'?'今年度の再放出 '+fmt(releases)+' 億Bq。':'')+'範囲外と再放出を除いた供給比 '+percent(sum(yr,'counted')-extras-releases,tot)+'。差額には他の供給と推計誤差を含みます。':'集計対象月なし';
 const check=results.filter(o=>o.m>='2016-01'&&o.m<='2021-12').map(o=>o.Cs.chs[0]).filter(c=>ok(c.base));
 $('studyCheck').textContent='Kの検算（2016〜21年、'+check.length+'か月） 本試算のCs基底流比 '+percent(sum(check,'base'),sum(check,'load'))+'。筑波大の推定は基底流15%、屋根53%、地表31%。他の排水路へ転用していません。';
 $('fitNote').textContent='分母は港湾総流出。内訳は沈積控除後。'+(tag==='Cs'?'月末の仮想堆積Cs '+fmt(z.stock)+' 億Bq。':'')+'年度は収支が計算できた月だけを合算し、一部の月で未設定の成分は年度欄を空欄にします。';
 const peak=Math.max(1,...series.flatMap(o=>[o.gross,o.counted])),dx=915/series.length,X=j=>64+dx*j,Y=v=>193-167*v/peak;
 let g='',d='',gap=true;
 series.forEach((o,j)=>{
  if(A[j].m.endsWith('-01'))g+='<text x="'+X(j)+'" y="214" fill="#b9cede">'+A[j].m.slice(0,4)+'</text>';
  if(ok(o.counted)){let q=0;o.values.forEach((v,l)=>{if(v>0){g+='<rect x="'+X(j)+'" y="'+Y(q+v)+'" width="'+(dx-.3)+'" height="'+(Y(q)-Y(q+v))+'" fill="'+colorsM[l]+'"/>';q+=v}})}
  if(ok(o.gross)){d+=(gap?'M':'L')+(X(j)+dx/2)+' '+Y(o.gross);gap=false}else gap=true
 });
 $('multiChart').innerHTML=g+'<text x="4" y="21" fill="#fff">'+fmt(peak)+'</text><path d="M64 193H980" stroke="#819aa8"/><path d="'+d+'" fill="none" stroke="white" stroke-width="1.6"/><rect x="'+X(i)+'" y="16" width="'+dx+'" height="178" stroke="#fff" fill="#ffffff22"/>';
}
$('multiChart').onclick=e=>{const b=e.currentTarget.getBoundingClientRect(),i=Math.floor(((e.clientX-b.left)/b.width*1000-64)*A.length/915);if(A[i])goMonth(A[i].m)};
for(const id of ['oFlow','oCs','oH'])$(id).oninput=refresh;
function exportSources(){
 const rows=[['month','nuclide','channel','load','roof','surface','base','unsplit','flow_days','analysis_days','roof_share','nd','percentile','trap','release_rate','outside_Q','outside_C','port_total','target','supply','gap','bed_inventory',...labels]];
 results.forEach((o,i)=>{for(const tag of ['Cs','H']){
 const z=o[tag];
 for(const c of z.chs)if(ok(c.load))rows.push([o.m,tag,c.n,c.load,c.roof,c.surface,c.base,c.unknown,c.days,c.tests,c.roofPct,A[i].nd,val('lowFlow'),A[i].trap,val('remob'),param('oFlow'),param('o'+tag)]);
 rows.push([o.m,tag,'TOTAL',...Array(8).fill(null),A[i].nd,val('lowFlow'),A[i].trap,val('remob'),param('oFlow'),param('o'+tag),z.gross,z.target,z.counted,z.delta,z.stock,...z.values])
 }});
 return rows.map(a=>a.concat(Array(rows[0].length-a.length).fill('')).join(',')).join('\r\n')
}
$('multiCsv').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+exportSources()],{type:'text/csv'}));a.download='source-budget.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)};
