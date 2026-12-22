# -*- coding: utf-8 -*-
"""
2015年前後で更新が止まっていたシートを、止まった時点からさかのぼって埋める（以後は通常の更新で追記）。

  浪江降水量             … 気象庁「過去の気象データ」浪江（日別降水量を週集計）
  地下水バイパス         … 東電「地下水バイパス一時貯留タンクの運用状況」月別カレンダー＋排水前分析結果PDF
  サブドレン・地下水ドレン … 東電「サブドレン等集水タンク・一時貯水タンクの運用状況」月別カレンダー＋分析結果PDF
  汚染水 / キュリオンとサリー … 東電「たまり水の貯蔵及び処理の状況について」週報PDF
  放出状況２             … 廃炉・汚染水・処理水対策チーム会合「1～4号機原子炉建屋からの追加的放出量評価結果」

どのシートも、データ最終行の直後に必要な行数を挿入してから書き込む
（下にある注記や別表は行ごと下へずれ、グラフ範囲も Excel が自動で広げる）。
"""
import datetime as dt
import re
from collections import defaultdict

import update_fukushima as U

BASE = U.BASE


# ---------------------------------------------------------------- 共通
def cached_html(url, keep):
    """keep=True のページ（確定済みの過去月など）は cache に保存して再利用"""
    U.CACHE.mkdir(exist_ok=True)
    p = U.CACHE / (re.sub(r"[^\w.\-]", "_", url.split("://", 1)[-1]) + ".html")
    if keep and p.exists():
        return p.read_text(encoding="utf-8")
    html = U.get(url)
    if html and keep:
        p.write_text(html, encoding="utf-8")
    return html


def months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def fy_final(fy):
    """fy年度の公開データが確定したとみなせるか（年度末分は年度が替わってから公表されるため、9月末までは取り直す）"""
    return dt.date.today() >= dt.date(fy + 1, 10, 1)


def last_row_with_date(ws, col, start=1):
    last = None
    for r in range(start, ws.max_row + 1):
        if isinstance(ws[f"{col}{r}"].value, dt.datetime):
            last = r
    return last


def fmt_val(tok):
    """分析値トークン → セル値（数値 / '< 0.64' / 'ND' / '－'）"""
    tok = U.nfkc(tok).strip()
    if tok in ("検出なし", "ND"):
        return "ND"
    if tok in ("-", "－", "―", "‐"):
        return "－"
    m = re.match(r"^ND\(([\d.Ee+\-]+)\)$", tok)
    if m:
        return "< " + _num_str(m.group(1))
    m = re.match(r"^<\s*([\d.,]+(?:E[+\-]?\d+)?)$", tok, re.I)
    if m:
        return "< " + _num_str(m.group(1))
    try:
        return float(tok.replace(",", ""))
    except ValueError:
        return tok


def _num_str(s):
    v = float(s.replace(",", ""))
    return f"{v:.2g}" if v < 1 else (f"{v:.2g}" if v < 10 else f"{v:.0f}")


VAL_RE = re.compile(r"<\s*[\d.]+(?:E[+\-]?\d+)?|ND\([\d.E+\-]+\)|[\d.,]+(?:E[+\-]?\d+)?|検出なし|[-－―]", re.I)


def values_in(s):
    return [m.group(0) for m in VAL_RE.finditer(U.nfkc(s).replace("E+", "E+").replace("E−", "E-"))]


# 解析済みPDFの結果だけを保存（PDF本体は解析後に削除してディスクを節約）
import json as _json
_PARSED = {}


def parsed_pdf(url, parser, kind):
    if kind not in _PARSED:
        f = U.CACHE / f"parsed_{kind}.json"
        _PARSED[kind] = _json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    store = _PARSED[kind]
    if url in store and store[url] is not None:
        return _restore(store[url])
    p = U.get_pdf(url)
    if not p:
        return None
    try:
        res = parser(p)
    except Exception:
        res = None
    if res is not None:
        store[url] = _jsonable(res)
        if len(store) % 25 == 0:
            save_parsed()
    try:
        p.unlink()
    except OSError:
        pass
    return res


def save_parsed():
    for kind, store in _PARSED.items():
        (U.CACHE / f"parsed_{kind}.json").write_text(_json.dumps(store, ensure_ascii=False), encoding="utf-8")


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, dt.date):
        return {"__d": o.isoformat()}
    return o


