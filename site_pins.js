;(()=>{
const root="https://www.tepco.co.jp/decommission/information/committee/",road=root+"roadmap_progress/pdf/2026/d261126_",map=road+"15-j.pdf#page=20",shore=road+"34-j.pdf#page=",old=root+"local_reconciliation/pdf/2017/l171116_04-j.pdf#page=",shaft="https://www.tepco.co.jp/nu/fukushima-np/handouts/2017/images1/handouts_170127_05-j.pdf#page=";
const M=[],byObject=new Map(),unknown="位置は図上の概略。孔深・採水深度は未確認。",level=n=>'水位 O.P. 図読｜'+n;
function put(group,name,xyz,keys,url,desc=unknown,levels=[],obj=null){
 const point={group,name,xyz,keys,url,desc,levels};
 M.push(point);if(obj)byObject.set(obj,point)
}
const at=(x,z,h=10)=>[(x-438)/1.44,h,(z-189)/1.44],model=(o)=>[o.parts[0][0],Math.max(...o.parts.map(p=>p[5])),o.parts[0][1]];
const find=t=>data.find(o=>o.title===t),wells=n=>'護岸履歴｜護岸観測孔 No.'+n;
for(const o of data.filter(o=>o.layer==='well'&&o.label.startsWith('No.'))){
 const n=o.label.slice(3),raw=o.label+({'1-9':'(深掘)','2-2':'(浅堀)','2-3':'(浅堀)'}[n]||'');
 const group=Number(n[0])<2?4:5;
 put('護岸',o.label,model(o),['護岸原表｜'+raw,wells(n),'ブロー水｜'+raw],shore+group,'孔深 '+(4-o.parts[0][4])+' m。'+(n==='1-6'?'2022年調査の採取位置は孔底から1 m上。全時期共通とは限りません。':'実際の採水深度は未確認。'),n==='2-5'?[level('No.2-5')]:[],o)
}
for(const [n,x,z] of [['1-10',687,183],['1-15',515,325],['1-4',488,386],['1-5',513,411],['1-3',380,390],['2-9',877,174]]){
 put('旧観測孔','旧 No.'+n,[(x*.52-510)/1.67,4,(z*.55-220)/1.67],[wells(n)],old+80,'2017年の配置図からの概略。孔深・採水深度は未確認。')
}
const early='https://www.tepco.co.jp/nu/fukushima-np/handouts/2014/images/handouts_140411_04-j.pdf#page=';
for(const [n,x,z] of [['0-1-1',117,53],['1-13',573,228]]){
 put('旧観測孔','旧 No.'+n,[(62+x*.48-510)/1.67,4,(76+z*.48-220)/1.67],[wells(n)],early+4,'2014年図の旧孔。現在の測点と区別。孔深・採水深度は未確認。')
}
const sd={1:[225,267],2:[171,266],8:[146,385],9:[146,368],18:[328,473],19:[367,474],20:[365,460],21:[437,440],22:[359,383],23:[379,378],24:[420,379],25:[420,275],26:[350,275],27:[295,274],30:[599,275],31:[544,275],32:[494,275],33:[445,277],34:[445,327],37:[443,500],40:[551,382],45:[630,492],49:[696,471],51:[735,460],52:[730,386],53:[740,375],55:[786,375],56:[784,274],57:[749,275],58:[698,273],59:[631,272],201:[91,318],202:[91,332],203:[122,413],204:[164,410],205:[179,441],206:[203,460],207:[292,505],208:[309,509],209:[497,469],210:[545,477],211:[589,453],212:[678,499],213:[706,492],214:[704,460],215:[744,441]};
for(const [n,[x,z]] of Object.entries(sd)){
 const o=find('海側サブドレン '+n)||find('山側サブドレン '+n),id='No.'+n;
 put('サブドレン','SD '+n,o?model(o):at(x,z),['サブドレン｜'+id],map,unknown,[1,2,8,9,18,19,20,21,22,23,24,25,26,27,31,32,33,34,40,45,51,52,53,55,56,58,59].includes(+n)?['水位 O.P.｜サブドレン '+id]:[],o)
}
for(const n of 'ABCDE'){
 const o=find('地下水ドレン観測井 '+n)
 put('ドレン・ウェル','観測井 '+n,model(o),['地下水ドレン｜観測井 '+n],map,unknown,[],o)
 put('ドレン・ウェル','ポンド '+n+' 揚水井',model(o),['地下水ドレン｜揚水井 '+n],root+'local_reconciliation/pdf/2017/l170117_03-j.pdf#page=42','同名ポンドの区域代表。揚水井の個別位置・深度は未確認。観測井とは別試料。')
}
for(let i=1;i<4;i++){
 const o=data.find(s=>s.label.startsWith(i+'・'+(i+1)+'号機間 ')&&s.layer==='well');
 put('ドレン・ウェル',i+'・'+(i+1)+' 改修ウェル',model(o),['改修ウェル｜'+i+','+(i+1)+'号機改修ウェル汲み上げ水'],i===1?old+80:shore+5,i===1?'1・2号機間の改修ウェルの区域代表。5 mのウェルポイントの深度は適用しません。':'図の改修ウェル表記は1.5 m。採水深度は未確認。',[],i===1?null:o)
}
for(const o of data.filter(o=>o.layer==='building'&&/原子炉建屋|タービン建屋/.test(o.title))){
 const n=o.title.replace(' ',''),keys=['建屋｜'+n+'滞留水'];if(n==='1号機タービン建屋')keys.push('建屋｜1号機T/B床ドレンサンプピット水');
 put('建屋',o.unit+' '+(n.includes('原子炉')?'R/B':'T/B'),model(o),keys,map,'建屋の代表位置。採水場所・深度は未確認。床ドレンと建屋滞留水は別系列。',n==='2号機タービン建屋'?[level('2号機 タービン建屋')]:[],o)
}
for(const [n,x,z] of [[1,262,362],[2,416,392],[3,604,383],[4,766,377]]){
 put('建屋',n+' 廃棄物処理',at(x,z,13),['建屋｜'+n+'号機廃棄物処理建屋滞留水'],map,'建屋群の区域代表。試料位置・深度は未確認。')
}
for(const [n,x,z] of [['Gi-16',582,130],['Gi-22',357,133],['Gi-19',249,124],['Go-19',268,110],['Gi-18',410,125]]){
 put('その他観測井',n,[(x-406)/1.138,10,(z-118)/1.138+8],['その他観測井｜10m盤観測井('+n+')'],road+'15-j.pdf#page=18','互層観測井の図からの概略。10m盤は地盤区分で、孔深・採水深度ではありません。')
}
const sc=find('2号機 立坑C');
put('立坑・放水路','2号 立坑C',model(sc),['トレンチ・ダクト｜2号機 海水配管トレンチ 立坑C'],shaft+6,'旧監視孔。立坑の構造標高と採水深度は異なります。トンネルAの試料ではありません。',[level('2号機 立坑C')],sc);
for(const [n,x,z] of [[1,304,398],[2,467,405],[3,630,412],[1,730,377],[2,730,387]]){
 const end=x===730?'下流側':'上流側';
 put('立坑・放水路',n+' 放水路 '+end,[(x-467)*.84,4,(z-485)*.84+72],['放水路｜'+n+'号機放水路'+end+'立坑'],old+85,'2017年採取図の概略。'+(x===730?'図では放水口上部より採水。':'')+'採水深度未確認。')
}
for(const [n,x,z] of [['RW28',266,245],['Co-14',299,218],['2T-3',387,216]])put('立坑・放水路',n+' 旧水位',at(x,z,5),[],shaft+8,unknown,[level(n)]);
for(const [name,x,z] of [['港湾口（1F港湾口）',528,207],['港湾中央',479,363],['港湾内 西側',448,363],['港湾内 北側',410,405],['港湾内 東側',527,284],['港湾内 南側',570,284],['物揚場前（港湾内）',458,422],['5号機取水口前',327,418],['6号機取水口前',278,418],['5・6号機放水口北側 (T-1)',220,440],['北防波堤北側 (T-0-1)',211,247],['南防波堤南側 (T-0-3)',829,254],['港湾口北東側 (T-0-1A)',210,74],['港湾口東側 (T-0-2)',502,74],['港湾口南東側 (T-0-3A)',828,74],['港湾内 仕切堤南',399,479],['1〜4号機取水口内北側（東波除堤北側）',451,511],['1〜4号機取水口内南側（南側遮水壁前）',668,511]]){
 put('港湾',name,z===511?[(x-556)*1.78,0,(z-536)*1.78-82]:[(x-570)*3.12,0,(z-401)*3.12-80],['港湾｜'+name],shore+2,'港湾図の概略。移設前の位置とは異なる場合があります。水深・採水深度は未確認。')
}
for(const [n,x,z] of [['1号機取水口遮水壁前（2019/4廃止）',478,535],['2号機取水口遮水壁前（2018/12廃止）',539,535],['3・4号機取水口間（旧地点）',624,535]]){
 put('港湾',n,[(x-556)*1.78,0,(z-536)*1.78-82],['港湾｜'+n],shore+2,'旧海水採取地点。図上の概略で、採取深度は未確認。')
}
window.samplingSites=M;
for(const p of M){
 if(p.name==='No.1-6')p.extra='https://www.tepco.co.jp/decommission/information/newsrelease/reference/pdf/2022/1h/rf_20220120_3.pdf#page=2';
 if(p.name==='No.1-9')p.desc+=' CSVの深掘表記と図の孔深との対応は要確認。';
}
const overlay=document.createElement('div');overlay.id='sitePins';stage.append(overlay);
const group=$('pinGroup'),pick=$('pinPick');
for(const g of new Set(M.map(p=>p.group)))group.add(new Option(g,g));
function visit(p){window.openAtlas(p)}
window.visitObject=o=>{if(byObject.has(o)){visit(byObject.get(o));return true}return false};
window.linkSeries=o=>{if(!byObject.has(o))return;const b=document.createElement('button');b.textContent='この地点の推移';b.onclick=()=>visit(byObject.get(o));$('info').prepend(b)};
function frameSite(p){
 if(localView)closeLocal();
 stopMonths();setUnit(0,false);select(-1);
 const rows=p?[p]:M.filter(m=>m.group===group.value);if(!rows.length)return;
 const xs=rows.map(o=>o.xyz[0]),zs=rows.map(o=>o.xyz[2]),mi=Math.min,ma=Math.max;
 yaw=0;elevation=1.27;focus.set((mi(...xs)+ma(...xs))/2,4,(mi(...zs)+ma(...zs))/2);
 span=ma(p?96:180,(ma(...xs)-mi(...xs)+80)*1.15,(ma(...zs)-mi(...zs)+120)*width/height*1.1);draw()
}
group.onchange=()=>{
 pick.replaceChildren(new Option('地点を選んで拡大',''));overlay.replaceChildren();
 for(const p of M.filter(p=>p.group===group.value)){
  pick.add(new Option(p.name,M.indexOf(p)));const b=document.createElement('button');b.className='waterPin';b.textContent=p.name;b.title=p.desc;b.onclick=()=>visit(p);b.site=p;overlay.append(b)
 }
 if(group.value)frameSite();else draw()
};
pick.onchange=()=>{if(pick.value!=='')frameSite(M[+pick.value])};
$('pinView').onclick=()=>{if(pick.value!=='')visit(M[+pick.value]);else window.openAtlas()};
window.drawSitePins=()=>{
 overlay.hidden=localView||!group.value;
 if(overlay.hidden)return;
 const used=[];
 for(const b of overlay.children){
  const [x,y,z]=b.site.xyz,v=new T.Vector3(x,y*world.scale.y,z).project(cam);
  const u=(1+v.x)*width/2,t=(1-v.y)*height/2;
  b.hidden=u<0||u>width||t<0||t>height;if(b.hidden)continue;
  const w=b.offsetWidth,h=23,l=Math.max(0,Math.min(width-w,u-w/2));let top=t-12;
  for(const off of [0,-25,25,-50,50,-75,75,-100,100]){const yy=t-12+off;if(yy>=0&&yy<height-h&&!used.some(([a,c,d])=>l<a+d+2&&l+w+2>a&&Math.abs(c-yy)<24)){top=yy;break}}
  used.push([l,top,w]);b.style.left=l+'px';b.style.top=top+'px';
  const dx=u-l-w/2,dy=t-top-h/2;b.style.setProperty('--length',Math.hypot(dx,dy)+'px');b.style.setProperty('--angle',Math.atan2(dy,dx)+'rad');
 }
};
})();
