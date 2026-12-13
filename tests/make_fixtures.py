"""--mock 用の見本データ（架空の商品）を fixtures/ に作る。"""
import json, random
from pathlib import Path
random.seed(7)
ROOT = Path(__file__).resolve().parent.parent
S = {
 "toilet-paper": [("サンプル トイレットペーパー ダブル 30m 12ロール×6パック",3480),("サンプル 3倍巻き シングル 150m 4ロール×12パック",5980),("サンプル ダブル 50m 12ロール 8パック",5280),("サンプル 2倍巻き 60m 6ロール×8パック",4380),("サンプル 再生紙 シングル 55m 12ロール×6パック",3980),("サンプル 2倍巻き 12ロール",980)],
 "tissue": [("サンプル ボックスティッシュ 200組 5箱×12パック",4280),("サンプル ティッシュ 150組 60箱入 ケース",3980),("サンプル ティッシュ 160組 5箱×10パック",3280),("サンプル 保湿ティッシュ 200組 3箱×8パック",3980),("サンプル ティッシュ 180組 5箱 12パック",4580)],
 "rice": [("サンプル 新米 10kg(5kg×2袋)",5980),("サンプル 無洗米 5kg",3480),("サンプル ブレンド米 20kg 5kg×4袋",10980),("サンプル 銘柄米 5kg",3980),("サンプル 国内産 10kg",6280)],
 "water": [("サンプル 天然水 2L×9本 ケース",1180),("サンプル ミネラルウォーター 500ml 48本 (24本×2ケース)",2680),("サンプル 天然水 2リットル 6本×2箱",1580),("サンプル 軟水 2L 6本",780),("サンプル 天然水 550ml×24本",1480)],
 "laundry-detergent": [("サンプル 洗濯洗剤 詰め替え 超特大 1220g×6個",4980),("サンプル 液体洗剤 詰替え 2.5kg 2袋",3480),("サンプル 濃縮洗剤 詰替え 790g×8個",4280),("サンプル 洗濯洗剤 1kg 6袋",2980),("サンプル 洗剤 詰め替え 1.6kg×4袋",3980)],
}
for slug, items in S.items():
    out = []
    for i, (name, price) in enumerate(items):
        out.append({"itemName": name, "itemPrice": price, "itemUrl": f"https://example.com/{slug}/{i}",
                    "affiliateUrl": f"https://example.com/{slug}/{i}?aff=sample", "shopName": f"サンプル店{i+1}",
                    "reviewAverage": round(random.uniform(4.0, 4.8), 2), "reviewCount": random.randint(20, 9000),
                    "postageFlag": 0 if i % 4 else 1, "availability": 1, "mediumImageUrls": []})
    (ROOT / "fixtures" / f"{slug}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("fixtures ok")
