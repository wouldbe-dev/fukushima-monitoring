// Runs after updateFlow, so depth, selected area and analyte match the scene.
{
 let box=$('liveEvidence');
 if(!box){
   box=document.createElement('div'); box.id='liveEvidence';
   box.style.cssText='margin:7px 0;padding:9px;border-left:3px solid #50d2c1;background:#102e38;color:#e1eeef;font:12px/1.6 sans-serif';
   $('flowNote').after(box);
 }
 box.replaceChildren();
 const line=(s,colour)=>{const d=document.createElement('div');d.textContent=s;if(colour)d.style.color=colour;box.append(d)};
 const pair=archive.heads[currentMonth()];
 if(!byTime())line('固定条件を比較中。月別水位は不使用。');
 else if(!pair)line('同日水位の組なし ｜ 仮定水頭を使用','#ffcf82');
 else {
   const [day,sd,gd]=pair;
   line(day+' 頃 ｜ 水位図の概読値','#79e6d5');
   line('海側SD '+sd.toFixed(1)+' ／ 地下水ドレン '+gd.toFixed(1)+' m T.P.');
   line('代表水位差（SD − ドレン） '+(sd-gd).toFixed(1)+' m');
   line('区域の平均・代表値を境界に仮定。個別孔の勾配は未確認。');
 }
 if(!frame)line('添付図の参考表示。最新月で自動解析を表示。');
 else if(stream.visible && flowSegments.length && flowSite && metric<3){
   const [back,down]=flowSegments, start=back[0], end=down.at(-1);
   const dz=end[2]-start[2],dh=end[1]-start[1];
   line('下流端の相対位置 ｜ '+(Math.abs(dz)<5?'海陸差小':dz<0?'海側':'陸側')+'・'+(Math.abs(dh)<1?'高低差小':dh>0?'上方':'下方'),'#82dfef');
   const value=flowSite.sample.values[metric], options=[];
   let count=0;
   for(const o of wellsForFlow){
     if(o===flowSite || o.label[3]!==flowSite.label[3])continue;
     const c=o.sample.values[metric];
     if(typeof c!=='number')continue;
     count++;
     if(typeof value!=='number'||c<=value)continue;
     const [x,z]=o.parts[0], y=4-sampleDepth(o);
     const dist=back.map(p=>Math.hypot(x-p[0],y-p[1],z-p[2]));
     const min=Math.min(...dist);
     if(min>25||dist.indexOf(min)===0)continue;
     options.push({o,c,min,score:Math.log10(c/value)/(1+min/5)});
   }
   line('供給域の手掛かり ｜ '+analytes[metric],'#ffce83');
   const areaVals=wellsForFlow.filter(o=>o.label[3]===flowSite.label[3] && typeof o.sample.values[metric]==='number');
   if(areaVals.length>=3){
     const high=areaVals.sort((a,b)=>b.sample.values[metric]-a.sample.values[metric])[0];
     line('区画内の最高値 '+high.label+' ｜ '+formatValue(high.sample.values[metric])+' Bq/L');
     if(high===flowSite)line('この孔から上流の供給域は濃度比較だけでは絞れません。');
   }
   if(typeof value!=='number'||!count)line('比較可能な定量値が不足しています。');
   else if(!options.length && areaVals[0]!==flowSite)line('逆流線の近くに通過点より高濃度の孔はありません。');
   else for(const {o,c,min} of options.sort((a,b)=>b.score-a.score).slice(0,2)){
      const b=document.createElement('button');
      b.textContent=o.label+'　約'+Math.round(min)+' m 離隔';
      b.onclick=()=>{stopMonths();$('track').value=o.label;refresh();followFlow()};
      box.append(b);
      line(o.sample.dates[metric]+'　'+formatValue(c)+' Bq/L');
   }
   line('同区画・同月の定量値を上流線から25 m以内で比較。採水日は異なり得ます。漏洩や到達の証明には使えません。','#b2c5cd');
 }
}
