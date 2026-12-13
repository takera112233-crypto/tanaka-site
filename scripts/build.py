#!/usr/bin/env python3
"""
日用品 単価比較サイト ジェネレーター

楽天ウェブサービス（新API: openapi.rakuten.co.jp）から商品を取得し、
商品名から容量・個数を読み取って単価を計算、静的HTMLを docs/ に書き出します。

  python3 scripts/build.py            … 本番（楽天APIを呼ぶ。環境変数が必要）
  python3 scripts/build.py --mock     … テスト（fixtures/ の見本データで preview/ に出力）

必要な環境変数（GitHub Actions では Secrets に登録）:
  RAKUTEN_APP_ID, RAKUTEN_ACCESS_KEY, RAKUTEN_AFFILIATE_ID, RAKUTEN_REFERER
任意:
  RAKUTEN_SEARCH_ENDPOINT（版番号が変わったとき用）

標準ライブラリだけで動きます。
"""

import argparse
import datetime as dt
import html
import json
import os
import re
import statistics
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JST = dt.timezone(dt.timedelta(hours=9))
DEFAULT_ENDPOINT = "https://openapi.rakuten.co.jp/ichibams/api/IchibaItem/Search/20220601"
TOP_N = 20
MIN_REVIEWS = 3


# =====================================================================
# 1. 楽天API
# =====================================================================
class ApiError(Exception):
    pass


def api_search(keyword: str, page: int = 1) -> list:
    env = os.environ
    for k in ("RAKUTEN_APP_ID", "RAKUTEN_ACCESS_KEY", "RAKUTEN_AFFILIATE_ID"):
        if not env.get(k):
            raise ApiError(f"環境変数 {k} が未設定です")
    endpoint = env.get("RAKUTEN_SEARCH_ENDPOINT") or DEFAULT_ENDPOINT
    params = {
        "applicationId": env["RAKUTEN_APP_ID"],
        "affiliateId": env["RAKUTEN_AFFILIATE_ID"],
        "keyword": keyword,
        "hits": 30,
        "page": page,
        "sort": "-reviewCount",
        "availability": 1,
        "format": "json",
        "formatVersion": 2,
    }
    headers = {"accessKey": env["RAKUTEN_ACCESS_KEY"], "User-Agent": "tanka-site/1.0"}
    if env.get("RAKUTEN_REFERER"):
        headers["Referer"] = env["RAKUTEN_REFERER"]
    url = endpoint + "?" + urllib.parse.urlencode(params)

    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as res:
                data = json.loads(res.read().decode("utf-8"))
            return [i.get("Item", i) for i in data.get("Items", [])]
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            body = e.read().decode("utf-8", errors="replace")[:200]
            raise ApiError(f"HTTP {e.code}: {body}")
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(3)
                continue
            raise ApiError(f"通信エラー: {e.reason}")
    return []


# =====================================================================
# 2. 商品名から総量を読み取る
# =====================================================================
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return s.replace("✕", "×").replace("*", "×")


def to_base(value: float, unit: str, mode) -> float:
    unit = unit.lower() if unit else ""
    if mode == "volume":  # → L
        return value / 1000 if unit == "ml" else value
    if mode == "weight":  # → g
        return value * 1000 if unit == "kg" else value
    return value


