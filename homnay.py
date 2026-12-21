"""Gom tin phát hành (giày, đồ thời trang, đồ 転売) từ fullress, uptodate.tokyo, yakkun-fashion, tenbailabo cho trang docs/hom-nay/.

Chạy: python homnay.py   -> cập nhật docs/releases.json (giữ tin cũ, chỉ mở bài mới).
Chỉ dùng thư viện chuẩn của Python.
"""
import sys, os, re, json, html, hashlib, time, datetime
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36'}
JST = datetime.timezone(datetime.timedelta(hours=9))
SOURCES = {
    'fullress': ('https://www.fullress.com/feed/', 'class="postContents"'),
    'uptodate': ('https://uptodate.tokyo/feed/', 'class="entry-content'),
    'yakkun':   ('https://yakkun-fashion.jp/feed/', 'class="entry-content"'),
    'tenbai':   ('https://tenbailabo.com/feed/', 'class="entry-content"'),
}
SKIP_TITLE = re.compile(r'RESALE LAB|オンラインサロン|コミュニティ')   # bài quảng cáo, không phải món hàng
END_MARK = re.compile(r'※受付中・受付前を上に|addtoany|related-posts|snsFollow|class="entry-meta|id="comments"|widgetArchive|footer-contents')
NS = {'content': 'http://purl.org/rss/1.0/modules/content/'}


def get(url, binary=False):
    for i in range(3):
        try:
            b = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read()
            return b if binary else b.decode('utf-8', 'ignore')
        except Exception as e:
            err = e
            time.sleep(2)
    raise err


def clean_url(u):
    return re.sub(r'\?utm_[^#]*', '', u.strip())


def text_of(h):
    h = re.sub(r'<(script|style|noscript)\b.*?</\1>', ' ', h, flags=re.S | re.I)
    h = re.sub(r'<br\s*/?>|</p>|</li>|</h\d>|</div>', '\n', h, flags=re.I)
    t = html.unescape(re.sub(r'<[^>]+>', ' ', h))
    t = t.replace('\u3000', ' ')
    return re.sub(r'[ \t]+', ' ', t)


def body_of(page, start):
    i = page.find(start)
    if i < 0:
        return ''
    rest = page[i:]
    m = END_MARK.search(rest, 200)
    return text_of(rest[:m.start() if m else 30000])[:12000]


def zen2han(s):
    return s.translate(str.maketrans('０１２３４５６７８９／：，', '0123456789/:,'))


def mkdate(y, m, d, ref):
    try:
        if y is None:
            y = ref.year
            dt = datetime.date(y, m, d)
            if (dt - ref).days < -60:          # bài cuối năm nói tháng 1 -> năm sau
                dt = datetime.date(y + 1, m, d)
            return dt
        return datetime.date(y, m, d)
    except ValueError:
        return None


DATE_RE = re.compile(r'(?:(20\d\d)\s*[年/]\s*)?(\d{1,2})\s*(?:月\s*(\d{1,2})\s*日|/(\d{1,2}))(?!\d)')


def find_dates(s, ref):
    out = []
    for m in DATE_RE.finditer(zen2han(s)):
        y = int(m.group(1)) if m.group(1) else None
        mo = int(m.group(2)); d = int(m.group(3) or m.group(4))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        dt = mkdate(y, mo, d, ref)
        if dt and -40 <= (dt - ref).days <= 400:
            out.append((m.start(), dt))
    return out


KEY_RE = re.compile(r'発売|販売|抽選|予約|受注|リストック|再販|RAFFLE|ローンチ|LAUNCH', re.I)


def release_dates(title, body, ref):
    """Ngày phát hành: ưu tiên ngày trong tiêu đề, sau đó ngày gần chữ 発売/販売/抽選 trong bài."""
    ds = [d for _, d in find_dates(title, ref)]
    if not ds:
        t = zen2han(body)
        for pos, d in find_dates(t, ref):
            if KEY_RE.search(t[max(0, pos - 40):pos + 40]):
                ds.append(d)
            if len(ds) >= 6:
                break
    seen, res = set(), []
    for d in ds:
        if d not in seen:
            seen.add(d); res.append(d.isoformat())
    return sorted(res)[:6]


def month_only(title):
    m = re.search(r'(20\d\d)\s*年\s*(\d{1,2}月|春|夏|秋|冬|[A-Z]{2}シーズン|\d\dFW|\d\dSS)\s*(?:頃)?\s*発売予定', zen2han(title))
    if m:
        return m.group(1) + ' ' + m.group(2)
    m = re.search(r'(\d\d(?:FW|SS))シーズンに発売予定', title)
    return m.group(1) if m else ''


PRICE_RE = [
    re.compile(r'(?:価格|定価|税込)[^\d¥￥\n]{0,12}[¥￥]\s*([\d,]{3,9})'),
    re.compile(r'[¥￥]\s*([\d,]{3,9})'),
    re.compile(r'([\d,]{3,9})\s*円\s*[（(]?税込'),
    re.compile(r'([\d,]{4,9})\s*円'),
]


