"""Refresh supplementary CSV data and re-embed the local explorer without rebuilding the geometry."""
from pathlib import Path
import sys,shutil
import json
from attach_water import attach
from fetch_water_points import update
from build_water_points import build_water_points

base = Path(__file__).resolve().parent
out = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else base.parent
failed=[]
if "--offline" not in sys.argv:
    from fetch_levels import update_levels
    from sediment import update_sediment
    from fetch_exchange import update as update_exchange
    from fetch_tracer import update_tracer
    for fetch in (update_tracer,update_levels,update,update_sediment,update_exchange):
        try:fetch()
        except Exception as exc:
            failed.append(fetch.__name__)
            print('WARNING',fetch.__name__,exc)
cached=base/"cache/parsed_seaside.json"
source=cached if cached.exists() and cached.stat().st_size>100000 else base/"data/parsed_seaside.json"
from compute_port_leakage import compute_all,OUT_JSON
OUT_JSON.parent.mkdir(exist_ok=True)
fresh=compute_all()
if not fresh['monthly']:raise ValueError("Missing port balance")
OUT_JSON.write_text(json.dumps(fresh,ensure_ascii=False,separators=(',',':')),encoding='utf8')
html=out/"water.html"
build_water_points(html,json.loads(source.read_bytes()))
viewer=out/"Fukushima-1F-3D.html"
if viewer.is_file():
    attach(viewer,html)
if (out/"Water-points.html").exists():shutil.copyfile(html,out/"Water-points.html")
from shore import patch_dashboard,build
build(html)
patch_dashboard(out)
if (base/'build_portal.py').exists() and (out/'exchange-review.md').exists():
    from build_portal import build as build_portal
    build_portal(out,failed)
print("Updated",html)
if failed:raise RuntimeError('Used cache for '+', '.join(failed))
