"""Đọc RSS của uptodate.tokyo, fullress, yakkun-fashion, lọc hàng sắp bán, cập nhật docs/data.json.

Chạy: python scan.py            (đọc https://uptodate.tokyo/feed/)
      python scan.py feed.xml   (đọc file có sẵn, để test)
Chỉ dùng thư viện chuẩn của Python.
"""
import html
import json
import re
import sys
import time
from email.utils import parsedate_to_datetime
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# Nguồn RSS. full=True: RSS có sẵn toàn bài. full=False: phải mở từng bài để đọc.
SOURCES = [
    {"name": "uptodate.tokyo", "feed": "https://uptodate.tokyo/feed/", "full": True},
    {"name": "fullress", "feed": "https://www.fullress.com/feed/", "full": False},
    {"name": "yakkun", "feed": "https://yakkun-fashion.jp/feed/", "full": False},
    {"name": "hypebeast-jp", "feed": "https://hypebeast.com/jp/feed", "full": True},
]
MAX_PAGES = 25      # tối đa số bài mở thêm mỗi nguồn mỗi lần chạy
RECENT_DAYS = 4     # chỉ mở bài đăng trong mấy ngày gần đây
UA = {"User-Agent": "Mozilla/5.0 (lich-hang-sap-ban)"}
DATA = Path(__file__).parent / "docs" / "data.json"
JST = timezone(timedelta(hours=9))
KEEP_DAYS = 14  # xóa món khi mọi sự kiện đã qua quá số ngày này

# Điểm "đáng săn": cộng dồn theo từ khóa trong tiêu đề + bài. Sửa tùy ý.
KEYWORDS = {
    3: ["数量限定", "限定数", "世界限定", "足限定", "シリアル", "Travis Scott", "トラヴィス"],
    2: ["抽選", "限定", "Supreme", "シュプリーム", "Jordan", "ジョーダン", "Dunk", "ダンク",
        "ポケモン", "Pokémon", "Pokemon", "POTR", "PORTER", "Rick Owens", "Denim Tears",
        "Corteiz", "Stüssy", "ステューシー", "sacai", "サカイ", "Off-White", "Chrome Hearts",
        "NEIGHBORHOOD", "WTAPS", "Kith", "New Balance", "ニューバランス", "鉄拳", "コラボ"],
    1: ["スニーカー", "復刻", "先行", "予約", "x ", "×"],
}
SKIP = ["セール", "SALE", "Sale", "まとめ", "とは", "用語", "リーク"]

DATE_RE = re.compile(r"(?:(20\d\d)\s*[年/.\-]\s*)?(\d{1,2})\s*[月/]\s*(\d{1,2})\s*日?(?:\s*[（(][^）)]{1,3}[）)])?(?:\s*(\d{1,2}:\d{2}))?")
PRICE_RE = re.compile(r"(?:¥\s*([\d,]{3,})|([\d,]{3,})\s*円)")


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def article_html(url):
    """Mở bài, chỉ lấy phần thân bài (bỏ sidebar để khỏi dính ngày của bài khác)."""
    page = get(url).decode("utf-8", "replace")
    for pat in (r"(?is)<article\b.*?</article>", r'(?is)<div[^>]+class="[^"]*(?:entry-content|post-content|article-body)[^"]*".*?</div>\s*</div>'):
        m = re.search(pat, page)
        if m:
            return m.group(0)
    m = re.search(r"(?is)<main\b.*?</main>", page)
    return m.group(0) if m else ""


def text_lines(content):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", content)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr|td|th|dt|dd)>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return [re.sub(r"\s+", " ", l).strip() for l in s.split("\n") if l.strip()]


def mkdate(y, m, d, today):
    m, d = int(m), int(d)
    if y:
        y = int(y)
    else:
        y = today.year
    try:
        dt = date(y, m, d)
    except ValueError:
        return None
    # không ghi năm: chọn năm sao cho ngày gần hôm nay nhất
    for alt in (dt.replace(year=y + 1) if not (m == 2 and d == 29) else dt,
                dt.replace(year=y - 1) if not (m == 2 and d == 29) else dt):
        if abs((alt - today).days) < abs((dt - today).days):
            dt = alt
    return dt


def events_from(lines, today):
    evs, seen = [], set()
    for i, line in enumerate(lines):
        ctx = line
        if not DATE_RE.search(line) and i + 1 < len(lines):  # nhãn ở dòng này, ngày ở dòng sau
            ctx = line + " " + lines[i + 1]
        is_lot = "抽選" in ctx and "抽選情報" not in line and "販売方法" not in line
        is_rel = any(k in ctx for k in ("発売", "販売開始", "リリース", "発売日", "登場"))
        if not (is_lot or is_rel):
            continue
        ms = list(DATE_RE.finditer(ctx))
        if not ms:
            continue
        if is_lot:
            # hạn 抽選 = ngày cuối cùng trong dòng (vd 12/9 12:00 〜 12/15 12:00)
            m = ms[-1]
            kind = "result" if any(k in ctx for k in ("当選", "発表", "結果")) and len(ms) == 1 else "lottery"
        else:
            m = ms[0]
            kind = "release"
        d = mkdate(m.group(1), m.group(2), m.group(3), today)
        # bỏ ngày cũ (lịch sử phát hành trong bài) và ngày quá xa
        if not d or (d - today).days < -7 or (d - today).days > 240:
            continue
        what = ctx[:90]
        k = (d.isoformat(), kind)
        if k in seen:
            continue
        seen.add(k)
        evs.append({"date": d.isoformat(), "time": m.group(4) or "", "kind": kind, "what": what})
    return evs[:6]