def parse_total(name: str, cat: dict):
    """商品名から総量（m, 組, kg, L, g）を推定する。読めなければ None。"""
    s = norm(name)
    a = cat["amount"]
    amt_re = re.compile(a["regex"], re.IGNORECASE)
    amounts = []
    for m in amt_re.finditer(s):
        unit = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
        unit = {"l": "L", "リットル": "L"}.get(unit.lower(), unit) if unit else unit
        amounts.append(to_base(float(m.group(1)), unit, a["multiplier"]))
    amounts = [x for x in amounts if x > 0]
    if not amounts:
        return None

    # 容量の表記を消してから個数を探す（50m を 50個と数えないため）
    rest = amt_re.sub(" ", s)
    units = cat["count_units"] + cat["pack_units"]
    unit_alt = "|".join(re.escape(u) for u in units) if units else "(?!)"

    count = None
    # パターン1: 「12ロール×6パック」「×9本」「×2」
    prod = re.search(rf"(\d+)\s*(?:{unit_alt})?\s*[×xX]\s*(\d+)\s*(?:{unit_alt})?", rest)
    bare = re.search(rf"[×xX]\s*(\d+)\s*(?:{unit_alt})?", rest)
    if prod and int(prod.group(1)) > 0 and re.search(rf"\d+\s*(?:{unit_alt})", prod.group(0)):
        count = int(prod.group(1)) * int(prod.group(2))
    elif bare:
        count = int(bare.group(1))
    else:
        # パターン2: 「12ロール 6パック」（×なし）
        c_units = [int(m.group(1)) for u in cat["count_units"]
                   for m in re.finditer(rf"(\d+)\s*{re.escape(u)}", rest)]
        p_units = [int(m.group(1)) for u in cat["pack_units"]
                   for m in re.finditer(rf"(\d+)\s*{re.escape(u)}", rest)]
        c = max(c_units) if c_units else 1
        p = max(p_units) if p_units else 1
        count = c * p
    if not count or count <= 0 or count > 500:
        return None

    base = amounts[0]
    total = base * count
    # 「10kg(5kg×2袋)」のように合計が先に書いてある場合の補正
    big, small = max(amounts), min(amounts)
    if len(amounts) > 1 and big != small:
        if abs(big - small * count) / big < 0.02:
            total = big
    return round(total, 3)


