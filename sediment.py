"""TEPCO IX. Keep outlet SS, dry sediments and K filtration tests separate."""
import csv,io,re,json,datetime,unicodedata,math,collections
from pathlib import Path
from urllib.parse import urljoin
from fetch_water_points import request,BeautifulSoup
ROOT=Path(__file__).resolve().parent
CACHE=ROOT/'cache/sediment.json'
BASE=ROOT/'data/sediment.json'
def norm(s):
    return unicodedata.normalize('NFKC',s or '').strip()
def result(row,key,unit):
    s=norm(row.get(key+'_結果'))
    if not s or norm(row.get(key+'_単位'))!=unit:return None
    try:x=float(s.lstrip('<'))
    except ValueError:return None
    if not math.isfinite(x) or x<0:return None
    return '<'+str(x) if s.startswith('<') else x
def parse(b):
    try:s=b.decode('utf-8-sig')
    except UnicodeDecodeError:s=b.decode('cp932',errors='replace')
    rows=csv.DictReader(io.StringIO(s))
    if '試料名称' not in (rows.fieldnames or []):raise ValueError('CSV format')
    out=[]
    for r in rows:
        name=norm(r['試料名称']).split('排水路・河川')[-1].lstrip('-')
        try:d=datetime.datetime.strptime(norm(r['試料採取日']),'%Y/%m/%d').date().isoformat()
        except ValueError:continue
        uid=r.get('依頼番号','')
        match=re.fullmatch(r'(K|A|BC|物揚場)排水路(排水口|土砂)',name)
        if match:
            if match[2]=='排水口':
                v=result(r,'浮遊物質量(SS)','mg/L')
                if v is None:v=result(r,'SS(浮遊物質)','mg/L')
                kind='ss'
            else:v=result(r,'Cs-137','Bq/kg/(D)');kind='soil'
            if v!=None:out.append([kind,d,match[1],v,uid])
        if name.startswith('K排水路--') and 'ろ過' in name:
            m=re.search('ろ過([前後])',name)
            v=result(r,'Cs-137','Bq/L')
            if m and v!=None:
                site=re.sub(r'\s+','',name.split('--',1)[1]).replace('(ろ過'+m[1]+')','').replace('ろ過'+m[1],'').rstrip('-')
                out.append([m[1],d,site,v,uid])
    return out
def stored():
    # 公開済みの版と手元の控えのうち、原表ごとに件数の多い方を使う
    table=json.loads(BASE.read_bytes())
    for u,rows in (json.loads(CACHE.read_bytes()) if CACHE.exists() else {}).items():
        if len(rows)>=len(table.get(u,[])):table[u]=rows
    return table
def update_sediment():
    table=stored()
    errors=[];loaded=0
    now=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    for y in ['index',now.year-1-int(now.month<4)]:
        url=f'https://www.tepco.co.jp/decommission/data/daily_analysis/drainage_channel/{y}-j.html'
        try:soup=BeautifulSoup(request(url),'html.parser')
        except Exception as e:errors.append(str(e));continue
        for a in soup.select('a[href*=".csv"]'):
            t=a.find_parent('table')
            if not t:continue
            title=norm(''.join(t.stripped_strings)).split('計画番号')[0]
            if not re.search('排出水|排水路土砂|K排水路',title):continue
            u=urljoin(url,a['href'])
            if not u.startswith('https://www.tepco.co.jp/decommission/data/daily_analysis/csv/'):continue
            try:
                rows=parse(request(u));loaded+=1
                if not {(*r[:3],r[4]) for r in table.get(u,[])}<={(*r[:3],r[4]) for r in rows}:raise ValueError('incomplete')
                if rows:table[u]=rows
            except Exception as e:errors.append([u,str(e)])
    CACHE.parent.mkdir(exist_ok=True)
    tmp=CACHE.with_suffix('.tmp')
    tmp.write_text(json.dumps(table,ensure_ascii=False),encoding='utf8');tmp.replace(CACHE)
    CACHE.with_name('sediment_status.json').write_text(json.dumps([str(now.date()),errors],ensure_ascii=False),encoding='utf8')
    print('sediment',len(table),'sources',len(errors),'issues')
    if errors and not loaded:raise RuntimeError('底土・排出水の原表を取得できません。前回の値を保持します')
def get_inputs():
    table=stored()
    flow=json.loads(next((ROOT/p/'parsed_drain_flow.json') for p in ['cache','data'] if (ROOT/p/'parsed_drain_flow.json').exists()).read_bytes())['records']
    obs=[];pairs=[];by=collections.defaultdict(list)
    for i,(url,rows) in enumerate(table.items()):
        for kind,d,n,v,uid in rows:
            if kind in ['前','後']:by[i,d,n,kind].append((v,uid))
            else:obs.append([d,n,kind,v,uid,i,flow.get(n+'排水路',{}).get(d,[None])[0] if kind=='ss' else None])
    for (i,d,n,k),a in list(by.items()):
        b=by.get((i,d,n,'後'),[])
        if k=='前' and len(a)==len(b)==1:pairs.append([d,n,*a[0],*b[0],i])
    months=collections.defaultdict(dict)
    for n in ('K','A','BC','物揚場'):
        for d,row in flow[n+'排水路'].items():
            if row[0]==None or (n=='A' and d<'2018-03-26') or (n=='K' and d<'2015-04-17'):continue
            x=months[d[:7]].setdefault(n,[0,0]);x[0]+=row[0]*86400;x[1]+=1
    return dict(urls=list(table),obs=sorted(obs),pairs=sorted(pairs),vol=months)
if __name__=='__main__':update_sediment()
