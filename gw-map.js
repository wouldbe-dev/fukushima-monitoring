const budgetGroup=new T.Group(),budgetCaption=document.createElement('div');
world.add(budgetGroup);stage.append(budgetCaption);budgetCaption.id='gCap';budgetCaption.hidden=true;
{
 const tracks={
  A:[[-920,25,390],[-730,30,338],[-683,24,221],[-706,9,42],[-732,4,-103]],
  D:[[-310,34,438],[-360,30,293],[-514,23,169],[-648,6,38],[-646,4,-72]],
  '物揚場':[[-471,26,270],[-393,15,119],[-412,6,23],[-575,4,13],[-552,4,-61]],
  K:[[-310,17,223],[185,17,207],[312,10,160],[315,4,-114],[235,4,-156]],
  BC:[[-54,34,433],[241,27,335],[370,8,172],[372,4,-149],[319,4,-215]],
  '壁外':[[-376,7,97],[-376,1,-115]],
  '壁経由':[[10,5,32],[10,1,-168]],
  '北側':[[-888,11,134],[-888,2,-118]]
 };
 const symbols={},routes=Object.keys(tracks);
 function mesh(geom,color,pt,name,order){
  const o=new T.Mesh(geom,new T.MeshBasicMaterial({color,depthTest:false,depthWrite:false,transparent:true,opacity:.93,side:T.DoubleSide}));
  o.position.copy(pt);o.renderOrder=order;budgetGroup.add(o);
  if(routes.indexOf(name)<5){o.userData.routeKey=name;targets.push(o)}
  return o
 }
 routes.forEach((name,index)=>{
  const pts=tracks[name].map(p=>new T.Vector3(...p)),end=pts.at(-1),direct=index>=5,objects=[];
  for(let i=1;i<pts.length;i++){
   const u=pts[i-1],v=pts[i],dir=v.clone().sub(u),length=dir.length(),mid=u.clone().lerp(v,.5);
   let line=mesh(new T.CylinderGeometry(5,5,length,8),0x14726f,mid,name,25);
   line.quaternion.setFromUnitVectors(new T.Vector3(0,1,0),dir.normalize());
   objects.push(line);
   if(i===pts.length-1||length>240){
    let tip=mesh(new T.ConeGeometry(16,32,10),0x14726f,u.clone().lerp(v,.57),name,26);
    tip.quaternion.copy(line.quaternion);objects.push(tip)
   }
  }
  const ring=mesh(new T.CircleGeometry(1,40),0xffffff,end,name,27),disc=mesh(new T.CircleGeometry(1,40),0x07afa7,end,name,28);
  ring.rotation.x=disc.rotation.x=-Math.PI/2;
  pin('budget',name,...end.toArray(),'budget','terrain');
  let b=marks.at(-1).b;
  if(name==='BC'){marks.at(-1).p.x-=64;marks.at(-1).p.z-=24}
  b.onclick=()=>{if(!direct)window.gwPick(name);else{document.getElementById('gTip').textContent=['物揚場側と北端外側の仮定。南端は港外。','壁経由の流出量は未確定。海側4孔を代用。','旧7ピット濃度と港内移行率による別案。'][index-5]}};
  symbols[name]={objects,ring,disc,b,direct}
 });
 window.paintGW=(values,sel,q,w,n,nu,year,pct,count)=>{
  const loads={...values,'壁外':q,'壁経由':w,'北側':n},max=Math.max(.001,...Object.values(loads).map(v=>v||0));
  for(let k of routes){
   const {objects,b,ring,disc,direct}=symbols[k],v=loads[k],color=direct?0xffb341:sel===k?0x6ffff1:0x057e83;
   let radius=v>0?Math.sqrt(v/max)*48:0;
   ring.scale.setScalar(radius+2.4);disc.scale.setScalar(radius);
   ring.visible=disc.visible=radius>0;disc.material.color.setHex(color);
   for(let part of objects){part.visible=v!=null&&(!direct||v>0);part.material.color.setHex(color);part.material.opacity=v>0?.96:.35}
   b.textContent=k+' '+(v==null?'—':direct&&v===0?'未算入':v.toFixed(2));b.setAttribute('aria-pressed',sel===k);
  }
  budgetCaption.innerHTML=year+'　'+nu+'（億Bq）　説明率 '+pct+'　'+document.getElementById('gMode').selectedOptions[0].text+' '+document.getElementById('gRate').value+'/日'+'<br>青緑 排水路の内数 ／ 橙 直接流入　円面積は画面内の相対量<br>経路・出口は模式配置　比較対象 '+count+'か月';
  if(current==='budget')draw()
 }
}

