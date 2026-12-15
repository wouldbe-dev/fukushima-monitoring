"""Refresh the public analysis plans and preserve the last usable copy per CSV."""
from pathlib import Path
import csv, datetime, gzip, io, json, math, os, re, unicodedata as ud
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
BASE=Path(__file__).resolve().parent
CACHE=BASE/"cache"/"water_points.json.gz"
ROOT="https://www.tepco.co.jp/decommission/data/daily_analysis/"

HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) fukushima-water/1.0"}

def request(url):
    res=requests.get(url,headers=HEADERS,timeout=(6,20))
    res.raise_for_status()
    return res.content

def discover(key, year):
    url=ROOT+key+"/"+str(year)+"-j.html"
    soup=BeautifulSoup(request(url),"html.parser")
    plans={}
    for link in soup.select('a[href*=".csv"]'):
        table=link.find_parent("table")
        if table is None:continue
        name=ud.normalize("NFKC","".join(table.stripped_strings)).split("計画番号")[0].replace("分析計画名称","")
        src=urljoin(url,link["href"])
        if not src.startswith(ROOT+"csv/") or not src.endswith(".csv"):continue
        if (key=="groundwater" and re.search("サブドレン|地下水ドレン",name)
            or key=="retained_water" and re.match("[1234]号|3,4号",name)
            or key=="unit1_4" and re.search("改修ウェル|リチャージウェル|トレンチ|ケーブルダクト|地下水観測孔|放水路立坑",name)):
            plans[src]=(key,name)
    if not plans:raise ValueError("no matching plans")
    return plans

def site(k,n,s):
 s=ud.normalize('NFKC',s).strip().replace('1~4号設備','').strip()
 if k=='groundwater':
  if 'サブドレン' in s:
   m=re.search(r'No[.]\s*(\d+)$',s)
   if m and int(m[1]) not in range(60,200):return 'サブドレン','No.'+m[1]
  elif 'ドレン' in s:
   m=re.search(r'(揚水井|観測井|中継タンク).*?([A-E])\)?$',s)
   if m:return '地下水ドレン',m[1]+' '+m[2]
 elif '立坑C水質' in n and '2号' in n:return 'トレンチ・ダクト','2号機 海水配管トレンチ 立坑C'
 elif '改修ウェル' in n:return '改修ウェル',s
 elif '放水路' in s and '立坑' in s and len(s)<32:return '放水路',re.sub(r'[(]?\d+月分[)]?$','',s.replace('V:・共用設備-','').replace('構内設備他','').replace('-',''))
 elif '観測孔No.' in s and 'ブロー' in n:return 'ブロー水',s.split('観測孔')[-1].replace('(調査)','')
 elif '観測孔No.' in s and 'シリーズ' in n:return '護岸原表',s.split('観測孔')[-1].replace('月初め','').strip()
 elif k=='retained_water':
  s=s.removeprefix('建屋内汚染水')
  if s.startswith('IV:'):
   m=re.search(r'([12]号機)-',s)
   if not m or '復水器' in s:return
   if '原子炉' in s or 'R/B' in s:s=m[1]+'原子炉建屋滞留水'
   elif '床ドレン' in s:s=m[1]+'T/B床ドレンサンプピット水'
   elif 'T/B' in s:s=m[1]+'タービン建屋滞留水'
   else:return
  if re.match('[1-4]号機|3,4号機',s):return '建屋',s
 elif re.search('トレンチ|ダクト|観測井|立坑',s) and len(s)<40 and not s.startswith('V:'):return 'トレンチ・ダクト' if '観測井' not in s else 'その他観測井',s.replace('盤 ','盤')
fields=[['Cs-137'],['全β放射能','全β','total-β(全β線)'],['Sr-90'],['H-3','H-3(トリチウム）','3H(トリチウム）'],['Cs-134'],['塩素(Cl)','Cl(塩素、塩素イオン)','塩化物イオン'],['導電率'],['SS(浮遊物質)']]