# =====================================================================
# 3. 単価計算とランキング
# =====================================================================
def short_name(name: str, limit: int = 46) -> str:
    s = norm(name)
    s = re.sub(r"[【\[<〔(（][^】\]>〕)）]{0,40}[】\]>〕)）]", " ", s)
    s = re.sub(r"[★☆◆◇■□●○※!！♪]+", " ", s)
    s = re.sub(r"(送料無料|ポイント\d+倍|クーポン[^ ]*|あす楽|楽天\S*位|SALE|セール)", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def first_image(it: dict) -> str:
    imgs = it.get("mediumImageUrls") or []
    if imgs:
        x = imgs[0]
        return x.get("imageUrl", "") if isinstance(x, dict) else x
    return ""


def rank_category(cat: dict, items: list) -> list:
    seen, rows = set(), []
    for it in items:
        url = it.get("itemUrl", "")
        name = it.get("itemName", "")
        if not url or url in seen:
            continue
        seen.add(url)
        if any(x in name for x in cat.get("exclude", [])):
            continue
        if int(it.get("reviewCount", 0) or 0) < MIN_REVIEWS:
            continue
        total = parse_total(name, cat)
        price = int(it.get("itemPrice", 0) or 0)
        if not total or price <= 0:
            continue
        unit_price = price / total * cat["unit_scale"]
        rows.append({
            "name": short_name(name),
            "full_name": name,
            "price": price,
            "free_shipping": int(it.get("postageFlag", 1) or 0) == 0,
            "total": total,
            "unit_price": unit_price,
            "review_avg": float(it.get("reviewAverage", 0) or 0),
            "review_count": int(it.get("reviewCount", 0) or 0),
            "shop": it.get("shopName", ""),
            "url": it.get("affiliateUrl") or url,
            "image": first_image(it),
        })
    if len(rows) >= 5:  # 読み取りミスとみられる極端な値を除外
        med = statistics.median(r["unit_price"] for r in rows)
        rows = [r for r in rows if med * 0.35 <= r["unit_price"] <= med * 3]
    rows.sort(key=lambda r: (not r["free_shipping"], r["unit_price"]))
    return rows[:TOP_N]


# =====================================================================
# 4. HTML生成
# =====================================================================
CSS = """
:root{--ink:#1d2433;--sub:#5b6475;--line:#e4e7ee;--bg:#f7f8fb;--accent:#bf0000;--good:#0a7d4f}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif;color:var(--ink);background:var(--bg);line-height:1.7}
a{color:inherit}header{background:#fff;border-bottom:1px solid var(--line)}
.wrap{max-width:860px;margin:0 auto;padding:0 16px}
.top{display:flex;justify-content:space-between;align-items:center;padding:14px 0}
.logo{font-weight:800;text-decoration:none;font-size:18px}.pr{font-size:12px;color:var(--sub)}
nav{display:flex;gap:6px;flex-wrap:wrap;padding-bottom:12px}nav a{font-size:13px;text-decoration:none;padding:4px 10px;border:1px solid var(--line);border-radius:99px;background:#fff}
nav a.on{background:var(--ink);color:#fff;border-color:var(--ink)}
h1{font-size:24px;margin:28px 0 6px}.lead{color:var(--sub);margin:0 0 18px}
.meta{font-size:12px;color:var(--sub);margin-bottom:14px}
.card{display:grid;grid-template-columns:28px 72px 1fr auto;gap:12px;align-items:center;background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px}
.rank{font-weight:800;font-size:18px;text-align:center;color:var(--sub)}.card:nth-child(-n+3) .rank{color:var(--accent)}
.card img{width:72px;height:72px;object-fit:contain;border-radius:8px;background:#fafafa}
.nm{font-weight:600;font-size:14px}.sub{font-size:12px;color:var(--sub)}
.up{font-size:20px;font-weight:800;color:var(--good);white-space:nowrap;text-align:right}.up small{font-size:11px;color:var(--sub);font-weight:400;display:block}
.btn{display:inline-block;margin-top:6px;background:var(--accent);color:#fff;text-decoration:none;font-size:13px;font-weight:700;padding:6px 12px;border-radius:8px}
.tag{display:inline-block;font-size:11px;border:1px solid var(--line);border-radius:4px;padding:0 5px;margin-right:4px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
.tile{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px;text-decoration:none;display:block}
.tile b{display:block;font-size:16px}.tile .up{text-align:left;margin-top:6px}
.box{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:18px 0;font-size:14px}
.spark{margin:4px 0 14px}footer{font-size:12px;color:var(--sub);padding:30px 0 50px;border-top:1px solid var(--line);margin-top:30px}
@media(max-width:560px){.top{flex-direction:column;align-items:flex-start;gap:2px}
.card{grid-template-columns:22px 56px 1fr}.card img{width:56px;height:56px}
.card .right{grid-column:1/-1;display:flex;justify-content:space-between;align-items:center;border-top:1px dashed var(--line);padding-top:8px}
.up{text-align:left}.btn{margin-top:0}}
"""


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def fmt_total(cat, total):
    u = {"toilet-paper": "m", "tissue": "組", "rice": "kg", "water": "L", "laundry-detergent": "g"}.get(cat["slug"], "")
    return f"{total:,.1f}".rstrip("0").rstrip(".") + u


def fmt_up(v):
    return f"¥{v:,.2f}" if v < 10 else f"¥{v:,.1f}" if v < 100 else f"¥{v:,.0f}"


def sparkline(points: list) -> str:
    if len(points) < 2:
        return ""
    w, h = 240, 40
    lo, hi = min(points), max(points)
    rng = (hi - lo) or 1
    xs = [i * w / (len(points) - 1) for i in range(len(points))]
    ys = [h - 4 - (p - lo) / rng * (h - 8) for p in points]
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    return (f'<svg class="spark" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
            f'aria-label="最安単価の推移"><polyline fill="none" stroke="#0a7d4f" stroke-width="2" points="{d}"/></svg>')


def page(site, title, desc, body, cats, active="", path=""):
    nav = "".join(
        f'<a href="{c["slug"]}.html" class="{"on" if c["slug"] == active else ""}">{esc(c["name"])}</a>' for c in cats)
    canonical = site["base_url"] + path
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}"><style>{CSS}</style></head><body>
<header><div class="wrap"><div class="top"><a class="logo" href="index.html">{esc(site["title"])}</a>
<span class="pr">PR：当サイトは楽天アフィリエイトを利用しています</span></div><nav>{nav}</nav></div></header>
<main class="wrap">{body}</main>
<footer><div class="wrap">価格・在庫・送料は取得時点の情報です。購入前に必ず商品ページでご確認ください。
容量は商品名から自動で読み取った推定値で、誤りを含む場合があります。<br>
<a href="about.html">運営者情報・計算方法・免責事項</a></div></footer></body></html>"""


def render_category(site, cat, rows, cats, updated, history):
    pts = [v for _, v in sorted(history.get(cat["slug"], {}).items())][-30:]
    cards = []
    for i, r in enumerate(rows, 1):
        img = f'<img src="{esc(r["image"])}" alt="" loading="lazy">' if r["image"] else "<div></div>"
        ship = '<span class="tag">送料無料</span>' if r["free_shipping"] else '<span class="tag">送料別</span>'
        cards.append(f"""<div class="card"><div class="rank">{i}</div>{img}