def find_price(body):
    t = zen2han(body)
    for r in PRICE_RE:
        for m in r.finditer(t):
            v = int(m.group(1).replace(',', '') or 0)
            if 500 <= v <= 3000000:
                return v
    return None


def kind_of(title, has_date):
    t = title
    if re.search(r'抽選|RAFFLE|ラッフル', t, re.I): return '抽選'
    if re.search(r'【SALE|セール|\d+\s*[%％&]\s*(OFF|オフ)|祭', t, re.I): return 'Sale'
    if re.search(r'先行予約|受注|予約', t): return 'Đặt trước'
    if re.search(r'リストック|再販|再入荷|restock', t, re.I): return 'Bán lại'
    if not has_date and re.search(r'リーク|匂わす|噂|模様|確定との|登場か', t): return 'Tin đồn'
    if re.search(r'発売|販売|ローンチ', t): return 'Phát hành'
    return 'Tin tức'


def brand_guess(title, cats):
    b = ['NIKE','JORDAN','Supreme','adidas','New Balance','ASICS','Salomon','HOKA','On','Vans','Converse','PUMA','Reebok','KITH','Stussy','BEAMS','The North Face','Crocs','UGG','Levi','Champion','BAPE','Palace','Off-White','Travis Scott','sacai','COMME des GARCONS','Dr.Martens','Onitsuka Tiger','Mizuno','Clarks','Birkenstock','Pokemon']
    found = [x for x in b if re.search(r'(?<![A-Za-z])' + re.escape(x) + r'(?![a-z])', title, re.I)]
    if 'JORDAN' in found and 'NIKE' not in found: found.insert(0, 'NIKE')
    return found[:3]


NOT_SHOP = re.compile(r'未定|コレクション\s*発売$|^発売$|楽天市場|ヤフーショッピング|Yahoo!?オークション|ヤフオク|Amazon|StockX|メルカリ|セカンドストリート|スニーカーダンク|SNKRDUNK|で探す|Rakuten|^Yahoo!?$|HOT ITEM|Follow|Twitter|Instagram|フォロー|コチラ|スポンサー')


def _clean(l):
    l = re.sub(r'^.*?販売方法\s*▼?', '', l)
    l = re.sub(r'^[\s・●◆■▼▶\-‐–—*]+', '', l).strip(' 　:：')
    return re.sub(r'\s+', ' ', l)[:90]


def shops_of(src, body):
    """Bán ở đâu: cửa hàng / web bán / nơi 抽選, đọc từ bài."""
    if src == 'tenbai':
        return tenbai_shops(body)
    lines = [l.strip() for l in body.split('\n') if l.strip()]
    out = []
    def add(l):
        l = _clean(l)
        if 2 <= len(l) and not NOT_SHOP.search(l) and l not in out:
            out.append(l)
    # 1) Mục "取り扱い店舗" / "販売店舗" / "取扱店" / "販売方法": lấy các dòng ngay sau đó
    for i, l in enumerate(lines):
        if re.search(r'取り?扱い?店舗|販売店舗|取扱店|販売方法|抽選情報/RAFFLE|発売店舗|オンラインリンク', l):
            for m in lines[i + 1:i + 16]:
                if re.search(r'その他のショップ|で探す$|最新情報|スタイルコード|カラー:|販売価格|発売予定日|商品名|スポンサー', m):
                    break
                if len(m) <= 90:
                    add(m)
            if out:
                break
    # 2) Câu kiểu "... にて先行予約/発売/抽選/販売" hoặc "...で発売"
    t = ' '.join(lines)
    for m in re.finditer(r'([^。、\n]{2,45}?)\s*(?:にて|で(?=(?:先行)?(?:発売|販売|抽選|予約|受注)))([^。、\n]{0,30})', t):
        place = m.group(1)
        place = re.split(r'より|から|は|、|\d+日\s*[（(].[)）]', place)[-1]
        act = re.match(r'[^、。,]{0,20}(?:発売|販売|抽選|予約|受注|受付)', m.group(2))
        if act and 2 <= len(place.strip()) <= 40:
            add(place.strip() + ' ' + act.group(0).strip())
    return out[:8]


def souba_of(points):
    """Giá メルカリ (相場) bài ghi cho chính món này, lấy từ mục 要点; bỏ dòng nói về hàng cũ/tham khảo."""
    for l in points:
        l = zen2han(l)
        if re.search(r'過去|参考|当時|以前|前回|昨年', l):
            continue
        m = re.search(r'相場.*?約\s*([\d,]{4,9})\s*円', l)
        if m:
            v = int(m.group(1).replace(',', ''))
            if 500 <= v <= 5000000:
                return v
    return None