def parse(raw,k,n):
 try:text=raw.decode('utf-8-sig')
 except UnicodeDecodeError:text=raw.decode('cp932',errors='replace')
 reader=csv.DictReader(io.StringIO(text))
 if not {'試料名称','試料採取日'}.issubset(reader.fieldnames or []):raise ValueError('unexpected CSV')
 result={}
 for x in reader:
  label=site(k,n,x.get('試料名称',''))
  if not label:continue
  try:d=datetime.datetime.strptime(x['試料採取日'],'%Y/%m/%d').date().isoformat()
  except:continue
  vs=[None]*9
  for i,L in enumerate(fields):
   for key in L:
    v=(x.get(key+'_結果') or '').strip().replace('＜','<')
    if not v:continue
    u=x.get(key+'_単位','')
    try:q=float(v.lstrip('<'))
    except:continue
    if not math.isfinite(q):continue
    if i<5 and u=='Bq/cm3':q*=1000
    elif i<5 and u!='Bq/L':continue
    if i==5 and u not in ('ppm','mg/L'):continue
    if i==6 and u not in ('μS/cm','µS/cm'):continue
    if i==7 and u!='mg/L':continue
    j=8 if i==5 and u=='ppm' else i
    vs[j]='<'+format(q,'.9g') if v.startswith('<') else float(format(q,'.9g'))
    break
  if any(v is not None for v in vs):
   result.setdefault('｜'.join(label),[]).append([d,*vs])
 return result

def read_cache():
    choices=[]
    for path in (CACHE,BASE/'data/water_points.json.gz'):
        try:
            with gzip.open(path,'rt',encoding='utf8') as f:
                obj=json.load(f)
            if len(obj[1])>100:choices.append(obj)
        except (OSError,ValueError,IndexError,EOFError):pass
    if choices:return max(choices,key=lambda x:x[2].get("checked","") if len(x)>2 else "")
    raise ValueError("Missing water baseline")

def update(backfill_from=None):
    sources,series,*meta=read_cache()
    plans={}
    now=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    fy=now.year-int(now.month<4)
    years=['index',fy-1]
    if backfill_from is not None:
        years=['index']+list(range(backfill_from,fy))
    failures=[]
    for key in ('unit1_4','groundwater','retained_water'):
        for year in years:
            try:plans.update(discover(key,year))
            except Exception as exc:failures.append([key,str(year),str(exc)[:100]])
    def load(url):
        try:return url,parse(request(url),*plans[url]),None
        except Exception as exc:return url,{},str(exc)[:100]
    count=0
    used_idxs={r[1] for rows in series.values() for r in rows}
    with ThreadPoolExecutor(4) as pool:
        for url,new,error in pool.map(load,plans):
            if error:failures.append([url,error]);continue
            if not new:
                if url in sources and sources.index(url) in used_idxs:
                    failures.append([url,'empty export, old rows kept'])
                continue
            if url not in sources:sources.append(url)
            idx=sources.index(url)
            # Reject truncated exports, including a missing day or analyte.
            old={n:[r for r in rows if r[1]==idx] for n,rows in series.items()}
            def coverage(rows):
                return {(r[0],i) for r in rows for i,v in enumerate(r[1:]) if v is not None}
            if any(not coverage([[r[0],*r[2:]] for r in rows])<=coverage(new.get(n,[])) for n,rows in old.items() if rows):
                failures.append([url,'incomplete replacement, old rows kept']);continue
            for n,rows in new.items():
                vals=[r for r in series.get(n,[]) if r[1]!=idx]
                vals.extend([d,idx,*vs] for d,*vs in dict.fromkeys(map(tuple,rows)))
                series[n]=sorted(vals,key=lambda r:r[0])
            count+=1
    status={'checked':now.date().isoformat(),'plans':len(plans),'loaded':count,'issues':len(failures)}
    CACHE.parent.mkdir(parents=True,exist_ok=True)
    if count:
        tmp=CACHE.with_suffix('.tmp')
        with gzip.open(tmp,'wt',encoding='utf8') as f:json.dump([sources,series,status],f,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        os.replace(tmp,CACHE)
    CACHE.with_name('water_status.json').write_text(json.dumps([status,failures],ensure_ascii=False,indent=2),encoding='utf8')
    print(status)
    if failures:print(failures[:2])
    if not count:raise RuntimeError("Water refresh failed. Previous data preserved.")

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument('--backfill',type=int,default=None,help='Start fiscal year for historical backfill (e.g. 2019)')
    update(ap.parse_args().backfill)