<div><div class="nm">{esc(r["name"])}</div>
<div class="sub">{ship}¥{r["price"]:,}／総量 {fmt_total(cat, r["total"])}／★{r["review_avg"]:.2f}（{r["review_count"]:,}件）／{esc(r["shop"])}</div></div>
<div class="right"><div class="up">{fmt_up(r["unit_price"])}<small>{esc(cat["unit_label"])}</small></div>
<a class="btn" href="{esc(r["url"])}" rel="sponsored nofollow noopener" target="_blank">楽天で見る</a></div></div>""")
    if not cards:
        cards = ['<div class="box">現在、条件に合う商品を取得できませんでした。次回の更新をお待ちください。</div>']
    body = f"""<h1>{esc(cat["name"])} 単価ランキング（{esc(cat["unit_label"])}）</h1>
<p class="lead">{esc(cat["intro"])}</p>
<div class="meta">最終更新：{updated}（毎日自動更新）／送料無料の商品を先に、単価の安い順に表示</div>
{sparkline(pts)}
{"".join(cards)}
<div class="box"><b>この表の見方</b><br>単価＝販売価格 ÷ 商品名から読み取った総量。送料別の商品は送料を含みません。
レビュー{MIN_REVIEWS}件未満の商品や、読み取りミスとみられる極端な値は除いています。</div>"""
    title = f"{cat['name']}の単価比較ランキング｜{cat['unit_label']}が安いのは？【毎日更新】"
    return page(site, title, cat["intro"][:110], body, cats, cat["slug"], f"{cat['slug']}.html")


def render_index(site, cats, results, updated):
    tiles = []
    for c in cats:
        rows = results.get(c["slug"], [])
        best = f'<div class="up">{fmt_up(rows[0]["unit_price"])}<small>最安 {esc(c["unit_label"])}</small></div>' if rows else '<div class="sub">準備中</div>'
        tiles.append(f'<a class="tile" href="{c["slug"]}.html"><b>{esc(c["name"])}</b>{best}</a>')
    body = f"""<h1>{esc(site["title"])}</h1><p class="lead">{esc(site["description"])}</p>
<div class="meta">最終更新：{updated}</div><div class="grid">{"".join(tiles)}</div>
<div class="box"><b>まとめ買いは「単価」で比べる</b><br>同じ商品でも、内容量やセット数が違うと値段だけでは比べられません。
このサイトでは楽天市場の商品を毎日取得し、1mあたり・1kgあたりなどの単価に直して並べています。</div>"""
    return page(site, site["title"] + "｜楽天の日用品を単価で毎日比較", site["description"], body, cats, "", "")


def render_about(site, cats):
    body = f"""<h1>運営者情報・計算方法・免責事項</h1>
