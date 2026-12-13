"""商品名→総量の読み取りテスト。  python3 tests/test_parse.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build import parse_total  # noqa: E402

CATS = {c["slug"]: c for c in json.loads((ROOT / "config" / "categories.json").read_text(encoding="utf-8"))["categories"]}

CASES = [
    ("toilet-paper", "【送料無料】トイレットペーパー ダブル 30m 12ロール×6パック 72ロール", 2160),
    ("toilet-paper", "トイレットペーパー 3倍巻き シングル 150m 4ロール×12パック 長持ち", 7200),
    ("toilet-paper", "トイレットペーパー ダブル ５０ｍ １２ロール ８パック", 4800),
    ("toilet-paper", "トイレットペーパー 2倍巻き 12ロール 長持ち", None),
    ("tissue", "ボックスティッシュ 200組 5箱×12パック 60箱 ケース", 12000),
    ("tissue", "ティッシュペーパー 150組(300枚) 60箱入 ケース販売", 9000),
    ("rice", "令和7年産 新米 コシヒカリ 10kg(5kg×2袋) 精米", 10),
    ("rice", "無洗米 5kg 送料無料 ブレンド米", 5),
    ("rice", "米 20kg 5kg×4袋 国内産", 20),
    ("water", "天然水 2L×9本 ケース 送料無料", 18),
    ("water", "ミネラルウォーター 500ml 48本 (24本×2ケース)", 24),
    ("water", "水 2リットル 6本×2箱 計12本", 24),
    ("laundry-detergent", "洗濯洗剤 詰め替え 超特大 1220g×6個 ケース", 7320),
    ("laundry-detergent", "液体洗剤 詰替え 2.5kg 2袋", 5000),
]

fail = 0
for slug, name, want in CASES:
    got = parse_total(name, CATS[slug])
    ok = (got is None and want is None) or (got is not None and want is not None and abs(got - want) < 0.01)
    fail += not ok
    print(("OK  " if ok else "NG  ") + f"{slug:18} {want!s:>6} ← {got!s:>6}  {name}")
print(f"\n{len(CASES) - fail}/{len(CASES)} 件 正解")
sys.exit(1 if fail else 0)