def tenbai_shops(body):
    """Mục 発売店舗・抽選情報 của tenbailabo: "受付中 <shop>" rồi dòng ngày/cách bán."""
    lines = [l.strip() for l in body.split('\n') if l.strip()]
    out = []
    for i, l in enumerate(lines):
        m = re.match(r'(受付中|受付前|受付終了|終了)\s*(.+)', l)
        if m:
            nxt = ''
            if not re.search(r'\d{1,2}/\d{1,2}', m.group(2)) and i + 1 < len(lines) and re.search(r'\d{1,2}/\d{1,2}', lines[i + 1]):
                nxt = ' ' + lines[i + 1]
            v = (m.group(2) + nxt + ('（終了）' if '終了' in m.group(1) else ''))[:90]
            if v not in out:
                out.append(v)
    return out[:8]


def points_of(body):
    """Mục "この記事の要点" của tenbailabo: vài dòng tóm tắt (ngày, giá, 相場)."""
    lines = [l.strip() for l in body.split('\n') if l.strip()]
    for i, l in enumerate(lines):
        if 'この記事の要点' in l:
            out = []
            for m in lines[i + 1:i + 6]:
                if re.search(r'抽選・予約[:：]|店舗を見る', m):
                    break
                out.append(m[:160])
            return out
    return []


DATA = Path(__file__).parent / 'docs' / 'releases.json'
KEEP_DAYS = 150   # bỏ tin đăng quá số ngày này mà ngày bán đã qua


def main():
    pages = int(sys.argv[sys.argv.index('--pages') + 1]) if '--pages' in sys.argv else 1
    old = []
    if DATA.exists():
        old = json.loads(DATA.read_text(encoding='utf-8')).get('items', [])
    have = {x['id'] for x in old}
    out = []
    for src, (feed, start) in SOURCES.items():
        items = []
        for p in range(1, pages + 1):
            try:
                x = get(feed + ('' if p == 1 else f'?paged={p}'))
                items += ET.fromstring(x.encode('utf-8')).findall('channel/item')
            except Exception as e:
                print(f'! {src} trang {p}: {e}', file=sys.stderr)
                break
        for it in items:
            link = clean_url(it.findtext('link') or '')
            if not link:
                continue
            id_ = src[:2] + hashlib.sha1(link.encode()).hexdigest()[:14]
            if id_ in have:
                continue
            have.add(id_)
            title = html.unescape(it.findtext('title') or '').strip()
            if src == 'tenbai' and SKIP_TITLE.search(title):
                continue
            try:
                pub = parsedate_to_datetime(it.findtext('pubDate')).astimezone(JST)
            except Exception:
                pub = datetime.datetime.now(JST)
            cats = [c.text for c in it.findall('category') if c.text]
            try:
                page = get(link)
            except Exception as e:
                print(f'! {link}: {e}', file=sys.stderr)
                continue
            body = body_of(page, start)
            if not body:
                body = text_of(it.findtext('content:encoded', namespaces=NS) or it.findtext('description') or '')
            og = re.search(r'property="og:image"\s+content="([^"]+)"', page) or re.search(r'content="([^"]+)"\s+property="og:image"', page)
            img = og.group(1) if og and og.group(1).startswith('https://') else ''
            dates = release_dates(title, body, pub.date())
            out.append({
                'id': id_, 'src': src, 'title': title, 'url': link,
                'pub': pub.isoformat(timespec='minutes'),
                'dates': dates, 'when': month_only(title),
                'price': find_price(body), 'kind': kind_of(title, bool(dates)),
                'brands': brand_guess(title, cats), 'cats': cats[:6], 'img': img,
                'shops': shops_of(src, body),
            })
            if src == 'tenbai':
                pts = points_of(body)
                more = [d.isoformat() for _, d in find_dates(' '.join(pts[:1]), pub.date())]
                out[-1]['dates'] = sorted(set(dates + more))[:6]
                out[-1]['points'] = pts
                out[-1]['souba'] = souba_of(pts)
            time.sleep(0.5)
    # Bổ sung "bán ở đâu" cho tin cũ chưa có
    n = 0
    for x in old:
        if 'shops' in x or n >= 150:
            continue
        try:
            page = get(x['url'])
            x['shops'] = shops_of(x['src'], body_of(page, SOURCES[x['src']][1]))
            n += 1
            time.sleep(0.3)
        except Exception as e:
            print(f"! {x['url']}: {e}", file=sys.stderr)
    today = datetime.datetime.now(JST).date()
    cut_pub = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    cut_day = (today - datetime.timedelta(days=14)).isoformat()
    keep = [x for x in old if x['pub'] >= cut_pub or any(d >= cut_day for d in x.get('dates', []))]
    allx = sorted(out + keep, key=lambda x: x['pub'], reverse=True)
    DATA.write_text(json.dumps({'updated': datetime.datetime.now(JST).strftime('%Y-%m-%d %H:%M'), 'items': allx},
                               ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'Xong: {len(out)} tin mới, tổng {len(allx)} tin -> {DATA}')


if __name__ == '__main__':
    main()