{
 const main=[...budgetGroup.children],usual=marks.filter(m=>m.id==='budget');
 const panels={sea:[],branch:[]},notes={sea:[],branch:[]},points=[];
 function mark(kind,name,x,y,z){
  pin('inspection',name,x,y,z,'','terrain');
  const m=marks.at(-1);notes[kind].push(m);
  m.b.onclick=()=>document.getElementById('gInvest').scrollIntoView({block:'nearest'});
  return m.b;
 }
 function obj(kind,shape,col,x,y,z,alpha=1){
  const o=new T.Mesh(shape,new T.MeshBasicMaterial({transparent:true,opacity:alpha,color:col,depthWrite:false,depthTest:false,side:T.DoubleSide}));
  o.position.set(x,y,z);o.renderOrder=32;budgetGroup.add(o);panels[kind].push(o);return o;
 }
 for(const [k,name,x,z] of [['outside','港外3点',-191,-790],['port_mouth','港湾口',-233,-615],['port_in_north','北',-358,-314],['port_in_east','東',-222,-446],['port_in_south','南',-72,-363],['port_in_west','西',-360,-172],['port_center','中央',-234,-251],['port_mono','物揚場前',-492,-105]]){
  const circle=obj('sea',new T.CylinderGeometry(1,1,1,36),0x1ec6af,x,3,z,.84);
  points.push([circle,mark('sea',name,x,4,z),k,name]);
 }
 for(const [x,z,w,d,h] of [[68,110,88,11,29],[190,110,56,11,29],[59,144,46,42,43],[120,118,40,28,20],[144,155,26,55,16],[180,148,29,24,42]]){
  obj('branch',new T.BoxGeometry(w,1,d),0xf3c553,x,h,z,.59)
 }
 const node=obj('branch',new T.SphereGeometry(6,16,12),0xff7736,117,17,209);
 node.renderOrder=35;
 for(const [x,y,z] of [[60,31,105],[177,31,108],[64,39,144],[142,15,163]]){
  const u=new T.Vector3(x,y,z),v=node.position,mid=u.clone().lerp(v,.5),dir=v.clone().sub(u);
  const line=obj('branch',new T.CylinderGeometry(1,1,u.distanceTo(v),6),0xffe79b,...mid.toArray(),.92);
  line.quaternion.setFromUnitVectors(new T.Vector3(0,1,0),dir.normalize());
 }
 mark('branch','3号機側',58,41,116);
 mark('branch','4号機側',185,41,116);
 mark('branch','34(6) 東　旧集水図',117,17,209);
 mark('branch','K排水路',18,17,212);
 let prior;window.resetStudyFocus=()=>{prior=null};
 window.paintStudy=(kind,delta,tag)=>{
  if(current!=='budget'){prior=null;return}

  for(let o of main){if(kind==='sea')o.visible=false}
  for(const m of usual)m.show=kind==='routes'?['budget']:[];
  for(const key of ['sea','branch']){
   for(const o of panels[key])o.visible=key===kind;
   for(const m of notes[key])m.show=key===kind?['budget']:[];
  }
  if(kind!==prior){
   if(kind==='branch'){focus.set(113,18,141);zoom=3.65;el=51*rad;yaw=0;$('vertical').value=2}
   else if(kind==='sea'){focus.set(-275,1,-438);zoom=.91;el=72*rad;yaw=0;$('vertical').value=2}
   else if(prior){focus.set(-295,4,85);zoom=1;el=56*rad;yaw=5*rad;$('vertical').value=3}
  }
  prior=kind;
  for(const [o,b,key,name] of points){
   const d=delta[key],rad1=d==null?0:Math.max(5,Math.sqrt(Math.abs(d))*24);
   o.scale.set(rad1,1,rad1);o.material.color.setHex(d<0?0x4fbbf2:0xffa641);
   b.textContent=name+' '+(d==null?'—':(d>0?'+':'')+d.toFixed(2));
  }
  if(kind==='branch')budgetCaption.innerHTML=tag+'　34(6)の集水候補<br>黄は下屋などの関係範囲。線は集水の関係を示す模式図。<br>現況の管路位置・採水時の通水は未確認';
  if(kind==='sea')budgetCaption.innerHTML=tag+'　放出前後と比べた H-3 の差（Bq/L）<br>橙は上昇 ／ 青は低下　地点は概略、港外は3点平均';
  draw()
 };
}
