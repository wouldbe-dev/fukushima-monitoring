"""Update only public analytical tables used when cloud fetches are unavailable."""
import gzip,json,sys
from pathlib import Path
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parent

def publish(name, payload):
    target=ROOT/'data'/name
    tmp=target.with_suffix(target.suffix+'.new')
    tmp.write_bytes(payload)
    tmp.replace(target)

def public_urls(items):
    for url in items:
        domain=urlparse(url).hostname or ''
        if not url.startswith('https://') or not domain.endswith(('.tepco.co.jp','.meti.go.jp','.nra.go.jp','.jma.go.jp')):
            raise ValueError('unexpected source in public dataset')

def save_water():
    from fetch_water_points import CACHE
    payload=json.loads(gzip.decompress(CACHE.read_bytes()))
    sources,series,info=payload
    public_urls(sources)
    if len(series)<100 or not info.get('loaded'):raise ValueError('incomplete water fetch')
    publish('water_points.json.gz',gzip.compress(json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),mtime=0))
    # Do not publish machine-specific exceptions.
    entries=json.loads(CACHE.with_name('water_status.json').read_bytes())[1]
    clean=[[e[0],e[1]] for e in entries if len(e)==2 and e[0].startswith('https://www.tepco.co.jp/decommission/data/daily_analysis/csv/') and e[1] in ('empty export, old rows kept','incomplete replacement, old rows kept')]
    publish('water_status.json',json.dumps([info,clean]).encode())
    print('water',info)

def save_levels():
    from fetch_levels import STORE
    levels=json.loads(STORE.read_bytes())
    public_urls(levels.keys())
    if not levels:raise ValueError('no level reports')
    publish('levels.json',STORE.read_bytes())
    status=json.loads(STORE.with_name('levels_status.json').read_bytes())
    publish('levels_status.json',json.dumps(dict(status,errors=[e[0] for e in status['errors']])).encode())
    print('levels',len(levels))

def save_exchange():
    new=json.loads((ROOT/'cache/exchange_obs.json').read_bytes())
    old=json.loads((ROOT/'data/exchange_obs.json').read_bytes())
    if not set(old)<=set(new):raise ValueError('incomplete tide or pump table')
    publish('exchange_obs.json',json.dumps(new,separators=(',',':')).encode())
    print('exchange',len(new))

def save_sediment():
    from sediment import stored
    table=stored()
    public_urls(table)
    publish('sediment.json',json.dumps(table,ensure_ascii=False).encode())
    print('sediment',sum(map(len,table.values())))

if __name__=='__main__':
    from fetch_water_points import update
    from fetch_levels import update_levels
    from fetch_exchange import update as update_exchange
    from sediment import update_sediment
    errors=[]
    for fetch,save in ((update,save_water),(update_levels,save_levels),(update_exchange,save_exchange),(update_sediment,save_sediment)):
        try:
            if '--from-cache' not in sys.argv:fetch()
        except Exception as exc:   # 取れた分は保存し、失敗として知らせる
            print('Fetch incomplete:',fetch.__name__,exc)
            errors.append(fetch.__name__)
        try:save()
        except Exception as exc:
            print('Previous baseline retained:',save.__name__,exc)
            errors.append(save.__name__)
    if errors:sys.exit(1)
