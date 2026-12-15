"""Preserve TEPCO sample IDs, times and limits across different analysis plans."""
import csv,unicodedata,io,re
from pathlib import Path
from urllib.request import urlopen
import concurrent.futures
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'/'tracer-samples.csv'
if not OUT.exists() and (ROOT/'tracer-samples.csv').exists():
    OUT=ROOT/'tracer-samples.csv'  # older standalone archives
BASE='https://www.tepco.co.jp/decommission/data/daily_analysis/csv/'
HEADER='分類 地点 日 時刻 依頼番号 計画 Cs137_BqL H3_BqL 全β_BqL URL'.split()
def samples(b,name):
    r=csv.reader(io.StringIO(b.decode('cp932')))
    cols=next(r)
    names='試料名称 試料採取日 試料採取時間 依頼番号 分析計画名称 Cs-137_結果 H-3_結果 全β放射能_結果 試料性状 Cs-137_単位 H-3_単位 全β放射能_単位'
    idx=[cols.index(k) for k in names.split()]
    for x in r:
        if not x:continue
        n,d,t,i,p,c,h,beta,kind,*units=[unicodedata.normalize('NFKC',x[j]).strip() for j in idx]
        if not (c or h):continue
        if n.startswith('排水路・河川K排水路') and '調査分析' in p:
            g,k='K調査',n.split('K排水路')[1]
        elif n=='排水路・河川K排水路排水口' and '定例' in p:g,k='K定例','排水口'
        elif n=='構内設備他港湾口海水' and p=='港湾内海水分析':g,k='港口','港湾口'
        else:
            m=re.fullmatch('(構内設備他|発電所構外)港湾口(北東|東|南東)側海水(\\(迅速\\))?',n)
            if not m:continue
            if p=='港湾外海水分析':g='通常'
            elif '迅速' in p:g='迅速'
            else:continue
            k=m[2]
        assert kind=='液体' and all(not v or unit=='Bq/L' for v,unit in zip((c,h,beta),units)),(name,i,units,kind)
        yield [g,k,d.replace('/','-'),t,i,p,c,h,beta,BASE+name[:4]+'/'+name]
def write(a):
    if len(a)<3000 or len({x[4] for x in a})!=len(a):
        raise ValueError('Incomplete sample set or duplicate request ID')
    tmp=OUT.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(HEADER);w.writerows(sorted(a,key=lambda x:(x[2],x[3],x[4])))
    tmp.replace(OUT)
def update_tracer():
    with OUT.open(encoding='utf-8-sig') as f:old=list(csv.reader(f))[1:]
    year=max(x[4][:4] for x in old)
    urls=sorted({x[-1] for x in old if x[4][:4]==year})
    def pull(u):
        if not u.startswith(BASE):raise ValueError(u)
        with urlopen(u,timeout=60) as f:a=list(samples(f.read(),u.split('/')[-1]))
        previous={r[4]:r for r in old if r[-1]==u}
        current={r[4]:r for r in a}
        if any(i not in current or any(r[j] and not current[i][j] for j in (6,7,8)) for i,r in previous.items()):
            raise ValueError('Missing result, retaining previous sample set: '+u)
        return a
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        write([x for x in old if x[-1] not in urls]+[x for part in pool.map(pull,urls) for x in part])
if __name__=='__main__':update_tracer()