def _restore(o):
    if isinstance(o, dict):
        if set(o) == {"__d"}:
            return dt.date.fromisoformat(o["__d"])
        return {k: _restore(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_restore(v) for v in o]
    return o


# ---------------------------------------------------------------- 浪江降水量
SEC_RAIN = "浪江降水量"
JMA = "https://www.data.jma.go.jp/stats/etrn/view/daily_a1.php?prec_no=36&block_no=0295&year={y}&month={m}&day=&view=p1"


def jma_daily(y, m):
    today = dt.date.today()
    keep = (y, m) < (today.year, today.month)
    html = cached_html(JMA.format(y=y, m=m), keep)
    s = U.BeautifulSoup(html, "lxml")
    t = s.find("table", id="tablefix1")
    out = {}
    for tr in t.find_all("tr"):
        tds = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(tds) > 2 and tds[0].isdigit():
            v = re.sub(r"[)\]#\s]", "", tds[1])
            try:
                out[dt.date(y, m, int(tds[0]))] = float(v)
            except ValueError:
                if v in ("--",):  # 降水なし
                    out[dt.date(y, m, int(tds[0]))] = 0.0
    return out


def update_rain(plan):
    ws = plan.wb[SEC_RAIN]
    last = last_row_with_date(ws, "B")
    last_end = ws[f"B{last}"].value.date()
    yesterday = dt.date.today() - dt.timedelta(days=1)
    daily = {}
    for y, m in months(last_end, yesterday):
        daily.update(jma_daily(y, m))
    rows = []
    s = last_end + dt.timedelta(days=1)
    while s + dt.timedelta(days=6) <= yesterday:
        days = [s + dt.timedelta(days=i) for i in range(7)]
        vals = [daily.get(d) for d in days]
        total = round(sum(v for v in vals if v is not None), 1)
        rows.append((s, s + dt.timedelta(days=6), total, vals.count(None)))
        s += dt.timedelta(days=7)
    if not rows:
        plan.note(SEC_RAIN, "新しい週はありません。")
        return
    at = last + 1
    plan.insert_rows(SEC_RAIN, at, len(rows))
    for i, (a, b, tot, missing) in enumerate(rows):
        r = at + i
        plan.row(SEC_RAIN, r, "A", [
            a, b, tot,
            f"=(C{r-3}+C{r-2}+C{r-1}+C{r})/28",
            f"=SUM(C{r-51}:C{r})",
        ])
    miss = sum(1 for x in rows if x[3])
    plan.note(SEC_RAIN, f"{rows[0][0]:%Y/%m/%d}週 ～ {rows[-1][1]:%Y/%m/%d} の {len(rows)} 週を追加（{at}行目～）。"
                        + (f" 欠測日を含む週 {miss}" if miss else ""))
    plan.note(SEC_RAIN, "出典: 気象庁 過去の気象データ（浪江 日別降水量）")


# ---------------------------------------------------------------- 運用状況カレンダー（地下水バイパス／サブドレン）
def calendar_urls(kind, start, end):
    """(年, 月, URL) を古い順に。kind: 'bypass' or 'subdrain'"""
    today = dt.date.today()
    for y, m in months(start, end):
        if (y, m) == (today.year, today.month):
            url = BASE + f"/decommission/progress/watermanagement/{'groundwater_bypass' if kind == 'bypass' else 'subdrain'}/calendar/index-j.html"
        elif kind == "bypass" and (y, m) < (2018, 8):
            url = BASE + f"/nu/fukushima-np/info/baypass{y % 100:02d}{m:02d}-j.html"
        else:
            sub = "groundwater_bypass" if kind == "bypass" else "subdrain"
            url = BASE + f"/decommission/progress/watermanagement/{sub}/calendar/archive/{y}/{y}{m:02d}-j.html"
        yield y, m, url


def calendar_month(html):
    """カレンダーの見出し「YYYY年M月」→ (年, 月)。1つに決まらなければ None"""
    text = U.nfkc(U.BeautifulSoup(html, "lxml").get_text())
    found = {(int(a), int(b)) for a, b in re.findall(r"(20\d\d)年\s*(\d{1,2})月(?!\s*\d+日)", text)}
    return found.pop() if len(found) == 1 else None


def parse_calendar(html, y, m):
    """カレンダー → [(tank, date, kind, payload)] kind: 'discharge'(payload=m3) / 'analysis'(payload=url)"""
    s = U.BeautifulSoup(html, "lxml")
    events = []
    for tbl in s.find_all("table"):
        days, tank, in_temp = [], None, True
        for tr in tbl.find_all("tr"):
            cells = tr.find_all(["th", "td"])
            texts = [U.nfkc(c.get_text(strip=True)) for c in cells]
            if not days:
                ds = [int(t) for t in texts if t.isdigit()]
                if len(ds) >= 5:
                    days = ds
                continue
            i = 0
            # 先頭のタンク名・グループ名（rowspan付き）
            if cells and cells[0].name == "th" or (texts and re.match(r"^(グループ\s*\d|タンク\s*[A-Z0-9])", texts[0])):
                lab = texts[0]
                mm = re.match(r"^(?:グループ\s*(\d)|タンク\s*([A-Z]))", lab)
                tank = (f"Gr{mm.group(1)}" if mm.group(1) else mm.group(2)) if mm else None
                i = 1
            if i >= len(cells):
                continue
            task = texts[i]
            vals = cells[i + 1:]
            if len(vals) < len(days):
                continue
            vals = vals[-len(days):]
            for d, c in zip(days, vals):
                t = U.nfkc(c.get_text(" ", strip=True))
                if not tank:
                    continue
                if task == "排水":
                    for v in re.findall(r"([\d,]+)\s*t", t):
                        events.append((tank, dt.date(y, m, d), "discharge", int(v.replace(",", ""))))
                if c.find("a") and c.find("a").get("href", "").endswith(".pdf"):
                    for a in c.find_all("a"):
                        h = a.get("href")
                        if h.endswith(".pdf"):
                            events.append((tank, dt.date(y, m, d), "analysis", BASE + h if h.startswith("/") else h))
    return events


def parse_tank_pdf(path):
    """排水前分析結果PDF → {tank: {'sampled': date, 'volume': m3, 'tepco': {...}, 'third': {...}}}
    （様式が2種類ある: 旧=核種ごとの行 / 新=分析機関ごとの行）"""
    text = U.nfkc(U.pdf_text(path))
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    res = {}
    if "分析機関" in text:  # 新様式
        for i, l in enumerate(lines):
            mm = re.search(r"(?:^|\s)([A-Z]|Gr\s*\d)?\s*(\d{4}/\d{1,2}/\d{1,2})\s+\d{1,2}:\d{2}\s+([\d,]+)", l)
            if not mm:
                continue
            tank = mm.group(1)
            if not tank:
                for j in range(max(0, i - 2), i):
                    g = re.search(r"Gr\s*(\d)|グループ\s*(\d)", lines[j])
                    if g:
                        tank = f"Gr{g.group(1) or g.group(2)}"
            tank = (tank or "").replace(" ", "")
            tep = next((lines[j] for j in range(i - 1, max(-1, i - 4), -1) if lines[j].startswith("東京電力")), None)
            thd = next((lines[j] for j in range(i + 1, min(len(lines), i + 4))
                        if len(values_in(lines[j])) >= 4 and not lines[j].startswith(("運用", "告示", "WHO"))), None)
            keys = ["全β", "H-3", "Cs-134", "Cs-137", "その他γ"]

            def pick(line):
                if not line:
                    return {}
                v = values_in(re.sub(r"^\D*?(?=<|\d|検出なし)", "", line))
                return dict(zip(keys, [fmt_val(x) for x in v[:5]]))
            res[tank] = {"sampled": dt.datetime.strptime(mm.group(2), "%Y/%m/%d").date(),
                         "volume": int(mm.group(3).replace(",", "")),
                         "tepco": pick(tep), "third": pick(thd)}
        return res
    # 旧様式（核種ごとの行。タンクの表が2つ並び、末尾に集水タンクの表が付くことがある）
    body = re.split(r"集水タンクの分析結果|詳細分析結果", text)[0] if "一時貯水タンク" in text else text
    blines = [l.strip() for l in body.splitlines() if l.strip()]
    tanks = re.findall(r"一時貯水タンク\s*([A-Z])|Gr\s*(\d)|グループ\s*(\d)", body)
    dates = re.findall(r"(\d{4})年(\d{1,2})月(\d{1,2})日", " ".join(re.findall(r"採取日([^\n]*)", body)))
    vols = []
    for i, l in enumerate(blines):
        if l.startswith("貯水量"):
            for cand in (l[3:], blines[i + 1] if i + 1 < len(blines) else ""):
                if "m3" in cand or "ｍ" in cand:
                    continue
                vols += [int(x.replace(",", "")) for x in values_in(cand) if re.match(r"^[\d,]+$", x)]
    # 運用目標・告示濃度などの基準値（行末）の個数
    names = {"セシウム134": ("Cs-134", 3), "セシウム137": ("Cs-137", 3), "全アルファ": ("全α", 1),
             "全ベータ": ("全β", 2), "トリチウム": ("H-3", 3), "ストロンチウム90": ("Sr-90", 3)}
    nuc = defaultdict(list)
    for l in blines:
        for jp, (k, ntail) in names.items():
            if l.startswith(jp):
                v = values_in(l[len(jp):])
                nuc[k] += v[:max(0, len(v) - ntail)]
        if l.startswith("検出なし") or (l.startswith("その他") and "検出なし" in l):
            nuc["その他γ"] += [x for x in values_in(l) if x == "検出なし"]
    n_pairs = max(1, len(dates) // 2)
    labels = []
    for a, b, c in tanks:
        lab = a or (f"Gr{b or c}")
        if lab not in labels:
            labels.append(lab)
    for k in range(n_pairs):
        d = dates[2 * k] if len(dates) > 2 * k else None
        entry = {"sampled": dt.date(int(d[0]), int(d[1]), int(d[2])) if d else None,
                 "volume": vols[2 * k] if len(vols) > 2 * k else None,
                 "tepco": {}, "third": {}}
        for key, v in nuc.items():
            if len(v) >= 2 * (k + 1):
                entry["tepco"][key] = fmt_val(v[2 * k])
                entry["third"][key] = fmt_val(v[2 * k + 1])
        res[f"#{k}"] = entry
    res["_labels"] = labels
    return res


def resolve_analysis(pdfres, tank, linked_tanks):
    """PDF解析結果から該当タンクの分を選ぶ"""
    if tank in pdfres:
        return pdfres[tank]
    pairs = [k for k in pdfres if k.startswith("#")]
    if not pairs:
        return None
    if len(pairs) == 1:
        return pdfres[pairs[0]]
    order = sorted(set(linked_tanks))
    idx = order.index(tank) if tank in order else 0
    return pdfres[pairs[min(idx, len(pairs) - 1)]]


ORDER = ["Cs-134", "Cs-137", "その他γ", "全α", "全β", "H-3", "Sr-90"]  # I～O / P～V


def update_tank_sheet(plan, kind):
    sec = "地下水バイパス" if kind == "bypass" else "サブドレン・地下水ドレン"
    ws = plan.wb[sec]
    last = last_row_with_date(ws, "B")
    last_date = ws[f"B{last}"].value.date()
    today = dt.date.today()
    events = []
    start = last_date - dt.timedelta(days=40)  # 直前の分析結果も拾う
    lastmonth = today.replace(day=1) - dt.timedelta(days=1)
    missing, covered = [], set()
    for y, m, url in calendar_urls(kind, start, today):
        html = cached_html(url, (y, m) < (lastmonth.year, lastmonth.month))  # 前月分は月替わり後の追記があるので取り直す
        if not html:
            missing.append((y, m, url))
            continue
        # 月初めは「今月」のページがまだ前月のことがある。見出しの年月で読み、今日の月とは決めつけない
        ym = calendar_month(html)
        if ym is None or ym > (today.year, today.month):
            plan.note(sec, f"⚠ カレンダーの年月を確認できないため読み飛ばしました: {url}")
            continue
        covered.add(ym)
        events += parse_calendar(html, *ym)
    for y, m, url in missing:
        if (y, m) not in covered:
            plan.note(sec, f"⚠ カレンダーが見つかりません: {url}")
    dis = sorted({(d, t, v) for t, d, k, v in events if k == "discharge" and last_date < d <= today})
    ana = defaultdict(list)  # tank -> [(date, url)]
    links = defaultdict(set)  # url -> tanks
    for t, d, k, v in events:
        if k == "analysis":
            ana[t].append((d, v))
            links[v].add(t)
    for t in ana:
        ana[t].sort()
    if not dis:
        plan.note(sec, "新しい排水はありません。")
        return
    pdf_cache = {}
    rows, nores = [], 0
    for d, tank, vol in dis:
        cand = [u for (ad, u) in ana.get(tank, []) if ad <= d]
        info = None
        for u in reversed(cand[-3:]):  # 直近の分析結果（詳細分析で貯水量がないものは飛ばす）
            if u not in pdf_cache:
                pdf_cache[u] = parsed_pdf(u, parse_tank_pdf, "tank") or {}
            r = resolve_analysis(pdf_cache[u], tank, links[u])
            if r and (r.get("volume") or r["tepco"]):
                info = r
                break
        if not info:
            nores += 1
        rows.append((d, tank, vol, info))
    save_parsed()
    at = last + 1
    plan.insert_rows(sec, at, len(rows))
    for i, (d, tank, vol, info) in enumerate(rows):
        r = at + i
        tep = (info or {}).get("tepco", {})
        thd = (info or {}).get("third", {})
        vals = [d, vol, f"=D{r-1}+C{r}", tank, None,
                (info or {}).get("sampled"), tank if kind == "bypass" else f"=E{r}"]
        vals += [tep.get(k) for k in ORDER] + [thd.get(k) for k in ORDER]
        vals += [None, f"=B{r}", f"=(N{r}+U{r})/2*C{r}/1000" if isinstance(tep.get("H-3"), float) and isinstance(thd.get("H-3"), float)
                 else (f"=N{r}*C{r}/1000" if isinstance(tep.get("H-3"), float) else None),
                 f"=Z{r-1}+Y{r}/1000", None, f"=X{r}-X{r-1}", None, None, f"=IF(AB{r}=0,\"\",C{r}/AB{r})"]  # 同日に2回排水した日は空欄
        if kind == "subdrain":
            vals.append(f"=IFERROR(AVERAGE(AE{r-4}:AE{r}),\"\")")
        plan.row(sec, r, "B", vals)
    plan.note(sec, f"{rows[0][0]:%Y/%m/%d} ～ {rows[-1][0]:%Y/%m/%d} の排水 {len(rows)} 回を追加（{at}行目～）。"
                   + (f" ⚠ 分析結果を特定できなかった回: {nores}" if nores else ""))
    plan.note(sec, "全α・Sr-90 は詳細分析（月1回程度）のみのため空欄。H-3 が両機関とも数値の回だけトリチウム排出量を計算。")


def update_bypass(plan):
    update_tank_sheet(plan, "bypass")


def update_subdrain(plan):
    update_tank_sheet(plan, "subdrain")


# ---------------------------------------------------------------- 汚染水（週報） / キュリオンとサリー
SEC_WATER = "汚染水"
SEC_CS = "キュリオンとサリー"
CHG = r"(?:▲\s*[\d,]+|\+\s*[\d,]+|変化なし|-)"


def water_reports(since):
    """(公表日, 第N報, PDF URL) を古い順に。since 以前の公表分は除く"""
    out = []
    today = dt.date.today()
    for y in range(since.year, today.year + 1):
        if y <= 2018:
            html = cached_html(BASE + f"/press/release/{y}/index-j.html", y < today.year)
            for d, h, n in re.findall(r"<span>(\d{4})年(\d+)月(\d+)日</span></dt>\s*<dd>\s*<a href=\"([^\"]+)\"(?:(?!</a>).)*?たまり水(?:(?!</a>).)*?（第(\d+)報）"
                                      .replace(r"(\d{4})年(\d+)月(\d+)日", r"(\d{4}年\d+月\d+日)"), html or "", re.S):
                pub = dt.datetime.strptime(d, "%Y年%m月%d日").date()
                if pub <= since:
                    continue
                page = cached_html(BASE + h, True)
                pdfs = re.findall(r'href="([^"]+\.pdf)"', page or "")
                if pdfs:
                    out.append((pub, int(n), BASE + pdfs[0]))
        if y >= 2018:
            html = cached_html(BASE + f"/decommission/information/newsrelease/watermanagement/{y}-j.html", y < today.year)
            for h in re.findall(r'href="([^"]*watermanagement_(\d{8})-j\.pdf)"', html or ""):
                pub = dt.datetime.strptime(h[1], "%Y%m%d").date()
                if pub > since:
                    out.append((pub, None, BASE + h[0] if h[0].startswith("/") else h[0]))
    seen, res = set(), []
    for x in sorted(out):
        if x[2] not in seen:
            seen.add(x[2])
            res.append(x)
    return res


def _era_date(s):
    s = U.nfkc(s)
    m = re.search(r"H(\d+)\.(\d+)\.(\d+)", s)
    if m:
        return dt.date(1988 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"R(\d+)\.(\d+)\.(\d+)", s)
    if m:
        return dt.date(2018 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", s)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _n(s):
    return int(s.replace(",", "")) if s is not None else None


def _sample_date(s, ref):
    """'12/22採取' / '2019/11/12採取' → date（年がなければ ref から推定）"""
    m = re.search(r"(?:(\d{4})/)?(\d{1,2})/(\d{1,2})\s*採取", s)
    if not m:
        return None
    y = int(m.group(1)) if m.group(1) else ref.year
    d = dt.date(y, int(m.group(2)), int(m.group(3)))
    if not m.group(1) and d > ref:
        d = dt.date(y - 1, d.month, d.day)
    return d


def parse_water_section(sec):
    t = re.sub(r"[ \t]+", " ", sec)
    d = _era_date(re.search(r"【([^】]+)現在】", t).group(1))
    r = {"date": d}

    def f(pat, grp=1, conv=_n):
        m = re.search(pat, t)
        return conv(m.group(grp)) if m and m.group(grp) else None

    # 貯蔵量・容量は「残水量」セクションより前だけを対象にする（残水量表の 0/変化なし/0 誤マッチを防止）
    t_store = t.split("残水量")[0]

    def store(pat):  # 貯蔵量・容量
        m = re.search(pat + r"\s*(?:※[\d,]+)?\s+([\d,]+)(?:※[\d,]+)?\s+" + CHG + r"\s+([\d,]+|-)", t_store)
        if not m:
            return None, None
        cap = m.group(2)
        return _n(m.group(1)), (_n(cap) if cap != "-" else None)

    r["濃縮塩水"], r["cap濃縮塩水"] = store(r"(?<![\(（])濃縮塩水")
    r["淡水"], r["cap淡水"] = store(r"(?:(?<!2)RO処理水\(淡水\)|(?<![\(（\w])淡 ?水)")
    r["濃縮廃液"], r["cap濃縮廃液"] = store(r"濃縮廃液")
    r["処理水"], r["cap処理水"] = store(r"(?<![\w(])処 ?理 ?水(?! ?\()")
    r["Sr"], r["capSr"] = store(r"Sr処理水等")
    # 異常値ガード（訂正版PDF等でレイアウトが崩れ、2015年以降に処理水・容量が0と誤読された場合はNoneに戻して警告させる）
    if d >= dt.date(2015, 1, 1):
        if r["処理水"] == 0:
            r["処理水"] = None
        if r["cap処理水"] == 0:
            r["cap処理水"] = None
        if r["cap淡水"] is not None and r["cap淡水"] < 100:
            r["淡水"], r["cap淡水"] = None, None
    r["残水"] = f(r"濃縮塩水\s+約([\d,]+)")
    r["廃液供給T"] = f(r"廃液供給タンク\s+([\d,]+)")
    r["SPTB"] = f(r"SPT\(B\)\s+([\d,]+)")
    NOTE = r"(?:\s*※[\d,\s※]*?)?"
    for k in ("1号機", "2号機", "3号機", "4号機"):
        m = re.search(k + r"\s+約?([\d,]+)" + NOTE + r"\s+" + CHG + NOTE + r"(?:\s+(?:T\.P\.(-?[\d,]+)|-))?", t)
        r[k] = _n(m.group(1)) if m else None
        r["TP" + k] = _n(m.group(2)) if m and m.group(2) else None
        if r["TP" + k] is None:  # 水位が前の行に回り込む様式
            m2 = re.search(r"T\.P\.(-?[\d,]+)[^\n]*\n" + k + r"\s+約?", t)
            r["TP" + k] = _n(m2.group(1)) if m2 else None
    for k in ("プロセス主建屋", "高温焼却炉建屋"):
        m = re.search(k + r"\s+約?([\d,]+)" + NOTE + r"\s+" + CHG + NOTE + r"(?:\s+T\.P\.(-?[\d,]+))?", t)
        r[k] = _n(m.group(1)) if m else None
        r["TP" + k] = _n(m.group(2)) if m and m.group(2) else None
    r["注水RO"] = f(r"(?:②|(?<!\d)2)\s*(?:RO)?処理水\(淡水\)\s+([\d,]+)\s+" + CHG)  # NFKCで②→2
    r["累積処理水"] = f(r"累積処理水\s+([\d,]+)")
    m = re.search(r"約([\d,]+)\s+約([\d,]+)", t)  # Cs吸着装置等の週間・累積処理量
    r["Cs週"], r["Cs累積"] = (_n(m.group(1)), _n(m.group(2))) if m else (None, None)
    m = re.search(r"(?<!累積)処理量の内訳\s*[:：]\s*セシウム吸着装置\s*[\(（]?\s*([\d,]+)\s*m3", t)
    r["Kurion週"] = _n(m.group(1)) if m else None
    m = re.search(r"(?<!累積)処理量の内訳.*?第二セシウム吸着装置\s*[\(（]?\s*([\d,]+)\s*m3", t, re.S)
    r["SARRY週"] = _n(m.group(1)) if m else None
    m = re.search(r"累積処理量の内訳\s*[:：]\s*セシウム吸着装置\s*[\(（]?\s*([\d,]+)\s*m3", t)
    r["Kurion累積"] = _n(m.group(1)) if m else None
    m = re.search(r"累積処理量の内訳.*?第二セシウム吸着装置\s*[\(（]?\s*([\d,]+)\s*m3", t, re.S)
    r["SARRY累積"] = _n(m.group(1)) if m else None
    # 試料濃度（Cs-137）
    for k, pat in (("conc_PMB", r"プロセス主建屋\s+([\d.]+E[+\-]?\d+)\s*[\(（]([^)）]*)"),
                   ("conc_HTI", r"高温焼却炉建屋\s+([\d.]+E[+\-]?\d+)\s*[\(（]([^)）]*)"),
                   ("conc_Kurion", r"セシウム吸着装置出口\s+([\d.]+E[+\-]?\d+)\s*[\(（]([^)）]*)"),
                   ("conc_SARRY", r"第二セシウム吸着装置出口\s+([\d.]+E[+\-]?\d+)\s*[\(（]([^)）]*)")):
        m = re.search(("(?<!第二)(?<!第三)" if k == "conc_Kurion" else "") + pat, t)
        r[k] = (float(m.group(1)), _sample_date(m.group(2), d)) if m else None
    r["廃スラッジ"] = f(r"廃スラッジ\[m3\]\s+([\d,]+)")
    r["ベッセル計"] = f(r"使用済ベッセル\[本\]\s+([\d,]+)")
    r["v_Kurion"] = f(r"セシウム吸着装置使用済ベッセル\s*[\(（]?\s*([\d,]+)\s*本")
    r["v_SARRY"] = f(r"第二セシウム吸着装置使用済ベッセル\s*[\(（]?\s*([\d,]+)\s*本")
    r["v_容器"] = f(r"保管容器\s*[\(（]?\s*([\d,]+)\s*基")
    r["v_カラム"] = f(r"処理カラム\s*[\(（]?\s*([\d,]+)\s*塔")
    r["v_ベッセル"] = f(r"(?<!吸着装置)使用済ベッセル\s*[\(（]?\s*([\d,]+)\s*本(?!\S*吸着)")
    r["v_フィルタ"] = f(r"フィルタ類\s*[\(（]?\s*([\d,]+)\s*本")
    return r


def parse_water_pdf(path):
    # 添付資料（「…現在】」のページ）だけを pdfplumber で読む（全ページだと非常に遅い）
    doc = U.pymupdf.open(path)
    pages = [i for i, pg in enumerate(doc) if "現在】" in U.nfkc(pg.get_text())]
    doc.close()
    with U.pdfplumber.open(path) as pdf:
        text = U.nfkc("\n".join((pdf.pages[i].extract_text() or "") for i in (pages or range(len(pdf.pages)))))
    heads = [m.start() for m in re.finditer(r"高レベル滞留水の貯蔵及び処理の状況\s*【[^】]*(?:現在|想定)】", text)]
    out = []
    for i, s in enumerate(heads):
        sec = text[s: heads[i + 1] if i + 1 < len(heads) else len(text)]
        if "現在】" not in sec[:80]:
            continue
        try:
            out.append(parse_water_section(sec))
        except Exception:
            pass
    return out


def update_water(plan):
    ws = plan.wb[SEC_WATER]
    last = last_row_with_date(ws, "B", 6)
    last_date = ws[f"B{last}"].value.date()
    reps = water_reports(last_date)
    recs, seen = [], set()
    for pub, no, url in reps:
        res = parsed_pdf(url, parse_water_pdf, "water")
        if res is None:
            plan.note(SEC_WATER, f"⚠ PDFを取得・解析できません: {url}")
            continue
        for r in res:
            if r["date"] and r["date"] > last_date and r["date"] not in seen:
                seen.add(r["date"])
                r["src"] = f"{pub.month}/{pub.day}_第{no}報" if no else f"{pub:%Y/%m/%d}公表"
                r["url"] = url
                recs.append(r)
    save_parsed()
    recs.sort(key=lambda r: r["date"])
    if not recs:
        plan.note(SEC_WATER, "新しい報告はありません。")
        return []
    at = last + 1
    plan.insert_rows(SEC_WATER, at, len(recs))
    # 既存シート最終行付近から各試料の直近採取日を引き継ぐ（初回週の重複記入を防止）
    prev_conc = {}
    conc_cols = (("conc_PMB", "BZ"), ("conc_HTI", "CA"), ("conc_Kurion", "CB"), ("conc_SARRY", "CC"))
    for pr in range(last, max(5, last - 80), -1):
        by_v = ws[f"BY{pr}"].value
        if isinstance(by_v, dt.datetime):
            by_d = by_v.date()
        elif isinstance(by_v, dt.date):
            by_d = by_v
        else:
            continue
        for key, col in conc_cols:
            if key not in prev_conc and ws[f"{col}{pr}"].value not in (None, ""):
                prev_conc[key] = by_d
        if len(prev_conc) == len(conc_cols):
            break
    for i, x in enumerate(recs):
        r = at + i
        g = x.get
        v = {
            "B": x["date"], "C": g("濃縮塩水"), "D": f"=C{r}-C{r-1}", "E": g("淡水"), "F": g("濃縮廃液"),
            "G": g("処理水"), "H": g("Sr"), "I": g("残水"),
            "J": g("cap濃縮塩水") or "-", "K": g("cap淡水"), "L": g("cap濃縮廃液"), "M": g("cap処理水"), "N": g("capSr"),
            "O": f"=IF(ISNUMBER(J{r}),J{r}-C{r},\"-\")", "P": f"=K{r}-E{r}", "Q": f"=L{r}-F{r}",
            "R": f"=M{r}-G{r}", "S": f"=N{r}-H{r}", "T": x["src"],
            "V": g("廃液供給T"), "W": g("SPTB"),
            "Y": g("1号機"), "Z": g("2号機"), "AA": g("3号機"), "AB": g("4号機"),
            "AC": g("プロセス主建屋"), "AD": g("高温焼却炉建屋"), "AE": f"=SUM(Y{r}:AD{r})",
            "AG": f"=C{r}+E{r}+F{r}+G{r}+H{r}+I{r}+V{r}+W{r}", "AH": f"=AG{r}-E{r}-G{r}-H{r}",
            "AJ": f"=AG{r}+AE{r}", "AK": f"=AJ{r}-AJ{r-1}", "AL": f"=(AJ{r}-AJ{r-4})/28",
            "AM": f"=(AJ{r}-AJ{r-52})/364",
            "AV": g("TP1号機"), "AW": g("TP2号機"), "AX": g("TP3号機"), "AY": g("TP4号機"),
            "AZ": g("TPプロセス主建屋"), "BA": g("TP高温焼却炉建屋"),
            "BD": g("注水RO"), "BE": g("累積処理水"), "BF": f"=(BC{r}+BD{r})/7",
            "BH": g("Cs週"), "BI": g("Cs累積"), "BJ": f"=BH{r}/7",
            "BL": g("Kurion週"), "BM": g("Kurion累積"), "BN": g("SARRY週"), "BO": g("SARRY累積"),
            "BQ": f"=BR{r}-BR{r-1}", "BR": f"=G{r}", "BS": f"=BQ{r}/7",
            "BU": f"=BV{r}-BV{r-1}", "BV": f"=H{r}", "BW": f"=BU{r}/7",
            "CF": g("廃スラッジ"), "CH": g("v_Kurion"), "CI": g("v_SARRY"), "CJ": g("v_容器"),
            "CK": g("v_カラム"), "CL": g("v_ベッセル"), "CN": g("v_フィルタ"), "CO": g("ベッセル計"),
            "CP": f"=B{r}",
        }
        # 試料濃度は採取日が変わった週だけ記入（シートの従来の書き方）
        for key, col in (("conc_PMB", "BZ"), ("conc_HTI", "CA"), ("conc_Kurion", "CB"), ("conc_SARRY", "CC")):
            c = g(key)
            if c and c[1] and prev_conc.get(key) != c[1]:
                v[col] = c[0]
                v.setdefault("BY", c[1])
                prev_conc[key] = c[1]
        from openpyxl.utils import column_index_from_string as ci, get_column_letter as gl
        cols = sorted(v, key=ci)
        lo, hi = ci(cols[0]), ci(cols[-1])
        plan.row(SEC_WATER, r, gl(lo), [v.get(gl(c)) for c in range(lo, hi + 1)])
    miss = [x["date"] for x in recs if x.get("処理水") is None or x.get("1号機") is None]
    plan.note(SEC_WATER, f"{recs[0]['date']:%Y/%m/%d} ～ {recs[-1]['date']:%Y/%m/%d} の {len(recs)} 週を追加（{at}行目～）。"
                         + (f" ⚠ 主要項目を読み取れなかった週: {len(miss)}" if miss else ""))
    plan.note(SEC_WATER, "建屋水位はT.P.のみ（O.P.表記は2016年以降なし）。処理水は溶接タンク貯蔵分（サンプル水・再利用分は含まない）。"
                         "第三セシウム吸着装置の処理量は除染装置処理量(BH/BI)の合計には含まれるが、内訳列はない。")
    return recs


def _cs_section_last_rows(ws):
    """キュリオンとサリーの上段（プロセス主建屋）・下段（高温焼却炉建屋）の最終データ行を動的に検出"""
    bot_head = None
    for r in range(6, ws.max_row + 1):
        c_val = str(ws[f"C{r}"].value or "")
        b_val = str(ws[f"B{r}"].value or "")
        if "高温焼却炉建屋" in c_val or (r > 6 and "採取日" in b_val):
            bot_head = r
            break
    if bot_head is None:
        return None, None
    top_rows = [r for r in range(6, bot_head) if isinstance(ws[f"B{r}"].value, (dt.datetime, dt.date))]
    bot_rows = [r for r in range(bot_head + 1, ws.max_row + 1) if isinstance(ws[f"B{r}"].value, (dt.datetime, dt.date))]
    if not top_rows or not bot_rows:
        return None, None
    return max(top_rows), max(bot_rows)


def update_cs(plan, recs):
    """キュリオンとサリー: 上段=プロセス主建屋／セシウム吸着装置出口、下段=高温焼却炉建屋／第二セシウム吸着装置出口"""
    if not recs:
        return
    ws = plan.wb[SEC_CS]
    blocks = []  # (最終行, 列キー)
    top_last, bot_last = _cs_section_last_rows(ws)
    if top_last is None or bot_last is None:
        plan.note(SEC_CS, "⚠ 上段・下段の境界（高温焼却炉建屋／採取日見出し）を検出できなかったため更新をスキップしました。")
        return
    for last, k1, k2 in ((bot_last, "conc_HTI", "conc_SARRY"), (top_last, "conc_PMB", "conc_Kurion")):
        v_last = ws[f"B{last}"].value
        last_d = v_last.date() if isinstance(v_last, dt.datetime) else v_last
        samples = {}
        for x in recs:
            for k, col in ((k1, "C"), (k2, "D")):
                c = x.get(k)
                if c and c[1] and c[1] > last_d:
                    samples.setdefault(c[1], {})[col] = c[0]
        rows = sorted(samples.items())
        if not rows:
            continue
        plan.insert_rows(SEC_CS, last + 1, len(rows))
        for i, (d, cv) in enumerate(rows):
            plan.row(SEC_CS, last + 1 + i, "B", [d, cv.get("C"), cv.get("D")])
        blocks.append(f"{'下段(高温焼却炉建屋/サリー)' if k1 == 'conc_HTI' else '上段(プロセス主建屋/キュリオン)'}"
                      f" {rows[0][0]:%Y/%m/%d}～{rows[-1][0]:%Y/%m/%d} の {len(rows)} 件")
    plan.note(SEC_CS, "追加: " + "、".join(blocks) if blocks else "新しい採取結果はありません。")
    plan.note(SEC_CS, "出典は汚染水シートと同じ週報。セシウム吸着装置（キュリオン）は2019/3以降採取なし。")


# ---------------------------------------------------------------- 放出状況２（1～4号機原子炉建屋からの追加的放出量）
SEC_AIR = "放出状況２"
RM = BASE + "/decommission/information/committee/roadmap_progress/{y}-j.html"


def air_month_rows(ws):
    """{(年, 月): 行}（A列=1月の行に年、B列='N月'）"""
    out, year = {}, None
    for r in range(14, ws.max_row + 1):
        a, b = ws[f"A{r}"].value, ws[f"B{r}"].value
        if isinstance(a, (int, float)) and 2000 < a < 2100:
            year = int(a)
        m = re.match(r"^(\d{1,2})月$", str(b or "").strip())
        if m and year:
            mo = int(m.group(1))
            out[(year, mo)] = r
    return out


def parse_air_pdf(path):
    """各号機合計(Cs-134+Cs-137) [Bq/時] → {1: v, 2: v, 3: v, 4: v}"""
    doc = U.pymupdf.open(path)
    res = {}
    for pg in doc:
        words = [(w[0], w[1], U.nfkc(w[4])) for w in pg.get_text("words")]
        for x, y, t in words:
            m = re.match(r"^([1-4])号機合計", t)
            if not m:
                continue
            cands = [(abs(wx - x - 27) + (wy - y), wt) for wx, wy, wt in words
                     if 5 < wy - y < 40 and abs(wx - x) < 60 and re.match(r"^<?\d\.\dE[+\-]\d\d$", wt)]
            if cands:
                res[int(m.group(1))] = float(min(cands)[1].lstrip("<"))
        if len(res) == 4:  # 最初の別紙ページで確定（後ろの「解説」ページは例示なので読まない）
            break
        res = {}
    return res


def update_air(plan):
    ws = plan.wb[SEC_AIR]
    rows = air_month_rows(ws)
    filled = [k for k, r in rows.items() if isinstance(ws[f"E{r}"].value, (int, float))]
    last = max(filled)
    today = dt.date.today()
    pdfs = {}
    for y in range(last[0], today.year + 1):
        html = cached_html(RM.format(y=y), False)
        for h, label in re.findall(r'href="([^"]+\.pdf)"[^>]*>([^<]*追加的放出量[^<]*)<', html or ""):
            m = re.search(r"(?:(\d{4})年)?(\d{1,2})月", U.nfkc(label))
            if not m:
                continue
            mo = int(m.group(2))
            mtg = re.search(r"/d(\d{2})(\d{2})\d{2}_", h)  # 会議日（年月）から評価年を推定
            yy = int(m.group(1)) if m.group(1) else (2000 + int(mtg.group(1)) - (1 if mo > int(mtg.group(2)) else 0))
            if (yy, mo) > last:
                pdfs[(yy, mo)] = BASE + h if h.startswith("/") else h
    if not pdfs:
        plan.note(SEC_AIR, f"新しい評価結果はありません（シートは {last[0]}年{last[1]}月分まで）。")
        return
    tail = max(rows.values())
    for (yy, mo), url in sorted(pdfs.items()):
        p = U.get_pdf(url)
        v = parse_air_pdf(p) if p else {}
        if len(v) < 4:
            plan.note(SEC_AIR, f"⚠ {yy}年{mo}月分の号機別合計を読み取れませんでした: {url}")
            continue
        r = rows.get((yy, mo))
        if r is None:
            tail += 1
            r = tail
            occupied = any(ws.cell(r, c).value not in (None, "") and not str(ws.cell(r, c).value).startswith("=")
                           for c in range(1, 32))
            if occupied:
                plan.insert_rows(SEC_AIR, r, 1)
            vals = [yy if mo == 1 else None, f"{mo}月", None, None]
        else:
            vals = [ws[f"A{r}"].value, ws[f"B{r}"].value, None, None]
        n_prev = ws[f"N{r-1}"].value if isinstance(ws[f"N{r-1}"].value, (int, float)) else 10000000
        vals += [v[1] / 1e8, v[2] / 1e8, v[3] / 1e8, v[4] / 1e8,
                 f"=E{r}*100000000", f"=F{r}*100000000", f"=G{r}*100000000", f"=H{r}*100000000",
                 f"=(E{r}+F{r}+G{r}+H{r})*100000000", n_prev]
        plan.row(SEC_AIR, r, "A", vals)
        plan.note(SEC_AIR, f"{yy}年{mo}月分（{r}行目）: 1号機 {v[1]:.1e} / 2号機 {v[2]:.1e} / 3号機 {v[3]:.1e} / 4号機 {v[4]:.1e} Bq/時")


# ---------------------------------------------------------------- 燃料体数（使用済燃料等の保管状況）
SEC_FUEL = "燃料体数"


def latest_fuel_pdf():
    today = dt.date.today()
    for y in (today.year, today.year - 1):
        html = cached_html(RM.format(y=y), False)
        L = re.findall(r'href="([^"]+/d(\d{6})_\d+-j\.pdf)"[^>]*>\s*使用済燃料等の保管状況', html or "")
        if L:
            h, ymd = max(L, key=lambda x: x[1])
            return dt.datetime.strptime("20" + ymd, "%Y%m%d").date(), BASE + h
    return None, None


def parse_fuel_pdf(path):
    t = U.nfkc(U.pdf_text(path))
    out = {}
    for k in range(1, 7):
        m = re.search(rf"(?m)^{k}号機\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)※?\s+([\d,]+)\s+([\d.]+)%", t)
        if m:
            out[k] = {"pool_new": _n(m.group(1)), "pool_used": _n(m.group(2)), "store_new": _n(m.group(3)),
                      "total": _n(m.group(4)), "rate": float(m.group(5))}
    m = re.search(r"共用プール\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d.]+)%\s+([\d,]+)", t)
    if m:
        out["common"] = {"new": _n(m.group(1)), "used": _n(m.group(2)), "total": _n(m.group(3)), "cap": _n(m.group(5))}
    m = re.search(r"キャスク基数\s*(\d+)\s*[(（]容量[:：]\s*(\d+)基[)）]\s*\n?\s*([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d.]+)%", t)
    if m:
        out["cask"] = {"casks": int(m.group(1)), "cask_cap": int(m.group(2)), "used": _n(m.group(4)),
                       "total": _n(m.group(5))}
    return out


def update_fuel(plan):
    ws = plan.wb[SEC_FUEL]
    starts = [r for r in range(1, ws.max_row + 1) if re.match(r"^\d{4}/\d+/\d+現在", str(ws[f"A{r}"].value or ""))]
    s0 = starts[-1]
    last_d = dt.datetime.strptime(str(ws[f"A{s0}"].value).replace("現在", ""), "%Y/%m/%d").date()
    end = ws.max_row
    d, url = latest_fuel_pdf()
    if not d or d <= last_d:
        plan.note(SEC_FUEL, f"新しい資料はありません（最終ブロック {last_d:%Y/%m/%d}）。")
        return
    p = U.get_pdf(url)
    v = parse_fuel_pdf(p) if p else {}
    if len(v) < 7:
        plan.note(SEC_FUEL, f"⚠ 表を読み取れませんでした: {url}")
        return
    ns = end + 3
    plan.ops.append({"sheet": SEC_FUEL, "type": "copy_rows", "src": f"{s0}:{end}", "dest": ns})
    off = ns - s0
    plan.row(SEC_FUEL, ns, "A", [f"{d:%Y/%#m/%#d}現在" if hasattr(d, "strftime") else str(d)])
    names = {"１号機": 1, "２号機": 2, "３号機": 3, "４号機": 4, "５号機": 5, "６号機": 6}
    for r in range(s0, end + 1):
        lab = U.nfkc(str(ws[f"C{r}"].value or ""))
        R = r + off
        if re.match(r"^[*＊]\d", lab):
            plan.row(SEC_FUEL, R, "C", [None])
            continue
        k = next((n for name, n in names.items() if lab.startswith(U.nfkc(name))), None)
        if k:
            x = v[k]
            # F=合計, H=使用済燃料, I=破損燃料(資料になし), J=プール内新燃料, K=新燃料貯蔵庫, L/M=移動数(資料になし)
            plan.row(SEC_FUEL, R, "F", [f"=H{R}+J{R}+K{R}", f"=F{R}/E{R}", x["pool_used"], None, x["pool_new"],
                                        x["store_new"], None, None])
        elif lab.startswith("共用プール"):
            x = v["common"]
            plan.row(SEC_FUEL, R, "E", [x["cap"], f"=H{R}+J{R}", f"=F{R}/E{R}", x["used"], None, x["new"], None, None, None])
        elif lab.startswith("乾式キャスク"):
            x = v["cask"]
            plan.row(SEC_FUEL, R, "E", [f"キャスク{x['cask_cap']}基分", x["total"], x["casks"] / x["cask_cap"],
                                        x["used"], None, None, None, None, None])
    plan.row(SEC_FUEL, end + off - 5, "C", [f"*1：{d:%Y年%#m月%#d日} 廃炉・汚染水・処理水対策チーム会合資料「使用済燃料等の保管状況」より"])
    plan.row(SEC_FUEL, end + off - 4, "C", ["*2：破損燃料・移動数は同資料に記載がないため空欄。乾式キャスクの％はキャスク基数の使用率"])
    plan.note(SEC_FUEL, f"{d:%Y/%m/%d} 時点の表を {ns} 行目から追加（直前の {last_d:%Y/%m/%d} の表の書式をコピー）。出典: {url}")


# ---------------------------------------------------------------- 排水路（新しいシート）
SEC_DRAIN = "排水路"
DRAIN_IDX = BASE + "/decommission/data/daily_analysis/drainage_channel/{}-j.html"
DRAIN_OLDPDF = BASE + "/nu/fukushima-np/f1/smp/{y}/{f}/drainage_{d:%y%m%d}-j.pdf"
DRAIN_NEWPDF = BASE + "/decommission/data/analysis/pdf_csv/{y}/{q}q/drainage_{d:%y%m%d}-j.pdf"
DRAINS = ["K排水路", "A排水路", "物揚場排水路", "C排水路", "BC排水路", "D排水路", "5・6号機排水路"]
NUCS = ["Cs-134", "Cs-137", "全β", "H-3"]
NUC_ALIAS = {"Cs-134": ["Cs-134"], "Cs-137": ["Cs-137"],
             "全β": ["全β放射能", "全β", "total-β(全β線)"],
             "H-3": ["H-3", "H-3(トリチウム）", "3H(トリチウム）"]}
DR_ROW0 = 6            # 日次表のデータ開始行
DR_MCOL = 2 + len(DRAINS) * len(NUCS) + 1   # 月平均表の開始列（日次表の右に1列空ける）
DR_MAXROW = 20000      # 月平均の AVERAGEIFS が参照する最終行


def _col(n):
    from openpyxl.utils import get_column_letter
    return get_column_letter(n)


def drain_of(name):
    """試料名称 → 排水路名（排水口・自動採水器の定点だけ。調査・土嚢などは除外）"""
    n = re.sub(r"\s", "", U.nfkc(name))
    if re.search(r"調査|ゼオライト|ろ液|ろ過|土砂|サブドレン|汲み上げ|測定地点|上流|中流|開口部|枝排水路|敷地北側|ヤード", n):
        return None
    if re.search(r"5・6号機排水路|5,6号機排水路", n):
        return "5・6号機排水路"
    if re.search(r"BC排水路(排水口|$)", n):
        return "BC排水路"
    if re.search(r"D排水路(排水口|$)", n):
        return "D排水路"
    if re.search(r"物揚場排水(路排水)?口|物揚場排水路$", n):
        return "物揚場排水路"
    for k in "KAC":
        if re.search(rf"(?<![A-Z]){k}排水路(排水口|-*自動採水器|$|35m盤)", n):
            return f"{k}排水路"
    return None


def _drain_val(tok):
    """'<4.091' '＜6.4' '1.001E+01' 'ND(0.80)' '12' → セル値"""
    t = U.nfkc(tok).strip()
    if t in ("", "-", "－", "分析中", "解析中", "欠測"):
        return None
    m = re.match(r"^(?:<|ND\()\s*([\d.]+(?:E[+\-]?\d+)?)\)?$", t, re.I)
    if m:
        return "< " + _num_str(m.group(1))
    try:
        v = float(t.replace(",", ""))
    except ValueError:
        return None
    return float(f"{v:.3g}")


def drain_sample_kind(plan, name):
    """排水路CSVの1行の扱い: 'routine'（定例の採水） / 'survey'（調査目的の採水） / None（使わない）"""
    t = re.sub(r"\s", "", U.nfkc(plan) + "|" + U.nfkc(name))
    if re.search(r"フィルタ|ろ液|PSF", t):      # ろ過後の一部だけの値・モニタ比較用の採水
        return None
    return "survey" if "排水路水水質調査" in t else "routine"


def _agree(a, b):
    """丸めの違い（週次資料は有効2桁）を除いて同じ値か"""
    fa, fb = str(a).replace(" ", ""), str(b).replace(" ", "")
    if fa.startswith("<") != fb.startswith("<"):
        return False
    x, y = float(fa.lstrip("<")), float(fb.lstrip("<"))
    return abs(x - y) <= max(0.06 * max(x, y), 0.0501 if max(x, y) < 1 else 0)


def drain_weekly():
    """週次の確定値（fetch_drain_flow.py の結果） → {(date, drain): {nuc: val}}"""
    best = {}
    for p in (U.CACHE / "parsed_drain_flow.json", U.CACHE.parent / "data" / "parsed_drain_flow.json"):
        try:
            obj = _json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if obj.get("updated_at", "") > best.get("updated_at", ""):
            best = obj
    out = {}
    for drain, days in best.get("records", {}).items():
        for d, r in days.items():
            rec = {n: r[i] for i, n in ((1, "Cs-134"), (2, "Cs-137"), (3, "全β"), (4, "H-3")) if r[i] is not None}
            if rec:
                out[dt.date.fromisoformat(d), drain] = {
                    n: "< " + v.lstrip("< ") if isinstance(v, str) else v for n, v in rec.items()}
    return out


def pick_drain(samples, weekly=None):
    """同じ日・同じ排水路の採水 [(kind, 計画名, 時刻, {nuc: val})] から代表値を選ぶ。

    定例が1つならその値。複数あって値が違うときは、週次の確定値と一致するもの、
    無ければ確定値そのもの、確定値も無ければ定例計画の最も早い採水を採る。
    → (定例の値, 調査だけの値)
    """
    def order(s):
        m = re.match(r"(\d{1,2}):(\d{2})", U.nfkc(s[2]))
        return ("水質汚濁" in U.nfkc(s[1]), int(m[1]) * 60 + int(m[2]) if m else 9999)
    weekly, res = weekly or {}, {"routine": {}, "survey": {}}
    for kind in res:
        group = sorted((s for s in samples if s[0] == kind), key=order)
        for nuc in NUCS:
            c = [s[3][nuc] for s in group if s[3].get(nuc) is not None]
            if not c:
                continue
            v = c[0]
            if kind == "routine" and nuc in weekly and any(x != v for x in c):
                v = next((x for x in c if _agree(x, weekly[nuc])), weekly[nuc])
            res[kind][nuc] = v
    return res["routine"], res["survey"]


def _csv_date(s):
    m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})", s.strip())
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


# 東電CSVの桁違いを、同じ試料を載せた公表PDFの値に直す: (日, 排水路, 核種) -> (CSVの値, PDFの値)
DRAIN_CSV_FIXES = {
    # https://www.tepco.co.jp/nu/fukushima-np/f1/smp/2015/images/drainage_150508-j.pdf 2ページ（CSVは 1.75E+04）
    ("2015-04-23", "A排水路", "全β"): (17500.0, 17.0),
}


def fix_drain_value(day, drain, nuc, v):
    wrong, right = DRAIN_CSV_FIXES.get((str(day), drain, nuc), (None, None))
    return right if wrong is not None and v == wrong else v


def drain_csv_records(since):
    """東電「IX．排水路・河川」の年度別CSV → {(date, drain): {nuc: val}}（定例の採水。調査だけの日は調査の値）"""
    import csv
    import io
    today = dt.date.today()
    fy_now = today.year if today.month >= 4 else today.year - 1
    pages = [(fy, fy_final(fy)) for fy in range(max(2015, since.year - 1), fy_now)] + [("index", False)]
    urls = []
    for fy, past in pages:
        html = cached_html(DRAIN_IDX.format(fy), past)
        if not html:
            continue
        for h in re.findall(r'href="([^"]+\.csv)"', html):
            urls.append((BASE + h if h.startswith("/") else h, past))
    recs = {}
    seen = set()
    for url, past in urls:
        if url in seen:
            continue
        seen.add(url)
        p = U.CACHE / (re.sub(r"[^\w.\-]", "_", url.split("://", 1)[-1]))
        if past and p.exists():
            raw = p.read_bytes()
        else:
            raw = U.get(url, binary=True)
            if raw is None:
                continue
            if past:
                p.write_bytes(raw)
        for enc in ("cp932", "utf-8-sig"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                text = raw.decode("cp932", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        if not rows or "試料名称" not in rows[0]:
            continue
        h = rows[0]
        iname, idate = h.index("試料名称"), h.index("試料採取日")
        itime = h.index("試料採取時間") if "試料採取時間" in h else None
        iplan = h.index("分析計画名称") if "分析計画名称" in h else None
        cols = {nuc: [h.index(a + "_結果") for a in al if a + "_結果" in h] for nuc, al in NUC_ALIAS.items()}
        for r in rows[1:]:
            if len(r) <= idate:
                continue
            drain = drain_of(r[iname])
            d = _csv_date(r[idate])
            if not drain or not d or d < since:
                continue
            plan_name = r[iplan] if iplan is not None else ""
            kind = drain_sample_kind(plan_name, r[iname])
            if not kind:
                continue
            vals = {}
            for nuc, idxs in cols.items():
                for i in idxs:
                    if i < len(r):
                        v = _drain_val(r[i])
                        if v is not None:
                            vals[nuc] = fix_drain_value(d, drain, nuc, v)
                            break
            if not vals:
                continue
            tm = r[itime] if itime is not None and itime < len(r) else ""
            recs.setdefault((d, drain), []).append((kind, plan_name, tm, vals))
    weekly = drain_weekly()
    out = {}
    for key, samples in recs.items():
        routine, survey = pick_drain(samples, weekly.get(key))
        out[key] = {**survey, **routine}
    return out


def parse_drain_pdf(path, pub):
    """2017/2～2018/8 の「構内排水路分析結果」PDF → [(date, drain, {nuc: val})]"""
    out = []
    with pdfplumber_open(path) as pdf:
        for pg in pdf.pages:
            lines = [U.nfkc(l).strip() for l in (pg.extract_text() or "").splitlines()]
            for i, l in enumerate(lines):
                if not l.startswith("採取日"):
                    continue
                ds = re.findall(r"(\d{1,2})月(\d{1,2})日", l)
                if not ds or i == 0:
                    continue
                head = lines[i - 1]
                drains = []
                for m in re.finditer(r"5,6号機排水路|[A-Z]+排水路(?:排水口)?(?:\s*35m盤)?|物揚場排水(?:路|口)", head):
                    dname = drain_of(m.group(0))
                    if dname:
                        drains.append(dname)
                if not drains or len(ds) % len(drains):
                    continue
                per = len(ds) // len(drains)
                dates = []
                for mo, da in ds:
                    y = pub.year if int(mo) <= pub.month else pub.year - 1
                    dates.append(dt.date(y, int(mo), int(da)))
                vals = {}
                for l2 in lines[i + 1:i + 12]:
                    if l2.startswith("採取日") or l2.startswith("＊") or l2.startswith("*"):
                        break
                    for nuc in NUCS:
                        if l2.startswith(nuc):
                            l2 = re.sub(r"(?<=[\d.)])[※*]\d*", "", l2)   # 「10※」→「10」。単独の「※1」は値なし
                            toks = re.findall(r"ND\([\d.]+\)|分析中|解析中|[※*]\s*\d*|[\d.]+(?:E[+\-]?\d+)?|[-－−]", l2[len(nuc):].split(")", 1)[-1] if "年)" in l2 else l2[len(nuc):])
                            if len(toks) == len(dates):
                                vals[nuc] = toks
                for j, d in enumerate(dates):
                    rec = {nuc: _drain_val(v[j]) for nuc, v in vals.items()}
                    rec = {k: v for k, v in rec.items() if v is not None}
                    if rec:
                        out.append((d, drains[j // per], rec))
    return out


def pdfplumber_open(path):
    import pdfplumber
    return pdfplumber.open(path)


def _footnote_only(rec):
    """注記番号（※1 採取中止 など）を濃度と読み違えた旧キャッシュの行（全核種が同じ 1・2・3）"""
    v = list(rec.values())
    return len(v) >= 2 and len(set(map(str, v))) == 1 and v[0] in (1.0, 2.0, 3.0)


def drain_pdf_records(start=dt.date(2017, 1, 25), end=dt.date(2019, 11, 15)):
    """日次PDFの時代（CSVが無い期間: 2017/1～2019/11）をまとめて取得。結果は cache/drain_pdf_all.json に保存"""
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    import tempfile
    import time
    import requests as _req

    f = U.CACHE / "drain_pdf_all.json"
    recs = {}
    if f.exists():
        data = _json.loads(f.read_text(encoding="utf-8"))
        recs = {(dt.date.fromisoformat(d), k): v for d, k, v in data if not _footnote_only(v)}
        max_d = max((d for d, _ in recs), default=start)
        if max_d >= dt.date(2019, 10, 31):
            return recs
        # 2018/9〜2019/11 の未取得分のみ差分補完
        start = max(start, max_d + dt.timedelta(days=1))

    # 2018/8以前（旧URL体系: images/images1..6）
    folders = ["images", "images1", "images2", "images3", "images4", "images5", "images6"]
    d = start
    new_dates = []
    while d <= end:
        if d >= dt.date(2018, 9, 1):
            new_dates.append(d)
        else:
            for fo in sorted(folders, key=lambda x: x != folders[0]):
                url = DRAIN_OLDPDF.format(y=d.year, f=fo, d=d)
                p = U.get_pdf(url)
                if p:
                    folders.remove(fo)
                    folders.insert(0, fo)
                    try:
                        for day, drain, rec in parse_drain_pdf(p, d):
                            recs.setdefault((day, drain), {}).update(rec)
                    finally:
                        try:
                            p.unlink()
                        except OSError:
                            pass
                    break
        d += dt.timedelta(days=1)

    # 2018/9〜2019/11（新アーカイブURL体系: /decommission/data/analysis/pdf_csv/{y}/{q}q/）
    if new_dates:
        def fetch_one(pub_d):
            q = (pub_d.month - 1) // 3 + 1
            url = DRAIN_NEWPDF.format(y=pub_d.year, q=q, d=pub_d)
            sess = _req.Session()
            sess.headers.update(U.UA)
            for attempt in range(3):
                try:
                    time.sleep(0.12)
                    r = sess.get(url, timeout=25)
                    if r.status_code == 404:
                        return (pub_d, [])
                    r.raise_for_status()
                    if r.content[:5] != b"%PDF-":
                        time.sleep(2 * (attempt + 1))
                        continue
                    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                        tf.write(r.content)
                        tp = Path(tf.name)
                    try:
                        return (pub_d, parse_drain_pdf(tp, pub_d))
                    finally:
                        tp.unlink(missing_ok=True)
                except Exception:
                    time.sleep(2 * (attempt + 1))
            return (pub_d, [])

        with ThreadPoolExecutor(max_workers=5) as ex:
            results = list(ex.map(fetch_one, new_dates))
        # 公表日順に適用し、後の公表（確定値）で上書き
        for pub_d, parsed in sorted(results, key=lambda x: x[0]):
            for day, drain, rec in parsed:
                recs.setdefault((day, drain), {}).update(rec)

    U.CACHE.mkdir(exist_ok=True)
    f.write_text(_json.dumps([[k[0].isoformat(), k[1], v] for k, v in sorted(recs.items())], ensure_ascii=False),
                 encoding="utf-8")
    return recs


def _drain_row(d, by):
    vals = [d]
    for drain in DRAINS:
        rec = by.get((d, drain), {})
        vals += [rec.get(n) for n in NUCS]
    return vals


def _month_row(r, first):
    ycol = _col(DR_MCOL)
    vals = [first]
    for i in range(len(DRAINS) * len(NUCS)):
        c = _col(2 + i)
        vals.append(f'=IFERROR(AVERAGEIFS({c}${DR_ROW0}:{c}${DR_MAXROW},$A${DR_ROW0}:$A${DR_MAXROW},">="&${ycol}{r},'
                    f'$A${DR_ROW0}:$A${DR_MAXROW},"<"&EDATE(${ycol}{r},1)),"")')
    return vals


def update_drain(plan):
    sec = SEC_DRAIN
    today = dt.date.today()
    if sec not in plan.wb.sheetnames:
        recs = drain_pdf_records()
        for key, v in drain_csv_records(dt.date(2015, 4, 1)).items():   # CSVがある期間はCSVを優先
            recs.setdefault(key, {}).update(v)
        dates = sorted({d for d, _ in recs})
        plan.add_sheet(sec)
        ncol = len(DRAINS) * len(NUCS)
        mc = DR_MCOL
        head1 = [f"構内排水路 排水口の放射能濃度（日毎, Bq/L）"] + [None] * ncol + [None, "月平均（Bq/L, 検出値のみの平均）"]
        head2 = ["流量・排出量（Bq）は東京電力が公表していないため濃度のみ（2017～18年の資料でも流量欄は「解析中」のまま）。"
                 "「< x」は検出限界未満。2015年4月下旬～8月下旬は欠落あり（東電CSVに無い）。2015/4/23 A排水路の全βは、東電CSVでは17,500だが、当時の公表PDF（2015/4/28、5/8、5/12）に合わせて17とした。"
                 "出典: 東京電力「IX．排水路・河川」CSV、2017/1～2019/11 は「福島第一原子力発電所構内排水路分析結果」PDF。"]
        head3 = ["採取日"]
        head4 = [None]
        for dr in DRAINS:
            head3 += [dr] + [None] * (len(NUCS) - 1)
            head4 += NUCS
        head3 += [None, "年月"] + head3[1:]
        head4 += [None, None] + head4[1:]
        plan.block(sec, "A1", [head1, head2, head3, head4])
        rows = [_drain_row(d, recs) for d in dates]
        plan.block(sec, f"A{DR_ROW0}", rows)
        mrows = []
        for i, (y, m) in enumerate(months(dates[0].replace(day=1), today)):
            mrows.append(_month_row(DR_ROW0 + i, dt.date(y, m, 1)))
        plan.block(sec, f"{_col(mc)}{DR_ROW0}", mrows)
        plan.fmt(sec, f"A{DR_ROW0}:A{DR_ROW0 + len(rows) - 1}", "yyyy/m/d")
        plan.fmt(sec, f"{_col(mc)}{DR_ROW0}:{_col(mc)}{DR_ROW0 + len(mrows) - 1}", "yyyy/m")
        plan.fmt(sec, f"{_col(mc + 1)}{DR_ROW0}:{_col(mc + ncol)}{DR_ROW0 + len(mrows) - 1}", "0.0")
        n_by = defaultdict(int)
        for d, k in recs:
            n_by[k] += 1
        plan.note(sec, f"新しいシートを作成: {dates[0]:%Y/%m/%d} ～ {dates[-1]:%Y/%m/%d} の {len(rows)} 日分、月平均 {len(mrows)} か月分。")
        plan.note(sec, "排水路ごとの採取日数: " + "、".join(f"{k} {n_by[k]}" for k in DRAINS))
        plan.note(sec, "流量・排出量（Bq）は非公表のため濃度のみ。2018/9～2019/10 は公開データなし（空白）。"
                       "月平均は「< x」を除いた検出値の平均。")
        return
    # 2回目以降: 直近30日を書き直し、遅延公表の途中日も含めて時系列順にマージ（右側の月平均表AE列以降には干渉しない）
    ws = plan.wb[sec]
    last = last_row_with_date(ws, "A", DR_ROW0)
    row_of = {}
    for r in range(DR_ROW0, last + 1):
        v = ws[f"A{r}"].value
        if isinstance(v, (dt.datetime, dt.date)):
            row_of[v.date() if isinstance(v, dt.datetime) else v] = r
    max_existing = max(row_of)
    since = max_existing - dt.timedelta(days=30)
    recs = drain_csv_records(since)
    dates = sorted({d for d, _ in recs if d >= since})
    ncols = 1 + len(DRAINS) * len(NUCS)

    # 既存シートの直近30日ブロック（start_r～last）を保持しつつ、新規日・遅延日・更新値をマージ
    recent_rows = [(dd, r) for dd, r in row_of.items() if dd >= since]
    start_r = min(r for _, r in recent_rows) if recent_rows else (last + 1)
    old_block = {}
    for r in range(start_r, last + 1):
        v = ws.cell(r, 1).value
        dd = v.date() if isinstance(v, dt.datetime) else (v if isinstance(v, dt.date) else None)
        if dd:
            old_block[dd] = [ws.cell(r, 1 + i).value for i in range(ncols)]

    merged = dict(old_block)
    n_new = n_mid = n_upd = 0
    for d in dates:
        vals = _drain_row(d, recs)
        if d in old_block:
            if not all(_same_cell(a, b) for a, b in zip(old_block[d][1:], vals[1:])):
                merged[d] = vals
                n_upd += 1
        elif d not in row_of:
            merged[d] = vals
            if d < max_existing:
                n_mid += 1
            else:
                n_new += 1

    if n_new or n_mid or n_upd:
        sorted_dates = sorted(merged)
        block_vals = [merged[d] for d in sorted_dates]
        plan.block(sec, f"A{start_r}", block_vals)
        plan.fmt(sec, f"A{start_r}:A{start_r + len(block_vals) - 1}", "yyyy/m/d")
    mc = _col(DR_MCOL)
    mlast = last_row_with_date(ws, mc, DR_ROW0)
    lm = ws[f"{mc}{mlast}"].value.date()
    r = mlast
    for y, m in months(lm, today):
        if (y, m) == (lm.year, lm.month):
            continue
        r += 1
        plan.row(sec, r, mc, _month_row(r, dt.date(y, m, 1)))
        plan.fmt(sec, f"{mc}{r}", "yyyy/m")
    mid_msg = f"（うち途中日の遅延公表 {n_mid} 日を時系列順に挿入）" if n_mid else ""
    plan.note(sec, f"新しい日 {n_new + n_mid} 日を追加{mid_msg}、直近30日の値更新 {n_upd} 日。"
                   + (f" 月平均に {r - mlast} か月追加。" if r > mlast else ""))


def _same_cell(a, b):
    if a in (None, "") and b in (None, ""):
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-9
    return str(a).strip() == str(b).strip()


# ---------------------------------------------------------------- 地下水ドレン → タービン建屋 移送量（サブドレンシートの右側）
SEC_GWD = "サブドレン・地下水ドレン"
GWD_IDX = BASE + "/decommission/information/newsrelease/groundwaterdrain_transition/{}-j.html"
GWD_COL = "AH"   # 表の左端（AG は空ける）
GWD_ROW0 = 7
GWD_HEAD = ["期間（開始）", "期間（終了）", "中継タンクA", "中継タンクB", "中継タンクC", "合計（α）",
            "ウェルポイント 1-2号機間", "2-3号機間", "3-4号機間", "合計（β）",
            "タービン建屋への移送量 （α）+（β）", "①建屋への地下水・雨水等流入量", "②地下水ドレン・ウェルからの移送量",
            "③（①+②）", "降水量（mm/週）", "出典"]


def parse_gwd_pdf(path):
    """週報PDF（1ページ目）→ 期間・中継タンク/ウェルポイント別移送量・①②③・降水量"""
    with pdfplumber_open(path) as pdf:
        t = U.nfkc(pdf.pages[0].extract_text() or "")
    flat = re.sub(r"\s+", " ", t)
    m = re.search(r"\(\s*(\d{4})年(\d{1,2})月(\d{1,2})日\s*[~〜～]\s*(\d{4})年(\d{1,2})月(\d{1,2})日\s*\)", flat)
    if not m:
        return None
    g = list(map(int, m.groups()))
    res = {"start": dt.date(g[0], g[1], g[2]), "end": dt.date(g[3], g[4], g[5])}
    pats = (("in", r"建屋への地下水・雨水等流入量\s*:?\s*(-?[\d.,]+)\s*m3"),
            ("tr", r"地下水ドレン・ウェルからの建屋への移送量\s*:?\s*(-?[\d.,]+)\s*m3"),
            ("sum", r"の合計\)\s*:?\s*(-?[\d.,]+)\s*m3"),
            ("rain", r"降水量\s*:?\s*([\d.,]+)\s*mm"))
    for key, pat in pats:
        mm = re.search(pat, flat)
        res[key] = float(mm.group(1).replace(",", "")) if mm else None
    k = flat.find("[(α)+(β)]")
    if k < 0:
        return None
    rest = flat[k + len("[(α)+(β)]"):]
    rest = re.sub(r"\d{1,2}月\d{1,2}日", " ", rest)
    rest = re.sub(r"\d\s*建屋への地下水.*?m3/日|\d\s*地下水ドレン・ウェル.*?m3/日|\(\d\+\d\s*の合計\).*?m3/日|降水量.*?mm/週", " ", rest)
    nums = re.findall(r"-?\d+(?:\.\d+)?", rest)
    if len(nums) < 9:
        return None
    vals = [float(x) for x in nums[:9]]
    # 合計検算（注記番号混入・様式変更による列ズレを防止）: A+B+C≈α, WP1-2+2-3+3-4≈β, α+β≈合計
    if (abs((vals[0] + vals[1] + vals[2]) - vals[3]) > 1.5
            or abs((vals[4] + vals[5] + vals[6]) - vals[7]) > 1.5
            or abs((vals[3] + vals[7]) - vals[8]) > 1.5):
        return None
    res["vals"] = vals
    return res


def gwd_monthly():
    """2016/1～2018/8: 月例「廃炉・汚染水対策の概要」の『地下水ドレンからタービン建屋へ約○m3/日移送（期間の平均）』"""
    import pymupdf
    out = []
    for y in range(2015, 2019):
        html = cached_html(RM.format(y=y), True)
        if not html:
            continue
        for h in sorted(set(re.findall(r'href="([^"]*d\d{6}_05-j\.pdf)"', html))):
            url = BASE + h if h.startswith("/") else h

            def parse(p):
                doc = pymupdf.open(p)
                t = re.sub(r"\s", "", U.nfkc("".join(pg.get_text() for pg in doc)))
                doc.close()
                m = re.search(r"地下水ドレンからタービン建屋へ約(\d+)m3/日(未満)?移送\((\d{4})(?:/|年)(\d{1,2})(?:/|月)(\d{1,2})日?~"
                              r"(?:(\d{4})(?:/|年))?(\d{1,2})(?:/|月)(\d{1,2})日?の平均\)", t)
                return list(m.groups()) if m else None
            g = parsed_pdf(url, parse, "gwd_month")
            if not g:
                continue
            v, less, y1, m1, d1, y2, m2, d2 = g
            y2 = int(y2) if y2 else int(y1)
            end = dt.date(y2, int(m2), int(d2))
            y1 = int(y1)
            st = dt.date(y1, int(m1), int(d1))
            if st > end or (end - st).days > 60:          # 「2016/1/19～2017/2/15」のような年の誤記を直す
                st = dt.date(end.year if int(m1) <= end.month else end.year - 1, int(m1), int(d1))
            out.append((st, end, f"< {v}" if less else float(v)))
    save_parsed()
    return sorted(out)


def gwd_weekly(since):
    today = dt.date.today()
    urls = []
    for y in range(max(2018, since.year), today.year + 1):
        html = cached_html(GWD_IDX.format(y), y < today.year) or (cached_html(GWD_IDX.format("index"), False) if y == today.year else None)
        if not html:
            continue
        urls += [BASE + h if h.startswith("/") else h for h in re.findall(r'href="([^"]+groundwaterdrain_\d{8}-j\.pdf)"', html)]
    weeks = {}
    for url in sorted(set(urls), key=lambda u: re.search(r"_(\d{8})-j", u).group(1)):
        r = parsed_pdf(url, parse_gwd_pdf, "gwd")
        if r and r["end"] >= since:
            weeks[r["start"]] = r                  # 同じ週が再公表されたら新しい方
    save_parsed()
    return [weeks[k] for k in sorted(weeks)]


def update_gwd(plan):
    sec = SEC_GWD
    ws = plan.wb[sec]
    from openpyxl.utils import column_index_from_string
    c0 = column_index_from_string(GWD_COL)
    last = last_row_with_date(ws, GWD_COL, GWD_ROW0)
    rows = []
    if last is None:
        plan.set(sec, f"{GWD_COL}1", "地下水ドレン等からタービン建屋への移送量（m3/日, 週平均）")
        plan.set(sec, f"{_col(c0 + 2)}2", "2016/1～2018/8 は週報が無いため、月例資料「廃炉・汚染水対策の概要」の期間平均（移送量の欄のみ）。"
                                         "移送した水は建屋滞留水（汚染水）として処理され、サブドレン排水量には含まれない。")
        plan.row(sec, 4, GWD_COL, GWD_HEAD)
        last, since = GWD_ROW0 - 1, dt.date(2018, 8, 1)
        for st, en, v in gwd_monthly():
            if st < since:
                rows.append([st, en] + [None] * 8 + [v, None, None, None, None, "月例資料の期間平均"])
        cut = rows[-1][1] if rows else None
    else:
        since = ws[f"{_col(c0 + 1)}{last}"].value.date() + dt.timedelta(days=1)
        cut = since - dt.timedelta(days=1)
    for w in gwd_weekly(since):
        if cut and w["start"] <= cut:
            continue
        rows.append([w["start"], w["end"]] + w["vals"] + [w["in"], w["tr"], w["sum"], w["rain"], "週報"])
    if not rows:
        plan.note(sec, "地下水ドレン移送量: 新しい週はありません。")
        return
    for i, vals in enumerate(rows):
        plan.row(sec, last + 1 + i, GWD_COL, vals)
    plan.note(sec, f"地下水ドレン→タービン建屋 移送量: {rows[0][0]:%Y/%m/%d} ～ {rows[-1][1]:%Y/%m/%d} の {len(rows)} 行を"
                   f" {GWD_COL}{last + 1} から追加。")