def score(title, body):
    s, title, body = 0, title.lower(), body.lower()
    for pts, words in KEYWORDS.items():
        for w in words:
            w = w.lower()
            if w in title:
                s += pts
            elif w in body:
                s += max(pts - 1, 0)
    return 3 if s >= 6 else 2 if s >= 3 else 1


def price_of(lines):
    vals = []
    for l in lines:
        if "円" in l or "¥" in l:
            for a, b in PRICE_RE.findall(l):
                v = int((a or b).replace(",", ""))
                if 500 <= v <= 3_000_000:
                    vals.append(v)
    if not vals:
        return "Chưa ghi"
    lo, hi = min(vals), max(vals)
    return f"¥{lo:,}" if lo == hi else f"¥{lo:,} – ¥{hi:,}"


def short_of(title):
    t = re.split(r"[「『【(（]", title)[0].strip() or title
    return t[:18]


def parse(feed_bytes, today, full=True):
    root = ET.fromstring(feed_bytes)
    ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
    out, opened = [], 0
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip().split("?")[0]
        if not title or not link or any(k in title for k in SKIP):
            continue
        content = it.findtext("content:encoded", default="", namespaces=ns) or ""
        if not content and not full:
            try:
                pub = parsedate_to_datetime(it.findtext("pubDate") or "").date()
            except (TypeError, ValueError):
                pub = today
            if (today - pub).days > RECENT_DAYS or opened >= MAX_PAGES:
                continue
            opened += 1
            try:
                content = article_html(link)
                time.sleep(1)  # lịch sự với web
            except Exception as e:  # bài lỗi thì bỏ qua
                print("  bỏ qua", link, e)
                continue
        content = "<p>" + html.escape(title) + "</p>" + (content or it.findtext("description") or "")
        lines = text_lines(content)
        evs = events_from(lines, today)
        if not evs:
            continue
        body = " ".join(lines)
        lot = [l for l in lines if "抽選" in l][:3]
        out.append({
            "id": re.sub(r"[^a-z0-9-]", "", link.rstrip("/").rsplit("/", 1)[-1].lower())[:60] or str(abs(hash(link))),
            "name": title,
            "short": short_of(title),
            "price": price_of(lines),
            "level": score(title, body),
            "note": " / ".join(lot)[:200],
            "resale": "",
            "url": link,
            "q": short_of(title),
            "events": evs,
        })
    return out


def main():
    now = datetime.now(JST)
    today = now.date()
    new = []
    if len(sys.argv) > 1:  # test bằng file
        new = parse(Path(sys.argv[1]).read_bytes(), today)
    else:
        for src in SOURCES:
            try:
                got = parse(get(src["feed"]), today, src["full"])
                print(f"{src['name']}: {len(got)} bài có ngày")
                new += got
            except Exception as e:  # một nguồn lỗi thì các nguồn khác vẫn chạy
                print(f"{src['name']}: LỖI {e}")
    old = json.loads(DATA.read_text("utf-8")) if DATA.exists() else {"items": []}
    items = {i["id"]: i for i in old.get("items", [])}
    code_re = re.compile(r"\b[A-Z]{1,3}\d{3,5}-\d{3}\b")
    codes = {c: i["id"] for i in items.values() for c in code_re.findall(i["name"] + " " + i.get("note", ""))}
    for n in new:
        dup = next((codes[c] for c in code_re.findall(n["name"]) if codes.get(c, n["id"]) != n["id"]), None)
        if dup:  # cùng mã sản phẩm đã có từ nguồn khác: chỉ thêm sự kiện mới
            have = {(e["date"], e["kind"]) for e in items[dup]["events"]}
            if not items[dup].get("manual"):
                items[dup]["events"] += [e for e in n["events"] if (e["date"], e["kind"]) not in have]
            continue
        for c in code_re.findall(n["name"]):
            codes[c] = n["id"]
        if n["id"] in items:
            o = items[n["id"]]
            # giữ ghi chú tay (resale) nếu có, cập nhật phần còn lại
            n["resale"] = o.get("resale") or n["resale"]
            if o.get("manual"):
                continue
        items[n["id"]] = n
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    kept = [i for i in items.values() if any(e["date"] >= cutoff for e in i.get("events", []))]
    kept.sort(key=lambda i: min(e["date"] for e in i["events"]))
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps({"updated": now.strftime("%Y-%m-%d %H:%M"), "items": kept},
                               ensure_ascii=False, indent=1), "utf-8")
    print(f"{len(new)} bài có ngày, tổng {len(kept)} món trên lịch")


if __name__ == "__main__":
    main()