<div class="box"><b>運営者</b><br>{esc(site["operator"])}</div>
<div class="box"><b>広告について</b><br>当サイトは楽天アフィリエイトを利用しており、リンク経由で商品が購入されると運営者に報酬が支払われます。
ランキングの順位は単価の計算結果のみで決まり、報酬額による調整は行っていません。</div>
<div class="box"><b>計算方法</b><br>楽天ウェブサービスのAPIから商品情報を取得し、商品名に書かれた容量（m・組・kg・L・g）と個数を自動で読み取って総量を推定しています。
単価＝販売価格÷総量です。送料別の商品は送料を含みません。商品名の書き方によっては読み取りを誤る場合があります。</div>
<div class="box"><b>免責事項</b><br>掲載情報は取得時点のもので、正確性・最新性を保証するものではありません。購入前に必ず楽天市場の商品ページで価格・内容量・送料をご確認ください。</div>"""
    return page(site, "運営者情報・計算方法・免責事項｜" + site["title"], "当サイトの運営者情報、単価の計算方法、免責事項", body, cats, "", "about.html")


# =====================================================================
# 5. メイン
# =====================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="見本データで preview/ に出力")
    args = ap.parse_args()

    conf = json.loads((ROOT / "config" / "categories.json").read_text(encoding="utf-8"))
    site, cats = conf["site"], conf["categories"]
    out_dir = ROOT / ("preview" if args.mock else "docs")
    data_dir = ROOT / ("preview" if args.mock else "data")
    out_dir.mkdir(exist_ok=True)
    (data_dir / "latest").mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(JST)
    updated = now.strftime("%Y年%m月%d日 %H:%M")

    results, ok_count = {}, 0
    for cat in cats:
        cache = data_dir / "latest" / f"{cat['slug']}.json"
        try:
            if args.mock:
                items = json.loads((ROOT / "fixtures" / f"{cat['slug']}.json").read_text(encoding="utf-8"))
            else:
                items = []
                for kw in cat["keywords"]:
                    items += api_search(kw)
                    time.sleep(1.2)
            rows = rank_category(cat, items)
            if not rows:
                raise ApiError("条件に合う商品が0件")
            cache.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            ok_count += 1
            print(f"✅ {cat['name']}: {len(rows)}件（取得 {len(items)}件）")
        except (ApiError, FileNotFoundError) as e:
            print(f"⚠️ {cat['name']}: {e} → 前回のデータを使用")
            rows = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else []
        results[cat["slug"]] = rows

    if ok_count == 0 and not args.mock:
        sys.exit("❌ すべてのカテゴリで取得に失敗しました。サイトは更新しません。Secrets とAPI設定を確認してください。")

    # 最安単価の履歴
    hist_path = data_dir / "history.json"
    history = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.exists() else {}
    today = now.strftime("%Y-%m-%d")
    for slug, rows in results.items():
        if rows:
            history.setdefault(slug, {})[today] = round(rows[0]["unit_price"], 4)
            history[slug] = dict(sorted(history[slug].items())[-120:])
    hist_path.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")

    (out_dir / "index.html").write_text(render_index(site, cats, results, updated), encoding="utf-8")
    (out_dir / "about.html").write_text(render_about(site, cats), encoding="utf-8")
    for cat in cats:
        (out_dir / f"{cat['slug']}.html").write_text(
            render_category(site, cat, results[cat["slug"]], cats, updated, history), encoding="utf-8")
    urls = [site["base_url"]] + [site["base_url"] + f"{c['slug']}.html" for c in cats] + [site["base_url"] + "about.html"]
    (out_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"<url><loc>{esc(u)}</loc><lastmod>{today}</lastmod></url>\n" for u in urls) + "</urlset>\n",
        encoding="utf-8")
    (out_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site['base_url']}sitemap.xml\n", encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    print(f"→ {out_dir.name}/ に {len(cats) + 2} ページを書き出しました")


if __name__ == "__main__":
    main()
