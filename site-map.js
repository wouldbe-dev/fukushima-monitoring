// Whole-site view: terrain, tanks, buildings, drainage and sampling points (site-map.json).
const siteData=/*SITE_DATA*/null,siteSeries=/*SITE_SERIES*/{},sitePointList=[];
{
// The detailed viewer keeps the point positions; run only its position table here.
const data=/*SITE_MODEL*/[];
const samplingSites=[];
/*SITE_PINS*/
for(const p of samplingSites)sitePointList.push({group:p.group,name:p.name,x:p.xyz[0],z:p.xyz[2],keys:p.keys.filter(k=>siteSeries[k]),desc:p.desc,url:p.url});
}
const siteGround=new T.Group(),siteSea=new T.Group();world.add(siteGround,siteSea);
const siteUnder=['サブドレン','ドレン・ウェル','地下水バイパス揚水井'];let siteWall,siteChosen=null,siteDots,sitePaintZone=()=>{};
const siteLayers=['sTank','sBuild','sWaste','sDrain','sPoint','sLine','uBypass'];
let siteHeightGrid;
const siteHeight=(()=>{
 const [x0,x1,z0,z1,s]=siteData.grid,n=(x1-x0)/s+1,m=(z1-z0)/s+1,H=siteData.dem.map((v,k)=>{
  const x=x0+k%n*s,z=z0+Math.floor(k/n)*s;
  if(x>=-975&&x<=-700&&z>=75&&z<=225)return 11.564;
  if(x>=-275&&x<=275&&z>=75&&z<=200)return 8.56;
  return v===null?-4:v
 });
 siteHeightGrid={x0,z0,s,n,m,H};
 return(x,z)=>{
  const u=Math.min(n-1.001,Math.max(0,(x-x0)/s)),v=Math.min(m-1.001,Math.max(0,(z-z0)/s)),i=Math.floor(u),j=Math.floor(v),a=u-i,b=v-j,k=j*n+i;
  return(H[k]*(1-a)+H[k+1]*a)*(1-b)+(H[k+n]*(1-a)+H[k+n+1]*a)*b
 }
})();
{
 const {x0,z0,s,n,m,H}=siteHeightGrid,pos=[],col=[],idx=[];
 H.forEach((y,k)=>{
  pos.push(x0+k%n*s,y,z0+Math.floor(k/n)*s);
  col.push(...(y<0?new T.Color(0x3f6f7f):new T.Color(0xa9bfa5).lerp(new T.Color(0x8c7154),Math.min(1,y/48))).toArray());
  if(k%n&&k>=n&&[H[k],H[k-1],H[k-n],H[k-n-1]].some(v=>v>-4))idx.push(k-n-1,k-1,k,k-n-1,k,k-n)
 });
 const g=new T.BufferGeometry();g.setAttribute('position',new T.Float32BufferAttribute(pos,3));g.setAttribute('color',new T.Float32BufferAttribute(col,3));g.setIndex(idx);g.computeVertexNormals();
 const mat=new T.MeshLambertMaterial({vertexColors:true,transparent:true,side:T.DoubleSide});surfaces.push([mat,1,'terrain']);
 siteGround.add(new T.Mesh(g,mat));
 const sea=new T.Mesh(new T.PlaneGeometry(4600,2300),new T.MeshLambertMaterial({color:0x20789d,transparent:true,opacity:.7,depthWrite:false}));sea.rotation.x=-Math.PI/2;sea.position.set(150,-.05,-900);siteSea.add(sea);surfaces.push([sea.material,.7,'water']);

 const lambert=(color,opacity=1)=>new T.MeshLambertMaterial({color,transparent:opacity<1,opacity,side:T.DoubleSide});
 const flat=(color,opacity,over)=>new T.MeshBasicMaterial({color,transparent:true,opacity,side:T.DoubleSide,depthTest:!over,depthWrite:false});
 const mesh=(layer,tri,mat,info,order=0)=>{const g=new T.BufferGeometry();g.setAttribute('position',new T.Float32BufferAttribute(tri,3));g.computeVertexNormals();const o=new T.Mesh(g,mat);o.renderOrder=order;if(info)o.userData.site=info;layers[layer].add(o);return o};
 const faces=(p,tri,y)=>{for(const f of T.ShapeUtils.triangulateShape(p.map(q=>new T.Vector2(...q)),[]))for(const i of f)tri.push(p[i][0],typeof y==='function'?y(...p[i]):y,p[i][1])};
 function block(p,h,tri){
  const base=Math.min(...p.map(q=>siteHeight(...q))),top=p.reduce((a,q)=>a+siteHeight(...q),0)/p.length+h;
  p.forEach((b,i)=>{const a=p.at(i-1);tri.push(a[0],base,a[1],b[0],base,b[1],b[0],top,b[1],a[0],base,a[1],b[0],top,b[1],a[0],top,a[1])});faces(p,tri,top)
 }
 function ribbon(paths,w,lift,dash=0){
  const tri=[];let run=0;
  for(const path of paths)for(let i=1;i<path.length;i++){
   const [a,b]=path[i-1],[c,d]=path[i],L=Math.hypot(c-a,d-b);if(!L)continue;
   const k=Math.ceil(L/(dash||22)),nx=(b-d)/L*w/2,nz=(c-a)/L*w/2;
   for(let j=0;j<k;j++,run++){
    if(dash&&run%2)continue;
    const [x,z,u,v]=[a+(c-a)*j/k,b+(d-b)*j/k,a+(c-a)*(j+1)/k,b+(d-b)*(j+1)/k],y=Math.max(0,siteHeight(x,z))+lift,q=Math.max(0,siteHeight(u,v))+lift;
    tri.push(x+nx,y,z+nz,x-nx,y,z-nz,u-nx,q,v-nz,x+nx,y,z+nz,u-nx,q,v-nz,u+nx,q,v+nz)
   }
  }
  return tri
 }
 // buildings, roads, rivers
 let tri=[];for(const [h,p] of siteData.buildings)block(p,h,tri);
 mesh('sBuild',tri,lambert(0xc3ccd0),{t:'敷地内の建物',d:'国土地理院の輪郭です。用途と現在の有無は確認していません。高さは面積で3段階に分けた模式値です。'});
 mesh('sBuild',ribbon(siteData.roads,1.6,.8),flat(0xe9efe9,.8));mesh('sBuild',ribbon(siteData.rivers,4,1),flat(0x4fb0e0,.9));
 for(const [name,x,z,h,parts] of siteData.places){
  const info={t:name,d:h?'東電の配置図（2026年11月）の位置です。'+(parts.length?'国土地理院の輪郭にないため、配置図の枠を立体にしました。':'')+'高さは模式値です。':'東電の配置図（2026年11月）で示された位置です。'};
  if(parts.length){tri=[];for(const p of parts)block(p,h,tri);mesh('sBuild',tri,lambert(0xe0d2ae),info)}
  sitePin(name,x,siteHeight(x,z)+(h||12),z,'sBuild',()=>siteShow(info.t,info.d),2,()=>!$('sGroup').value)
 }
 // waste storage areas
 for(const [kind,color] of [['瓦礫類',0xef6b5b],['伐採木',0x48b877],['使用済保護衣等',0xf1d24a]]){
  tri=[];const ps=siteData.waste.filter(w=>w[0]===kind).map(w=>w[1]);for(const p of ps)faces(p,tri,(x,z)=>siteHeight(x,z)+1.5);
  mesh('sWaste',tri,flat(color,.42),{t:kind+'の保管エリア',d:'東電の配置図で「'+kind+'」の保管エリアとされている枠です。保管量や線量は示していません。'});
  mesh('sWaste',ribbon(ps.map(p=>[...p,p[0]]),3,2),flat(color,.95))
 }
 // tanks
 const palette=[0x7fb3d5,0x9cc7c0,0xa7b8dc,0x8fc3e3,0xb4c6cf],zoneInfo=siteData.zones.map(([name,n,cap,mapped,p,shown])=>({t:'タンクエリア '+name,d:n+'基、公称容量の合計は約'+(cap/1000).toFixed(cap<1e5?1:0)+'千 m³（2026年11月12日現在の一覧）。'+(mapped?'タンクの位置は国土地理院の輪郭です。':'1基ごとの位置は公開図にないため、エリアの枠に基数分を並べた模式配置です。')+(shown!==n?'図に描いた数は'+shown+'基です。':'')}));
 const put=(list,colors,info)=>{
  const o=new T.InstancedMesh(new T.CylinderGeometry(1,1,1,20),new T.MeshLambertMaterial({color:0xffffff}),list.length),M=new T.Matrix4();
  list.forEach(([x,z,r,h],i)=>{const y=siteHeight(x,z);M.makeScale(r,h+1,r);M.setPosition(x,y+h/2-.5,z);o.setMatrixAt(i,M);o.setColorAt(i,new T.Color(colors(i)))});
  o.userData.site=info;o.frustumCulled=false;layers.sTank.add(o);return o
 };
 const tankMesh=put(siteData.tanks.map(t=>t.slice(1)),i=>palette[siteData.tanks[i][0]%5],i=>({...zoneInfo[siteData.tanks[i][0]],zone:siteData.tanks[i][0]}));
 put(siteData.other.map(o=>[...o,Math.min(10,Math.max(3,o[2]*1.4))]),()=>0x9aa5aa,()=>({t:'円筒形の構造物',d:'国土地理院の輪郭にある円筒形の構造物です。東電のタンク一覧（2026年11月）とは対応づけていません。用途と現在の有無も未確認です。'}));
 sitePaintZone=z=>{siteData.tanks.forEach((t,i)=>tankMesh.setColorAt(i,new T.Color(t[0]===z?0xffb84d:palette[t[0]%5])));tankMesh.instanceColor.needsUpdate=true};
 mesh('sTank',ribbon(siteData.zones.map(z=>[...z[4],z[4][0]]),1.8,1),flat(0xffc98a,.8));
 siteData.zones.forEach(([name,n,cap,mapped,p],i)=>{
  const x=p.reduce((a,q)=>a+q[0],0)/p.length,z=p.reduce((a,q)=>a+q[1],0)/p.length;
  sitePin(name,x,siteHeight(x,z)+13,z,'sTank',()=>siteShow(zoneInfo[i].t,zoneInfo[i].d,i),1,()=>!$('sGroup').value);
  const row=document.createElement('tr');row.innerHTML='<td></td><td style="text-align:right">'+n+'</td><td style="text-align:right">'+(cap/1000).toFixed(1)+'</td>';
  const b=document.createElement('button');b.textContent=name;b.style.cssText='padding:1px 6px;font-size:12px';b.onclick=()=>{siteFocus(x,z,520);siteShow(zoneInfo[i].t,zoneInfo[i].d,i)};row.firstChild.append(b);$('sZones').append(row)
 });
 // drainage and site boundary
 const drainColor={'A排水路':0x22d3ee,'D排水路':0x5b8def,'物揚場排水路':0x34d399,'K排水路':0xf472b6,'BC排水路（C側）':0xfbbf24,'BC排水路（B側）':0xfbbf24,'5・6号機排水路':0xc4b5fd};
 for(const [name,path] of Object.entries(siteData.drains)){
  const info={t:name,d:'東電の平面図からなぞった概略の経路です。深さ・勾配と枝管は示していません。'+(name.startsWith('BC')?'B・C排水路は下流で合流します。':'')};
  mesh('sDrain',ribbon([path],13,3),flat(0x06202c,.55,true),null,20);mesh('sDrain',ribbon([path],8,3),flat(drainColor[name],.95,true),info,21);
  const i=Math.floor(path.length/2),[a,b]=path[i-1],[c,d]=path[i];if(!name.includes('B側'))sitePin(name.replace('（C側）',''),(a+c)/2,siteHeight((a+c)/2,(b+d)/2)+4,(b+d)/2,'sDrain',()=>siteShow(info.t,info.d),0)
 }
 mesh('sLine',ribbon(siteData.limit,7,3,26),flat(0xff5d5d,.95,true),null,19);
 // groundwater bypass: wells to a schematic depth, pipes to the temporary tanks and to the sea
 const {pipes,out,low}=siteData.bypass,say=k=>({t:info[k][0],d:info[k][1]+' '+info[k][2]}),by=say('bypass');
 for(const [x,z] of Object.values(siteData.wells)){const top=siteHeight(x,z)+1,o=new T.Mesh(cyl,lambert(0x6fd3ff));o.position.set(x,(top+low)/2,z);o.scale.set(4,top-low,4);o.userData.site=by;layers.uBypass.add(o)}
 mesh('uBypass',ribbon(pipes,5,2.5),flat(0x6fd3ff,.95,true),by,22);mesh('uBypass',ribbon([out],5,2.5),flat(0xffffff,.9,true),{t:'地下水バイパスの放水配管',d:by.d},22);
 for(const [k,x,z,name] of [['bypass',55,372,'地下水バイパス揚水井'],['bypass',50,656,'一時貯留タンク'],['bypass',439.2,72.8,'バイパス放水口'],['sub',-216,157,'山側サブドレン'],['sub',37.7,60.5,'海側サブドレン']]){sitePin(name,x,siteHeight(x,z)+3,z,k==='sub'?'uSub':'uBypass',()=>siteShow(say(k).t,say(k).d),1,()=>current==='under');marks.find(m=>m.b.textContent===name).show=['under']}
 siteWall=mesh('uIce',ribbon([...new Map(layers.uIce.children.filter(o=>o.scale.x>1&&o.scale.y<1&&o.position.y>5).map(o=>[o.uuid,[[-1,0],[1,0]].map(([s])=>[o.position.x+s*Math.cos(o.rotation.y)*o.scale.x/2,o.position.z-s*Math.sin(o.rotation.y)*o.scale.x/2])])).values()],6,2),flat(0x7ea6ff,.95,true),say('ice'),20);
}
function sitePin(name,x,y,z,g,act,rank=1,vis){
 pin('whole',name,x,y,z,g==='sPoint'?'whole under':'whole',g);const m=marks.pop();m.b.onclick=act;m.rank=rank;m.vis=vis;m.id='-';
 const at=marks.findIndex(k=>k.rank>rank);at<0?marks.push(m):marks.splice(at,0,m)
}
// points: replace schematic offshore positions with those of the TEPCO sea map
const siteStyle={'排水路':0xffd43b,'港湾・海':0x4dd4ff,'護岸':0xff8a5c,'旧観測孔':0xc9a27a,'サブドレン':0x7ee081,'ドレン・ウェル':0x2fb68a,'建屋':0xd59bff,'立坑・放水路':0xff9ad5,'その他観測井':0xbfd36a,'敷地境界の線量計':0xff5d5d,'地下水バイパス揚水井':0xffffff};
for(const p of sitePointList){
 if(p.group==='港湾')p.group='港湾・海';
 const t=/\((T-[^)]+)\)/.exec(p.name);if(t&&siteData.sea[t[1]])[p.x,p.z]=siteData.sea[t[1]]
}
{
 const drainName={drain_K:'K排水路',drain_BC:'BC排水路',drain_A:'A排水路',drain_D:'D排水路',drain_mono:'物揚場排水路',drain_56:'5・6号機排水路'},map='https://www.tepco.co.jp/decommission/data/analysis/pdf_csv/form_pdf/',sea=map+'seawater_map_form-j.pdf#page=2';
 for(const [k,[x,z]] of Object.entries(siteData.outlets)){
  const keys=['排水路｜'+drainName[k]+' 排水口'];if(k==='drain_BC')keys.push('排水路｜C排水路 排水口');
  sitePointList.unshift({group:'排水路',name:drainName[k]+' 採水点',x,z,keys:keys.filter(q=>siteSeries[q]),url:map+'drainage_map_form-j.pdf',desc:'東電のサンプリング箇所図からの概略位置です。'+(['drain_A','drain_D','drain_mono'].includes(k)?'物揚場付近に3点が並び、図に個別の名前がないため、対応は経路からの推定です。':'')})
 }
 for(const [k,name] of [['T-2','南放水口付近 (T-2)'],['T-A1','放水口近傍 北 (T-A1)'],['T-A2','放水口近傍 東 (T-A2)'],['T-A3','放水口近傍 南 (T-A3)']]){
  const [x,z]=siteData.sea[k];sitePointList.push({group:'港湾・海',name,x,z,keys:['港湾｜'+name].filter(q=>siteSeries[q]),url:sea,desc:'東電の海水採取位置図からの概略です。'+(k==='T-2'?'安全を確保できない場合の代替地点 T-2-1 は、約1.2 km南にあります。':'')})
 }
 for(const [k,[x,z]] of Object.entries(siteData.mp))sitePointList.push({group:'敷地境界の線量計',name:k,x,z,keys:['線量率｜'+k].filter(q=>siteSeries[q]),url:'https://www.tepco.co.jp/decommission/data/monitoring/monitoring_post/index-j.html',desc:'敷地境界付近のモニタリングポスト。位置は東電の配置図からの概略です。'});
 for(const [k,[x,z]] of Object.entries(siteData.wells))sitePointList.push({group:'地下水バイパス揚水井',name:'揚水井 No.'+k,x,z,keys:[],url:map+'pump_well_south_map_form-j.pdf',desc:'東電の位置図（2017年の写真）からの概略です。濃度の推移はこのサイトに収録していません。'});
 for(const p of sitePointList)p.y=Math.max(1,siteHeight(p.x,p.z)+3);
 const c=document.createElement('canvas');c.width=c.height=64;const q=c.getContext('2d');q.beginPath();q.arc(32,32,27,0,7);q.fillStyle='white';q.fill();q.lineWidth=7;q.strokeStyle='#06202c';q.stroke();
 siteDots=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({size:12,sizeAttenuation:false,vertexColors:true,map:new T.CanvasTexture(c),transparent:true,alphaTest:.3,depthTest:false,depthWrite:false}));siteDots.renderOrder=30;siteDots.frustumCulled=false;layers.sPoint.add(siteDots);
 const used=new Set(sitePointList.flatMap(p=>p.keys)),lost=Object.keys(siteSeries).filter(k=>!used.has(k));$('sLostN').textContent=lost.length+'件';$('sLost').textContent=lost.join('、')||'なし';
 const groups=[...new Set(sitePointList.map(p=>p.group))].sort((a,b)=>Object.keys(siteStyle).indexOf(a)-Object.keys(siteStyle).indexOf(b));
 $('sGroup').add(new Option('すべて',''));for(const g of groups){$('sGroup').add(new Option(g+'（'+sitePointList.filter(p=>p.group===g).length+'）',g));const e=document.createElement('span');e.innerHTML='<i style="display:inline-block;width:10px;height:10px;border-radius:50%;border:1px solid #06202c;background:#'+siteStyle[g].toString(16).padStart(6,'0')+'"></i> ';e.append(g);$('sKey').append(e)}
 for(const p of sitePointList)sitePin(p.name.replace(' 採水点',''),p.x,p.y,p.z,'sPoint',()=>sitePointShow(p),p.group==='敷地境界の線量計'?1:3,()=>$('sGroup').value?p.group===$('sGroup').value:p===siteChosen||current==='whole'&&p.group==='敷地境界の線量計');
 $('sGroup').onchange=()=>{siteFill();const a=siteVisible();if($('sGroup').value){const X=a.map(p=>p.x),Z=a.map(p=>p.z),x=(Math.min(...X)+Math.max(...X))/2,z=(Math.min(...Z)+Math.max(...Z))/2;siteFocus(x,z,Math.max(260,(Math.max(...X)-Math.min(...X))*1.25,(Math.max(...Z)-Math.min(...Z))*1.4*w/h))}else go(current)};
 $('sPoint').onchange=()=>{const p=sitePointList[+$('sPoint').value];if(p&&$('sPoint').value!==''){siteFocus(p.x,p.z,420);sitePointShow(p)}};siteFill()
}
function siteVisible(){const g=$('sGroup').value;return sitePointList.filter(p=>g?p.group===g:current!=='under'||siteUnder.includes(p.group))}
function siteFill(){
 const a=siteVisible();$('sPoint').replaceChildren(new Option('地点を選ぶ',''));for(const p of a)$('sPoint').add(new Option(p.name+(p.keys.length?'':'（推移なし）'),sitePointList.indexOf(p)));
 siteDots.geometry.setAttribute('position',new T.Float32BufferAttribute(a.flatMap(p=>[p.x,p.y,p.z]),3));siteDots.geometry.setAttribute('color',new T.Float32BufferAttribute(a.flatMap(p=>new T.Color(siteStyle[p.group]||0xffffff).toArray()),3))
}
function siteFocus(x,z,width){focus.set(x,Math.max(0,siteHeight(x,z)),z);zoom=Math.max(.52,Math.min(12,Math.max(views[current][6],views[current][7]*w/h)/Math.max(width,240)));draw()}
function siteShow(title,desc,zone=-1){siteChosen=null;$('sPoint').value='';sitePaintZone(zone);$('sTitle').textContent=title;$('sDesc').textContent=desc;$('sNote').textContent='';$('sChart').replaceChildren();document.querySelector('aside').scrollTop=0;draw()}
function siteReset(){if(current==='under')siteShow('遮水壁・サブドレン・地下水バイパス','青い壁が陸側遮水壁（凍土壁）、黄と緑の井戸が海側・山側のサブドレン、水色が高台の地下水バイパスです。壁や井戸を選ぶと説明が、丸い点を選ぶと濃度の推移が出ます。壁や井戸の深さは一部が模式値です。');else siteShow('福島第一の敷地全体','タンク、建物、排水路、採水点を1枚に重ねました。丸い点を選ぶと濃度や線量の推移が出ます。タンクや建物を選ぶと概要が出ます。')}
function sitePointShow(p){
 siteShow(p.name,p.desc);siteChosen=p;if([...$('sPoint').options].some(o=>o.value===''+sitePointList.indexOf(p)))$('sPoint').value=sitePointList.indexOf(p);
 if(!p.keys.length){$('sNote').textContent='推移データは収録していません。'}else siteChart(p,p.keys[0]);
 const a=document.createElement('a');a.href=p.url;a.target='_blank';a.rel='noopener';a.textContent='位置の出典 ↗';$('sNote').append(' ',a);draw()
}
function siteChart(p,key,nu){
 const box=$('sChart'),S=siteSeries[key],dose=key.startsWith('線量率'),names=Object.keys(S);nu=nu&&S[nu]?nu:names[0];box.replaceChildren();
 const bar=(list,on,f)=>{if(list.length<2)return;const d=document.createElement('div');d.style.cssText='display:flex;gap:4px;flex-wrap:wrap;margin:4px 0';for(const [v,t] of list){const b=document.createElement('button');b.textContent=t;b.style.cssText='padding:2px 8px;font-size:12px';b.setAttribute('aria-pressed',v===on);b.onclick=()=>f(v);d.append(b)}box.append(d)};
 bar(p.keys.map(k=>[k,k.split('｜')[1]]),key,k=>siteChart(p,k,nu));bar(names.map(n=>[n,n]),nu,n=>siteChart(p,key,n));
 const raw=S[nu],pts=[];for(let i=0;i<raw.length;i+=2)pts.push([raw[i],Math.abs(raw[i+1]),raw[i+1]<0]);
 const W=272,H=170,L=42,B=20,lo0=Math.min(...pts.map(q=>q[1])),hi0=Math.max(...pts.map(q=>q[1])),log=!dose;
 let lo=log?Math.floor(Math.log10(lo0)):0,hi=log?Math.ceil(Math.log10(hi0)):hi0*1.08;if(log&&hi===lo)hi++;
 const m0=Math.floor(pts[0][0]/12)*12,m1=Math.max(m0+12,Math.ceil((pts.at(-1)[0]+1)/12)*12),X=m=>L+(m-m0)/(m1-m0)*(W-L-14),Y=v=>8+(hi-(log?Math.log10(v):v))/(hi-lo)*(H-B-8);
 let s='<svg viewBox="0 0 '+W+' '+H+'" style="width:100%;display:block" role="img" aria-label="'+nu+'の推移">';
 const steps=log?Array.from({length:hi-lo+1},(_,i)=>lo+i).filter((v,i)=>(hi-lo<6||i%2===0)):[0,.25,.5,.75,1].map(f=>f*hi0);
 for(const v of steps){const y=log?Y(10**v):Y(v),t=log?(v<4&&v>-3?String(+(10**v).toPrecision(1)):'1e'+v):v.toPrecision(2);s+='<line x1="'+L+'" x2="'+(W-6)+'" y1="'+y+'" y2="'+y+'" stroke="#dce6e5"/><text x="'+(L-4)+'" y="'+(y+3)+'" font-size="9" fill="#577179" text-anchor="end">'+t+'</text>'}
 const every=Math.max(1,Math.ceil((m1-m0)/12/5));for(let y=0;y<=(m1-m0)/12;y+=every)s+='<text x="'+X(m0+y*12)+'" y="'+(H-6)+'" font-size="9" fill="#577179" text-anchor="middle">'+(2011+m0/12+y)+'</text>';
 if(dose)s+='<polyline fill="none" stroke="#087267" stroke-width="1.6" points="'+pts.map(q=>X(q[0])+','+Y(q[1])).join(' ')+'"/>';
 else for(const q of pts)s+='<circle cx="'+X(q[0]).toFixed(1)+'" cy="'+Y(q[1]).toFixed(1)+'" r="2" '+(q[2]?'fill="white" stroke="#8aa3a6"':'fill="#087267"')+'/>';
 const div=document.createElement('div');div.innerHTML=s+'</svg>';const tip=document.createElement('div');tip.style.cssText='font-size:12px;min-height:19px';box.append(div,tip);
 const unit=dose?'μSv/h':'Bq/L',say=q=>(2011+Math.floor(q[0]/12))+'年'+(q[0]%12+1)+'月　'+(q[2]?'検出限界未満（<'+q[1]+'）':q[1]+' '+unit);
 tip.textContent='最新　'+say(pts.at(-1));div.onpointermove=e=>{const r=div.getBoundingClientRect(),m=m0+((e.clientX-r.left)/r.width*W-L)/(W-L-14)*(m1-m0);tip.textContent=say(pts.reduce((a,b)=>Math.abs(b[0]-m)<Math.abs(a[0]-m)?b:a))};div.onpointerleave=()=>tip.textContent='最新　'+say(pts.at(-1));
 $('sNote').textContent=dose?'月ごとの平均（月2回の公表値）。':'月ごとの最大値、縦軸は対数。白丸はその月がすべて検出限界未満で、限界値を示します。';
 if(!dose){const a=document.createElement('a');a.href='water.html';a.textContent='全データは水質ページへ';$('sNote').append(' ',a)}
}
function siteDraw(){
 const on=siteOn();for(const k of siteLayers){layers[k].visible=on&&switches[k].checked;switches[k].parentElement.style.display=on?'':'none'}
 siteGround.visible=on&&switches.terrain.checked;siteSea.visible=on&&switches.water.checked;for(const k of ['uIce','uSub'])layers[k].visible=switches[k].checked&&(on||layers.below.visible);siteWall.visible=current==='whole';if(on)layers.terrain.visible=layers.water.visible=false
}
function sitePick(px,py){
 if(!siteOn())return false;let best=null,d=12;
 if(layers.sPoint.visible)for(const p of siteVisible()){const v=new T.Vector3(p.x,p.y*world.scale.y,p.z).project(cam),r=Math.hypot((1+v.x)*w/2-px,(1-v.y)*h/2-py);if(r<d){d=r;best=p}}
 if(best){sitePointShow(best);return true}
 const objs=[...siteLayers.filter(k=>layers[k].visible).flatMap(k=>layers[k].children.filter(o=>o.userData.site)),...targets.filter(o=>o.parent.visible&&o.visible&&info[o.userData.id])];
 const hit=ray.intersectObjects(objs,false).sort((a,b)=>(b.object.parent===layers.sDrain)-(a.object.parent===layers.sDrain)||a.distance-b.distance)[0];if(!hit)return true;
 let s=hit.object.userData.site;if(typeof s==='function')s=s(hit.instanceId);if(s)siteShow(s.t,s.d,s.zone??-1);else{const [t,a]=info[hit.object.userData.id];siteShow(t,a)}
 return true
}
