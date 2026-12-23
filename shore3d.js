if(typeof world==='undefined')return;
const band=new T.Group();world.add(band);
const layer=(y,h,color)=>{
 const mesh=new T.Mesh(new T.BoxGeometry(420,h,48),new T.MeshBasicMaterial({color,transparent:true,opacity:.64}));
 mesh.position.set(-67,y,-124);band.add(mesh);return mesh
};
const old=layer(-6.6,.55,0x78c3c7),deposit=layer(-6.08,.48,0xb58452),sand=layer(-5.64,.4,0xecd49b),cap=layer(-5.34,.2,0x75e4c4);
const upper=layer(-5.15,.12,0xe4b16c);
const strata=layer(-23.6,.6,0x736f9d);
strata.position.z=-87;strata.material.opacity=.24;
let selected=null;
const markers=new T.Group();world.add(markers);
window.shoreMonth=()=>{stopMonths();return currentMonth()};
let dataByMonth={},names=[],palette=[];
const chart=document.createElement('div');chart.id='supplyChart';$('shoreState').before(chart);
const stack=new T.Group();world.add(stack);
const columns=Array.from({length:8},(_,j)=>{
 const mesh=new T.Mesh(new T.BoxGeometry(28,1,13),new T.MeshBasicMaterial({transparent:true,opacity:.88}));
 stack.add(mesh);return mesh
});
window.shoreApply=(r,rows,labels,colors,k)=>{
 dataByMonth=Object.fromEntries(rows.map(o=>[o.m,o]));names=labels;palette=colors;
 switchMetric(k?2:0);areaView(-1);
 const i=months.indexOf(r.m);
 if(i<0){alert('この月の3Dデータがありません');return}
 selected=r;document.getElementById('shoreDialog').close();changeMonth(i+1);
};
let last='';
window.shoreScene=()=>{
 const m=currentMonth(),r=selected?.m===m?selected:null;
 const b=dataByMonth[m]?.[metric===0?'Cs':'H'];
 stack.visible=!!b&&b.counted!=null&&(metric===0||metric===2)&&!localView&&+$('cut').value>=4&&mode==='volume';
 chart.hidden=!stack.visible;
 if(stack.visible){
  let txt='<b>'+m+' '+(metric===0?'Cs-137':'H-3')+' 供給内訳（億Bq）</b><br>海上の棒は比較図・位置は任意。左の番号は北からの順。<br>';
  const peak=Math.max(...b.values.filter(Number.isFinite),.00001);
  columns.forEach((mesh,j)=>{
   const v=b.values[j],h=14*v/peak;
   mesh.visible=v>0;mesh.material.color.set(palette[j]);mesh.scale.y=Math.max(.001,h);
   mesh.position.set(-235+j*46,1+h/2,-130);
   txt+='<span style="color:'+palette[j]+'">'+(j+1)+' '+names[j]+' '+(v==null?'—':+v.toPrecision(3))+'</span><br>'
  });
  chart.innerHTML=txt+'当月最大値で高さを正規化。— は未算入。';
 }
 const state=m<'2015-05'?'港湾被覆完了前・施工月':m<'2023-10'?'港湾被覆後':m<'2024-07'?'開渠再被覆工事月':'開渠再被覆後';
 band.visible=water.visible&&!localView&&+$('cut').value>=-5;
 sand.visible=m>='2024-02';cap.visible=m>='2024-07';
 deposit.visible=m>='2023-01';
 upper.visible=!!r&&m>='2024-07'&&r.sedM3>0&&r.covered===4;
 strata.visible=m>='2015-11';
 if(upper.visible)upper.material.opacity=Math.min(.9,.3+Math.log1p(r.sedM3)*.15);
 const key=(r?.ids||'');
 if(key!==last){
  for(const p of markers.children){p.geometry.dispose();p.material.dispose()}markers.clear();
  for(const o of wellsForFlow.filter(o=>key.split(' ').includes(o.label.slice(3)))){
    const [x,z]=o.parts[0],p=new T.Mesh(new T.TorusGeometry(3,.48,8,28),new T.MeshBasicMaterial({color:0xffdf72,depthTest:false,transparent:true}));
    p.rotation.x=Math.PI/2;p.position.set(x,4.4,z);p.renderOrder=99;markers.add(p)
  }last=key
 }
 markers.visible=!!r&&!localView&&+$('cut').value>=4;
 $('shoreState').textContent=state+' ｜ 紫は壁下地層の模式帯（流出未確認）。開渠の模式層（水色 旧被覆・茶 堆積確認・砂色と緑 再被覆）'+(r?'　黄環＝収支の採用孔。等価量 '+(r.q?.toFixed(1)??'—')+' m³/日、Cs説明比 '+(r.ratio?.toFixed(2)??'—')+'％。排水路Csの港湾総流出比 '+(r.drainPct?.toFixed(1)??'—')+'%。壁下等の追加仮定 '+(r.extra??'—')+' m³/日。'+(upper.visible?'黄土色は当月の仮想堆積 '+r.sedM3.toPrecision(3)+' m³（厚さは誇張）。':'')+'流線と独立。':'　収支画面で月を3Dに反映できます。')
};window.shoreScene();draw();
