const mData=/*MONO_DATA*/{},mGroup=new T.Group(),mCap=document.createElement('div');
world.add(mGroup);mCap.id='mCap';stage.append(mCap);
const mNodes=[
 ['⑫ 地下水排水管',[-655,19,316],'旧研修棟北側付近の地下水。2021年3月21日のCs-137は65〜68 Bq/L。管別流量とH-3は不明。'],
 ['④ 地表の側溝',[-512,30,364],'一時保管域からの排水。3月21日の全βは最大1,700 Bq/L。保管容器由来と推定された降雨時の経路。'],
 ['③ 合流後',[-582,23,239],'②と⑫側の合流後、④・⑤の流入前。3月21日のCs-137は53、27、150 Bq/L。⑫だけでは説明できない変動。'],
 ['⑦ 下流',[-408,14,102],'複数の側溝を合わせた下流。⑧の新設排水路からも別の水が合流。'],
 ['⑩ 物揚場排水路',[-616,4,7],'定例点は混合水。港の円全体が物揚場の負荷。内側の色は地下水に割り当てた割合。⑫単独の寄与は不明。'],
 ['⑧ 新設排水路',[-349,27,209],'大熊通りほかの排水。3月21日のCs-137は4.6、5.6、検出限界4.2 Bq/L未満。']
];
let mIndex=4;
const mPins=[],mColors=[0x48cfff,0xffb04c,0x147276,0x147276,0x147276,0xb59de5];
function mObj(geom,col,p,i){
 let o=new T.Mesh(geom,new T.MeshBasicMaterial({color:col,depthTest:false,depthWrite:false,transparent:true,opacity:.95,side:T.DoubleSide}));
 o.position.set(...p);o.renderOrder=21;mGroup.add(o);
 if(i!=null){o.userData.mono=i;targets.push(o)}
 return o
}
function mPath(path,color){
 for(let k=1;k<path.length;k++){
  let a=new T.Vector3(...path[k-1]),b=new T.Vector3(...path[k]),v=b.clone().sub(a),len=v.length();
  let o=mObj(new T.CylinderGeometry(3,3,len,10),color,a.clone().lerp(b,.5).toArray());
  o.quaternion.setFromUnitVectors(new T.Vector3(0,1,0),v.normalize());
  if(len>55){
   let tip=mObj(new T.ConeGeometry(8,19,12),color,a.lerp(b,.58).toArray());tip.quaternion.copy(o.quaternion)
  }
 }
}
const mp=mNodes.map(n=>n[1]),join=[-539,22,207];
mPath([mp[0],mp[2]],mColors[0]);mPath([mp[1],[-510,28,271],join],mColors[1]);
mPath([[-678,25,283],mp[2],join,mp[3],[-381,6,23],[-580,5,23],mp[4],[-644,2,-51]],mColors[2]);
mPath([mp[5],[-350,15,109],[-397.8,10.96,72]],mColors[5]);
for(let [i,[name,p]] of mNodes.entries()){
 let o=mObj(new T.SphereGeometry(7,18,12),mColors[i],p,i);o.scale.y=.48;o.renderOrder=22;
 pin('mono',name,...p,'mono','terrain');let b=marks.at(-1).b;b.onclick=()=>mPick(i);mPins.push(b)
}
const mRings=[0xd3dde1,0x00a99c].map((color,i)=>{
 let o=mObj(new T.CircleGeometry(1,64),color,[-644,2+i,-57],4);o.rotation.x=-Math.PI/2;o.renderOrder=23+i;return o
});
function mPick(i){mIndex=i;mUpdate()}
const mYears=[...new Set(Object.keys(mData).map(k=>k.split('|')[1]))].sort().reverse();
function mGet(y){return mData[[$('mNu').value,y,$('mRain').value,$('mND').value].join('|')]}
function mNum(x,n=2){return x==null?'—':x.toFixed(n)}
function mRatio(x,y){return x==null||!y?'—':mNum(100*x/y,2)+'%'}
function mLoad(r){let x=r[+$('mPersist').value];return x==null?null:x*+$('mFrac').value/100}
function mSum(a,j){let b=a.map(r=>j==null?mLoad(r):r[j]);return b.includes(null)?null:b.reduce((u,v)=>u+v,0)}
function mMonths(){
 let sel=$('mMonth');sel.replaceChildren(new Option('全期間',''));
 for(let r of mGet($('mYear').value)[1])sel.add(new Option(+r[0].slice(5)+'月',r[0]))
}
function mUpdate(){
 let y=$('mYear').value,nu=$('mNu').value,[p,rows,cap]=mGet(y),m=$('mMonth').value,a=rows.filter(r=>!m||r[0]===m),sum=j=>mSum(a,j);
 let load=sum(),total=sum(5),days=sum(1);
 $('mPct').textContent=$('mFrac').value+'%';
 $('mStats').innerHTML=nu+'　'+(m||y+'年度'+(rows.length<12?'（途中）':''))+'　地下水由来と仮定<strong>'+mNum(load,3)+' 億Bq</strong>物揚場 '+mNum(total,3)+' 億Bq の '+mRatio(load,total)+'<br>対 排水路計 '+mRatio(load,sum(8))+'　対 既知流入 '+mRatio(load,sum(9));
 let max=Math.max(...rows.map(r=>r[5]),.001);
 $('mPlot').replaceChildren();
 for(let r of rows){
  let b=document.createElement('button'),v=mLoad(r);b.title=r[0]+'　'+mNum(v,3)+' / '+mNum(r[5],3)+' 億Bq';
  b.setAttribute('aria-pressed',r[0]===m);b.setAttribute('aria-label',b.title);
  b.innerHTML='<i style="height:'+70*(r[5]-(v??0))/max+'px"></i><i style="height:'+70*(v??0)/max+'px"></i>'+Number(r[0].slice(5));
  b.onclick=()=>{$('mMonth').value=m===r[0]?'':r[0];mUpdate()};$('mPlot').append(b)
 }
 $('mNote').innerHTML='<b>'+mNodes[mIndex][0]+'</b>　'+mNodes[mIndex][2];
 $('mObs').innerHTML='積算 '+sum(2)+' / '+days+'日　同日採水 '+sum(3)+'日　雨量判定 '+sum(4)+'日<br>年度の無雨日 '+p[4]+'日　流量中央値 '+mNum(p[7]==null?null:p[7]*86400,1)+' m³/日<br>無雨時の採水 '+p[5]+'件中 ND '+p[6]+'件<br>中央値　無雨 '+mNum(p[8],3)+' ／ 雨あり '+mNum(p[9],3)+' Bq/L';
 $('mBound').textContent=cap==null?'⑫のH-3は未確認。出口の混合水から⑫単独の負荷は決まりません。':'⑫が常に65 Bq/L以上で、移動中の吸着・沈降なしと仮定した場合、無雨日の水量比上限の年度中央値は '+mNum(cap)+'%。負荷比とは別です。';
 $('mTrend').innerHTML='<table><tr><th>年度</th><th>全量</th><th>仮定分</th><th>対既知</th></tr>'+mYears.map(t=>{
 let z=mGet(t)[1],v=mSum(z);return '<tr><td>'+t+(z.length<12?'※':'')+'</td><td>'+mNum(mSum(z,5))+'</td><td>'+mNum(v)+'</td><td>'+mRatio(v,mSum(z,9))+'</td></tr>'
 }).join('')+'</table><small>※ 途中年度。選択した月にかかわらず年度計を表示。</small>';
 mPins.forEach((b,i)=>b.setAttribute('aria-pressed',i===mIndex));
 let radius=34;
 mRings[0].scale.setScalar(radius);mRings[1].scale.setScalar(total&&load!=null?radius*Math.sqrt(load/total):0);
 mRings[1].material.color.setHex(nu==='Cs-137'?0x00867e:0x7355b6);
 for(let bar of $('mPlot').querySelectorAll('i+i'))bar.style.background=nu==='Cs-137'?'#00867e':'#7355b6';$('mPlot').previousElementSibling.querySelector('span').style.color=nu==='Cs-137'?'#00867e':'#7355b6';
 mCap.innerHTML='接続の模式図　水色 ⑫ ／ 橙 ④ ／ 紫 ⑧<br>港の円内　'+nu+' 仮定分 '+mRatio(load,total)+'　位置・深度は概略';
 draw()
}
for(let y of mYears)$('mYear').add(new Option(y+'年度',y));
$('mYear').value=mYears.includes('2025')?'2025':mYears[0];mMonths();
for(let k of ['mYear','mNu','mRain','mND','mPersist','mFrac','mMonth'])$(k).oninput=()=>{if(['mYear','mNu'].includes(k)){let old=$('mMonth').value;mMonths();if(k==='mNu'&&[...$('mMonth').options].some(o=>o.value===old))$('mMonth').value=old}mUpdate()};
