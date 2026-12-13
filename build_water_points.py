"""Build a self-contained water monitoring explorer. No network access required."""
from pathlib import Path
from fetch_water_points import read_cache
import json

BASE = Path(__file__).resolve().parent

def build_water_points(target, seaside):
    sources, series, *status = read_cache()
    from fetch_levels import merge
    merge(sources,series)
    sources.append("https://www.tepco.co.jp/nu/fukushima-np/handouts/2017/images1/handouts_170127_05-j.pdf#page=8")
    for name,rows in json.loads((BASE/"data/shaft_levels.json").read_bytes()).items():
        series["水位 O.P. 図読｜"+name]=[[d,len(sources)-1,v] for d,v in rows]
    sources.append("https://www.tepco.co.jp/decommission/data/analysis/")
    for site in seaside["stations"].values():
        for media, group in (("well", "護岸履歴"), ("drain", "排水路"), ("seawater", "港湾")):
            if media == "seawater" and site["group"] != "port":
                continue
            rows = site["media"].get(media, [])
            if rows:
                series[group+"｜"+site["label"]] = [
                    [d, len(sources)-1, cs, beta, sr, h, cs134]
                    for d, cs134, cs, beta, h, sr in rows]
    payload = json.dumps([sources,series],ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<",r"\u003c")
    html = (BASE/"water_points.html").read_text(encoding="utf8").replace("/*PAYLOAD*/",payload)
    info = "保存版"
    if status:
        m=status[0]
        info=f"{m['checked']} 取得分（対象データあり {m['loaded']} 原表、要確認 {m['issues']} 件）"
    html=html.replace("原表更新情報",info)
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp=target.with_suffix(".html.new")
    from theme import themed
    tmp.write_text(themed(html,'water'),encoding="utf8")
    tmp.replace(target)
    print("water series",len(series),sum(map(len,series.values())))

if __name__=="__main__":
    build_water_points(BASE/"docs/water.html",json.loads((BASE/"data/parsed_seaside.json").read_bytes()))
