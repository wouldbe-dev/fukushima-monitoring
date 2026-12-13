"""Build a complete GitHub Pages artifact using the same templates as local refresh."""
from pathlib import Path
import argparse,csv,gzip,json,shutil
from build_integrated_dashboard import build_integrated_html
from build_portal import build
from compute_port_leakage import OUT_JSON
ROOT=Path(__file__).resolve().parent
def verify(dest):
    rows={r['ym']:r for r in json.loads(OUT_JSON.read_bytes())['monthly'] if r['ym']>='2014-01'}
    with (dest/'exchange-monthly.csv').open(encoding='utf-8-sig',newline='') as f:
        table=list(csv.DictReader(f))
    assert len(table)==len(rows)*2
    for line in table:
        r=rows[line['z']]
        nuc=line['nu']
        v=r['vor'].get(nuc)
        if not v:
            assert not line['gross']
            continue
        gross=(v['min']+v['max'])/2
        assert abs(float(line['gross'])-gross)<1e-7
        sub=r.get('sub_h3') if nuc=='H-3' else 0
        d=r['drain'].get(nuc)
        if sub is None or not d:
            assert not line['gap']
        else:
            assert abs(float(line['gap'])-(gross-sub-(d['in_min']+d['in_max'])/2))<1e-7
    for name in ['index','water','shore','Integrated-dashboard','Fukushima-1F-3D']:
        text=(dest/(name+'.html')).read_text(encoding='utf8')
        assert text.count('id="commonUI"')==1 and 'noindex, nofollow' in text[:1800],name
        assert 'file:///' not in text and 'C:\\Users' not in text,name
    print('Verified',len(table),'monthly balances and 5 screens')
def main(dest):
    dest.mkdir(parents=True,exist_ok=True)
    (ROOT/'cache').mkdir(exist_ok=True)
    for p in (ROOT/'data/research').iterdir():
        if p.is_file():shutil.copyfile(p,dest/p.name)
    (dest/'Fukushima-1F-3D.html').write_bytes(gzip.decompress((ROOT/'data/viewer.html.gz').read_bytes()))
    build_integrated_html(dest/'Integrated-dashboard.html')
    warnings=ROOT/'cache/refresh-errors.txt'
    build(dest,warnings.read_text(encoding='utf8').splitlines() if warnings.exists() else [])
    verify(dest)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--out',type=Path,default=ROOT/'docs')
    main(ap.parse_args().out.resolve())
