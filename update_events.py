#!/usr/bin/env python3
import hashlib, json, re, unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from event_integrity import same_performance, combine_performance, normalize_title, source_rank, field_provenance, time_parts
from jr_walking_web import parse_jr_inazawa_walks, NoJrCourse, JrSearchUnavailable, discover_brochure_review
from bs4 import BeautifulSoup, NavigableString

ROOT = Path(__file__).resolve().parent
EVENTS_FILE = ROOT / "events.json"
META_FILE = ROOT / "update-meta.json"
DEFAULT_SCHEDULE_PAGE = "https://www.city.inazawa.aichi.jp/ica/0000004875.html"
DEFAULT_EVENT_GUIDE = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
ICA_HOME = "https://www.city.inazawa.aichi.jp/ica/index.html"
SITE_MAP = "https://www.city.inazawa.aichi.jp/sitemap.html"
ALLOWED_HOSTS = {"www.city.inazawa.aichi.jp","www.inazawa-kankou.jp","inazawa-kankou.jp"}
CITY_EVENT_LIST = "https://www.city.inazawa.aichi.jp/event2d/event_list.php?ev=2&mon={mon}&page={page}"
TOURISM_EVENTS = "https://www.inazawa-kankou.jp/archives/category/event"
PARK_NAME = "文化の丘公園"
JR_WALK_HOME = "https://walking.jr-central.co.jp/index.html"
JR_INAZAWA = "JR稲沢駅"
UA = "forum-calendar-auto-updater/2.0 (+GitHub Actions)"
MAX_DOWNLOAD = 25 * 1024 * 1024
MAX_REDIRECTS = 5
JST = timezone(timedelta(hours=9))


def jst_today():
    return datetime.now(JST).date()
HALLS = {"大ホール", "中ホール", "小ホール"}

VENUE_CORRECTIONS = {
    "食品衛生責任者養成講習会": "小ホール",
    "稲沢まつり": "その他",
}

EVENT_CORRECTIONS = {
    "APF VISIONARY TRYOUT CUP 2026": {
        "title": "APF VISIONARY CUP 2026",
        "official_url": "https://apf.fitness/contest/apf%E5%90%8D%E5%8F%A4%E5%B1%8B%E5%A4%A7%E4%BC%9A/",
    },
    "APF VISIONARY CUP 2026": {
        "title": "APF VISIONARY CUP 2026",
        "official_url": "https://apf.fitness/contest/apf%E5%90%8D%E5%8F%A4%E5%B1%8B%E5%A4%A7%E4%BC%9A/",
    },
}

# These are individually verified identity corrections, not same-day/hall guesses.
# Source: the official city guide, checked 2026-11-08. The 2027-01-23
# performer is also listed on https://www.bungiku.com/.
REVIEWED_GUIDE_IDENTITIES = (
    ("2026-11-05", "小ホール", "Morning Classic Vol.3", "モーニングクラシックVol.3"),
    ("2026-11-15", "中ホール",
     "音楽家の集い Vol.113 峰岸桂子＆ルイス・サルトール「ラテンの魅力」",
     "音楽家の集いVol.113「ラテンの魅力 峰岸桂子＆ルイス・サルトール」"),
    ("2027-01-23", "小ホール", "春風亭朝枝独演会", "古今亭文菊独演会"),
    # Independently reviewed 2026-11-30 guide candidates: same date, hall,
    # work/program; keep old ticket details and all change-history aliases.
    ("2027-02-27", "中ホール",
     "音楽家の集い Vol.115 パクスコーラス モーツァルト／レクイエム",
     "音楽家の集い2026「モーツァルト レクイエムニ短調K.626」"),
    # Reviewed against the city and orchestra listings on 2026-12-02.
    ("2027-03-18", "小ホール", "Morning Classic Vol.4",
     "モーニングクラシックVol.4「コントラバスアンサンブル」"),
    ("2027-03-22", "大ホール",
     "ワンコインコンサートスペシャル 音楽三昧「ドイツ編」",
     "ワンコインコンサートスペシャル「音楽三昧」～ドイツ編～"),
)

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def clean(s, limit=240):
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(s or ""))
    return re.sub(r"\s+", " ", s.replace("\u3000", " ")).strip()[:limit]

def is_non_event_guide_notice(title):
    """Return True for recruitment/notice headings, not actual performances."""
    t=clean(title,240)
    return bool(re.search(r"募集(?:中|します|しています|受付中|要項|[（(][^）)]*[）)]|のお知らせ|について|[!！。.]*)\s*$",t))

def is_stale_event_guide_notice(event):
    sources=str(event.get("source") or "").split("+")
    return "event_guide" in sources and is_non_event_guide_notice(event.get("title",""))

def get(url):
    """Validate each HTTPS redirect destination before issuing that request."""
    for redirects in range(MAX_REDIRECTS + 1):
        parsed = urlparse(url)
        if (parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS
                or parsed.username is not None or parsed.password is not None):
            raise RuntimeError(f"許可されていない取得先: {url}")
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30,
                         stream=True, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308):
            destination = r.headers.get("Location")
            r.close()
            if not destination or redirects == MAX_REDIRECTS:
                raise RuntimeError("リダイレクト先が不明または上限超過")
            url = urljoin(url, destination)
            continue
        try:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(65536):
                if chunk:
                    data.extend(chunk)
                    if len(data) > MAX_DOWNLOAD:
                        raise RuntimeError("取得ファイルが大きすぎます")
            r._content = bytes(data)
            r._content_consumed = True
        except Exception:
            r.close()
            raise
        break
    # Some source servers return Japanese HTML as text/html without a charset.
    # requests then defaults to ISO-8859-1, which mojibakes Japanese and breaks
    # title/link matching. Prefer an explicit charset, otherwise use requests'
    # content-based apparent encoding for textual responses. Binary files such
    # as PDFs are left untouched.
    ctype = (r.headers.get("Content-Type") or "").lower()
    if "text/" in ctype or "html" in ctype or "xml" in ctype:
        explicit = re.search(r"charset\s*=\s*['\"]?([^;\s'\"]+)", ctype, re.I)
        if explicit:
            r.encoding = explicit.group(1)
        else:
            detected = r.apparent_encoding
            if detected:
                r.encoding = detected
    return r

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

def load_required_events(path):
    """Never replace a missing/corrupt/empty saved event dataset."""
    try: data=json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"保存済みイベントを読み込めません。更新を停止: {path}") from exc
    if not isinstance(data,list) or not data:
        raise RuntimeError(f"保存済みイベントが空または配列ではありません。更新を停止: {path}")
    for item in data:
        if (not isinstance(item,dict) or not isinstance(item.get("date"),str)
            or not valid_date(item["date"]) or not isinstance(item.get("title"),str)
            or len(item["title"].strip())<2 or not isinstance(item.get("hall"),str)
            or not item["hall"].strip()):
            raise RuntimeError(f"保存済みイベントに不正データ。更新を停止: {path}")
    return data

def valid_date(s):
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except Exception:
        return False

def sanitize_event(e):
    out = {"date": clean(e.get("date"),10),"hall":clean(e.get("hall"),24),"time":clean(e.get("time"),40),"title":clean(e.get("title"),240),"price":clean(e.get("price"),100)}
    event_fix=EVENT_CORRECTIONS.get(out["title"])
    if event_fix:
        out["title"]=clean(event_fix.get("title") or out["title"],240); e={**e}
        if event_fix.get("official_url"): e["official_url"]=event_fix["official_url"]
    corrected_hall=VENUE_CORRECTIONS.get(out["title"])
    if corrected_hall: out["hall"]=corrected_hall; e={**e,"venues":[corrected_hall]}
    venues=e.get("venues")
    if isinstance(venues,list): out["venues"]=[clean(v,40) for v in venues if clean(v,40)]
    elif out["hall"]: out["venues"]=[out["hall"]]
    if e.get("source"): out["source"]=clean(e.get("source"),32)
    if e.get("official_url"):
        u=clean(e.get("official_url"),500); pu=urlparse(u)
        if pu.scheme=="https" and pu.hostname and not any(ch in u for ch in ['"',"'","<",">"]): out["official_url"]=u
    for name in ("event_id","performance_id","source_type","source_url","source_verified","verified_fields","event_specific","field_sources","review_conflicts","opening_time_sources","previous_titles","official_change_history"):
        if name in e: out[name]=e[name]
    for name in ("date","title","hall","time","price","official_url"):
        for suffix in ("_source_type","_source_url","_source_verified","_event_specific"):
            key_name=name+suffix
            if key_name in e: out[key_name]=e[key_name]
    if not valid_date(out["date"]) or len(out["title"])<2: return None
    return out

def key(e): return (e.get("date",""),normalize_title(e.get("title","")))
def dedupe(events):
    """Merge only independently confirmed matching performances."""
    result=[]; groups={}
    for raw in events:
        item=sanitize_event(raw)
        if not item: continue
        k=key(item)
        matches=[i for i in groups.get(k,[]) if same_performance(result[i],item)]
        if len(matches)==1:
            i=matches[0]; result[i]=combine_performance(result[i],item)
        else:
            groups.setdefault(k,[]).append(len(result)); result.append(item)
    return sorted(result,key=lambda e:(e["date"],str(e.get("time") or ""),e["title"]))
def ym(e): return e.get("date","")[:7]

def page_is_valid(url,kind):
    try:
        r=get(url); soup=BeautifulSoup(r.text,"html.parser")
        h1=clean(soup.find("h1").get_text(" ",strip=True) if soup.find("h1") else "",200)
        title=clean(soup.title.get_text(" ",strip=True) if soup.title else "",200); text=f"{h1} {title}"
        if kind=="schedule": return "ホール催事予定表" in text
        if kind=="events":
            if "コンサート" in text and "イベント" in text: return True
            return len(soup.find_all(["h2","h3"],string=re.compile("財団|開催日")))>=2
    except Exception: return False
    return False

def candidate_score(text,kind):
    t=clean(text,200)
    if kind=="schedule":
        if t=="ホール催事予定表": return 100
        if "ホール催事予定表" in t: return 80
        return 0
    if "イベント一覧を見る" in t: return 100
    if "コンサート" in t and "イベント" in t: return 95
    if t in {"イベント","イベント案内"}: return 50
    return 0

def discover_page(kind,preferred):
    if preferred and page_is_valid(preferred,kind): return preferred,"fixed"
    candidates={}
    for hub in (ICA_HOME,SITE_MAP):
        try:
            r=get(hub); soup=BeautifulSoup(r.text,"html.parser")
            for a in soup.find_all("a",href=True):
                score=candidate_score(a.get_text(" ",strip=True),kind)
                if not score: continue
                href=urljoin(hub,a["href"]); u=urlparse(href)
                if u.scheme!="https" or u.hostname not in ALLOWED_HOSTS: continue
                if "/ica/" in u.path: score+=10
                candidates[href]=max(score,candidates.get(href,0))
        except Exception: continue
    for url,_score in sorted(candidates.items(),key=lambda x:x[1],reverse=True):
        if page_is_valid(url,kind): return url,"discovered"
    raise RuntimeError(f"{kind}ページの自動探索に失敗しました")

def find_schedule_pdfs(schedule_page):
    """Discover ALL official two-month PDFs, including December -> January."""
    from schedule_catalog import extract_schedule_pdfs
    return extract_schedule_pdfs(get(schedule_page).text, schedule_page)


def find_schedule_pdf(schedule_page):
    """Legacy single-PDF caller: select newest, never the oldest on the page."""
    newest=find_schedule_pdfs(schedule_page)[-1]
    return newest["label"],newest["source_url"]


def infer_year_months(label,pdf_url):
    m=re.search(r"令和\s*(\d+)年\s*(\d+)月.*?(\d+)月",label)
    if m: return 2018+int(m.group(1)),[int(m.group(2)),int(m.group(3))]
    m=re.search(r"(20\d{2})(\d{2})-(\d{2})",pdf_url)
    if m: return int(m.group(1)),[int(m.group(2)),int(m.group(3))]
    n=datetime.now(JST); return n.year,[n.month]

def _guide_section_text(heading):
    """Read labeled sections until the next event h2, not until the next h3."""
    sections = {"date": [], "time": [], "hall": [], "fallback": []}
    active = "fallback"
    for node in heading.next_elements:
        if getattr(node, "name", None) == "h2":
            break
        if getattr(node, "name", None) in ("h3", "h4"):
            label = clean(node.get_text(" ", strip=True), 80)
            if label == "開催日":
                active = "date"
            elif label in ("時間", "開催時間", "開演時間"):
                active = "time"
            elif label in ("開催場所", "会場"):
                active = "hall"
            else:
                active = "fallback"
            continue
        if not isinstance(node, NavigableString):
            continue
        if node.parent is heading or node.parent.name in ("script", "style", "noscript"):
            continue
        value = clean(str(node), 240)
        if value:
            sections[active].append(value)
    return {key: " ".join(value) for key, value in sections.items()}


def _guide_dates(text):
    dates = set()
    for found in re.finditer(
        r"(?:(?:令和\s*(\d{1,2})年)|(20\d{2})年)\s*(\d{1,2})月\s*(\d{1,2})日",
        text,
    ):
        era, gregorian, month, day = found.groups()
        year = 2018 + int(era) if era else int(gregorian)
        value = f"{year:04d}-{int(month):02d}-{int(day):02d}"
        if valid_date(value):
            dates.add(value)
    return dates


def _guide_time(text):
    """Return (time, unambiguous), keeping explicitly labeled door times."""
    text = unicodedata.normalize("NFKC", text)
    clock = r"(午前|午後)?\s*(\d{1,2})時\s*(?:(\d{1,2})分)?"

    def format_clock(match):
        period, hour, minute = match.groups()
        h, m = int(hour), int(minute or 0)
        if (h > 12 if period else h > 23) or m > 59:
            return None
        if period == "午後" and h < 12:
            h += 12
        if period == "午前" and h == 12:
            h = 0
        return f"{h:02d}:{m:02d}"

    doors = []
    door_notes = list(re.finditer(r"\(\s*開場[^)]*\)", text))
    if len(door_notes) > 1:
        return "", False
    for note in door_notes:
        # An explicitly undecided door time does not invalidate a known start.
        if re.fullmatch(r"\(\s*開場\s*:?\s*未定\s*\)", note.group()):
            continue
        match = re.fullmatch(r"\(\s*開場\s*:?\s*" + clock + r"\s*\)", note.group())
        if not match or not (door := format_clock(match)):
            return "", False
        doors.append(door)
    text = re.sub(r"\(\s*開場[^)]*\)", "", text)
    if re.search(r"開場\s*:?\s*" + clock, text):
        return "", False
    found = list(re.finditer(clock, text))
    if not found:
        return "", not doors
    if len(found) > 2:
        return "", False
    times = [format_clock(match) for match in found]
    if any(value is None for value in times):
        return "", False
    if doors and doors[0] > times[0]:
        return "", False
    if len(times) == 1:
        return (f"開場{doors[0]}／開演{times[0]}" if doors else times[0] + "〜"), True
    between = text[found[0].end():found[1].start()]
    if re.fullmatch(r"\s*[〜～~－-]\s*", between) and times[0] <= times[1]:
        return (f"開場{doors[0]}／開演{times[0]}／終演{times[1]}" if doors
                else times[0] + "〜" + times[1]), True
    return "", False


def _supplement_verified_guide_time(current, candidate):
    """Keep verified doors/end for a repeated single start with no new doors.

    Return None for an ambiguous or different performance. Explicit new doors
    remain authoritative; an old door is never carried over to a changed start.
    """
    old = unicodedata.normalize("NFKC", str(current.get("time") or ""))
    new = unicodedata.normalize("NFKC", str(candidate.get("time") or ""))
    old_pair = re.fullmatch(
        r"開場\s*(\d{1,2}:\d{2})\s*/\s*開演\s*(\d{1,2}:\d{2})"
        r"(?:\s*(?:/\s*終演\s*(\d{1,2}:\d{2})|\(\s*終演\s*(\d{1,2}:\d{2})\s*\)))?",
        old)
    new_range = re.fullmatch(
        r"(?:開演\s*)?(\d{1,2}:\d{2})\s*(?:[〜~\-]\s*(\d{1,2}:\d{2})?)?", new)
    if not old_pair or not new_range or source_rank(current, "time") < 2:
        return None
    old_starts, old_doors = time_parts(old)
    new_starts, new_doors = time_parts(new)
    if not (len(old_starts) == len(old_doors) == len(new_starts) == 1
            and not new_doors and old_starts == new_starts
            and old_doors[0] <= old_starts[0]):
        return None
    new_end = new_range.group(2)
    if not new_end:
        return current["time"]
    h, m = map(int, new_end.split(":"))
    if h >= 24 or m >= 60:
        return None
    new_end = f"{h:02d}:{m:02d}"
    if new_end < old_starts[0]:
        return None
    return f"開場{old_doors[0]}／開演{old_starts[0]}（終演{new_end}）"


def parse_event_guide(event_guide):
    """Conservatively parse one-date, one-hall, one-performance city notices."""
    response = get(event_guide)
    soup = BeautifulSoup(response.text, "html.parser")
    events = []
    today = jst_today()
    for heading in soup.find_all("h2"):
        title = clean(heading.get_text(" ", strip=True))
        title = re.sub(r"^[〖【][^〗】]{1,60}[〗】]\s*", "", title)
        title = re.sub(r"[（(](?:チケット発売中|発売中|販売中|完売御礼|完売)[）)]\s*$", "", title).strip()
        # Strip only trailing ticket-sale notices, not dates in titles.
        title = re.sub(r"[（(]\s*(?:[0-9０-９]{1,2}\s*[/／]\s*[0-9０-９]{1,2}|"
                       r"[0-9０-９]{1,2}\s*月\s*[0-9０-９]{1,2}\s*日)"
                       r"\s*発売開始\s*[）)]\s*$", "", title).strip()
        if not title or is_non_event_guide_notice(title):
            continue
        sections = _guide_section_text(heading)
        date_text = sections["date"] or sections["fallback"]
        hall_text = sections["hall"] or sections["fallback"]
        time_text = sections["time"] or sections["fallback"]
        dates = _guide_dates(date_text)
        halls = [hall for hall in sorted(HALLS) if hall in hall_text]
        # Several days, several halls and several start times require event-level
        # matching; never turn one of those into an invented single performance.
        if len(dates) != 1 or len(halls) != 1:
            continue
        event_date = next(iter(dates))
        event_day = datetime.strptime(event_date, "%Y-%m-%d").date()
        if not today - timedelta(days=45) <= event_day <= today + timedelta(days=420):
            continue
        time, unambiguous = _guide_time(time_text)
        if not unambiguous:
            continue
        events.append({
            "date": event_date, "hall": halls[0], "time": time,
            "title": title, "price": "", "source": "event_guide",
            # Keep the published event's specific official_url intact; this
            # listing page is provenance, not an individual organizer link.
            "source_type": "city_event_guide", "source_url": event_guide,
            "source_verified": True,
            "verified_fields": ["date", "title", "hall"] + (["time"] if time else []),
        })
    return dedupe(events)


def _reviewed_guide_identity(saved, candidate):
    for date, hall, previous, official in REVIEWED_GUIDE_IDENTITIES:
        if saved.get("date") != date or saved.get("hall") != hall:
            continue
        if candidate.get("date") != date or candidate.get("hall") != hall:
            continue
        titles = [saved.get("title"), *(saved.get("previous_titles") or [])]
        if (normalize_title(official) == normalize_title(candidate.get("title"))
                and any(normalize_title(previous) == normalize_title(title) for title in titles)):
            return True
    return False


# Explicitly reviewed aliases for the second PDF period. The schedule ID
# alone is not sufficient: require the reviewed date, venue and both titles.
FUTURE_GUIDE_IDENTITIES = (
    ("schedule-12-10", "2026-12-13", "大ホール",
     "劇団四季　コーラスライン", "劇団四季「コーラスライン」"),
    ("schedule-01-05", "2027-01-10", "中ホール",
     "音楽家の集いVol.114「尾髙詩音里＆新庄龍馬デュオリサイタル」",
     "音楽家の集いVol.114「尾髙詩音里＆新庄龍馬デュオリサイタル」"),
    ("schedule-01-14", "2027-01-23", "小ホール",
     "稲沢市民寄席　古今亭文菊独演会", "古今亭文菊独演会"),
)


def _verified_guide_identity(row, current, candidate):
    if str(row.get("date", "")).startswith(("2026-12", "2027-01")):
        # An old auto-record alias cannot certify a different schedule row.
        if same_performance(row, candidate):
            return True
        return any(
            row.get("id") == identity and row.get("date") == day
            and candidate.get("date") == day and row.get("hall") == hall
            and candidate.get("hall") == hall
            and normalize_title(row.get("title")) == normalize_title(scheduled)
            and normalize_title(candidate.get("title")) == normalize_title(official)
            for identity, day, hall, scheduled, official in FUTURE_GUIDE_IDENTITIES
        )
    # Preserve the existing, already-reviewed October/November behavior.
    return (same_performance(row, candidate)
            or _reviewed_guide_identity(current, candidate)
            or normalize_title(row.get("title")) == normalize_title(candidate["title"]))


def reconcile_official_guide(saved, candidates, manual=(), verified=(), checked_at=""):
    """Apply newer confirmed official guide fields only to proven event identities.

    A single same-date/hall record is NOT proof that its title or performer
    refers to the same performance. Keep those cases for source-level review.
    """
    if not isinstance(saved, list) or not isinstance(candidates, list):
        raise ValueError("公式イベント案内のデータ形式が不正です")
    updated = [dict(record) for record in saved]
    accepted = []
    review = []
    counts = {}
    for candidate in candidates:
        slot = (candidate.get("date"), candidate.get("hall"))
        counts[slot] = counts.get(slot, 0) + 1

    def hold(candidate, reason, competing):
        review.append({
            "date": candidate["date"], "hall": candidate["hall"],
            "title": candidate["title"], "time": candidate.get("time", ""),
            "reason": reason, "source_url": candidate["source_url"],
            "existing": [
                {"title": e.get("title", ""), "time": e.get("time", "")}
                for e in competing
            ],
            "checked_at": checked_at,
        })

    for candidate in candidates:
        url = str(candidate.get("source_url") or "")
        parsed = urlparse(url)
        if (candidate.get("source_type") != "city_event_guide"
                or candidate.get("source_verified") is not True
                or parsed.scheme != "https"
                or parsed.hostname != "www.city.inazawa.aichi.jp"):
            hold(candidate, "公式出典を確認できません", [])
            continue
        slot = (candidate["date"], candidate["hall"])
        matching_slot = [(i, e) for i, e in enumerate(updated)
                         if (e.get("date"), e.get("hall")) == slot]
        manual_slot = [e for e in manual if (e.get("date"), e.get("hall")) == slot]
        verified_slot = [e for e in verified
                         if (e.get("date"), e.get("hall")) == slot
                         and e.get("source_confirmed") is True]
        if counts[slot] != 1:
            hold(candidate, "公式案内の同日同会場に複数候補があります",
                 [e for _, e in matching_slot])
            continue

        matches = [
            (i, e) for i, e in matching_slot
            if (same_performance(e, candidate)
                or (len(matching_slot) == 1 and
                    normalize_title(e.get("title")) == normalize_title(candidate["title"]))
                or _reviewed_guide_identity(e, candidate))
        ]
        if len(matches) != 1 and matching_slot:
            hold(candidate, "既存情報との同一公演を特定できません",
                 [e for _, e in matching_slot])
            continue
        if len(matches) > 1:
            hold(candidate, "複数の既存公演が一致します", [e for _, e in matches])
            continue

        if matches:
            index, current = matches[0]
            # A separately verified individual artist/organizer page outranks
            # the shared city listing. Never downgrade its certified fields.
            if any(
                source_rank(current, field) > source_rank(candidate, field)
                for field in ("date", "title", "hall", "time")
            ):
                hold(candidate, "個別公演公式の確認済み情報を維持します", [current])
                continue
            # Do not overwrite manual events: separate overlay may be an
            # independently ticketed performance on the same stage/day.
            if any(not same_performance(e, candidate) for e in manual_slot):
                hold(candidate, "手動イベントとの同一性を確認できません", manual_slot)
                continue
            if verified_slot and not all(
                _verified_guide_identity(row, current, candidate)
                for row in verified_slot
            ):
                hold(candidate, "照合済み予定表との同一性を確認できません", verified_slot)
                continue

            next_record = dict(current)
            evidence = dict(next_record.get("field_sources") or {})
            changes = []
            for field in ("title", "hall", "time"):
                if field not in candidate.get("verified_fields", []):
                    continue
                newer = candidate.get(field)
                if not newer:
                    continue
                previous = next_record.get(field)
                if field == "time":
                    supplemented = _supplement_verified_guide_time(current, candidate)
                    if supplemented is not None:
                        if supplemented == previous:
                            evidence[field] = field_provenance(current, field)
                            continue
                        # The new source verifies the end; the saved evidence
                        # verifies the retained door. Do not conflate them.
                        newer = supplemented
                        next_record["opening_time_sources"] = (
                            current.get("opening_time_sources")
                            or [field_provenance(current, field)])
                    elif previous != newer:
                        # New explicit doors or a changed start supersede the
                        # earlier opening-time evidence.
                        next_record.pop("opening_time_sources", None)
                if previous != newer:
                    changes.append({"field": field, "previous": previous or "",
                                    "official": newer, "source_url": url,
                                    "checked_at": checked_at})
                    if field == "title":
                        aliases = list(next_record.get("previous_titles") or [])
                        if previous and previous not in aliases:
                            aliases.append(previous)
                        next_record["previous_titles"] = aliases
                    next_record[field] = newer
                evidence[field] = {
                    "source_type": "city_event_guide", "source_url": url,
                    "verified": True, "event_specific": False,
                }
            if changes:
                next_record["official_change_history"] = (
                    list(next_record.get("official_change_history") or []) + changes
                )
            next_record["field_sources"] = evidence
            next_record["source_type"] = "city_event_guide"
            next_record["source_url"] = url
            next_record["source_verified"] = True
            next_record["verified_fields"] = list(candidate["verified_fields"])
            tokens = [part for part in str(current.get("source") or "").split("+") if part]
            if "event_guide" not in tokens:
                tokens.append("event_guide")
            next_record["source"] = "+".join(tokens)
            updated[index] = next_record
            accepted.append(next_record)
        else:
            if manual_slot or verified_slot:
                hold(candidate, "手動・照合済み予定表との重複を確認できません",
                     manual_slot + verified_slot)
                continue
            # No same-slot record in the protected data sources.
            updated.append(dict(candidate))
            accepted.append(candidate)
    return updated, accepted, review


def month_add(dt,n): return dt.year+(dt.month-1+n)//12,(dt.month-1+n)%12+1

def expand_dates_from_text(text):
    today=jst_today(); candidates=[]; fragments=re.split(r"[。\n\r]|(?=開催日時)|(?=開催日)|(?=日時)|(?=とき)",text); labeled=[f for f in fragments if re.search(r"(開催日時|開催日|日時|とき)",f)]
    for frag in labeled[:12]:
        frag=re.split(r"(更新日|掲載日|申込|申し込み|募集|締切|受付期間|販売期間)",frag,maxsplit=1)[0]; full=[]
        for y,m,d in re.findall(r"(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日",frag):
            try: full.append(datetime(int(y),int(m),int(d)).date())
            except ValueError: pass
        for ry,m,d in re.findall(r"令和\s*(\d+)年\s*(\d{1,2})月\s*(\d{1,2})日",frag):
            try: full.append(datetime(2018+int(ry),int(m),int(d)).date())
            except ValueError: pass
        if len(full)>=2:
            a,b=full[0],full[1]; candidates.extend((a+timedelta(days=i) for i in range((b-a).days+1)) if 0<=(b-a).days<=14 else full)
        else: candidates.extend(full)
        base=re.search(r"(?:(20\d{2})年|令和\s*(\d+)年)\s*(\d{1,2})月\s*(\d{1,2})日",frag)
        if base:
            y=int(base.group(1)) if base.group(1) else 2018+int(base.group(2))
            m=int(base.group(3))
            # Handle 17日（土曜）、10月18日 and 17日、18日.
            for extra in re.finditer(r"(?:\s*[（(][^（）()]{0,12}[）)])?\s*(?:・|、|,|及び|と)\s*(?:(\d{1,2})月\s*)?(\d{1,2})日",frag[base.end():]):
                try: candidates.append(datetime(y,int(extra.group(1) or m),int(extra.group(2))).date())
                except ValueError: pass
    return sorted(set(d for d in candidates if today-timedelta(days=45)<=d<=today+timedelta(days=420)))[:20]

def parse_time_from_text(text):
    m=re.search(r"(午前|午後)?\s*(\d{1,2})時(?:\s*(\d{1,2})分)?\s*[〜～\-]\s*(午前|午後)?\s*(\d{1,2})時(?:\s*(\d{1,2})分)?",text)
    if not m: return ""
    def cv(ap,h,mi):
        h=int(h); mi=int(mi or 0)
        if ap=="午後" and h<12: h+=12
        if ap=="午前" and h==12: h=0
        return f"{h:02d}:{mi:02d}"
    return f"{cv(m.group(1),m.group(2),m.group(3))}〜{cv(m.group(4),m.group(5),m.group(6))}"

def park_event_from_page(url,source):
    r=get(url); soup=BeautifulSoup(r.text,"html.parser"); text=clean(soup.get_text(" ",strip=True),12000)
    h1=soup.find("h1"); title=clean(h1.get_text(" ",strip=True) if h1 else (soup.title.get_text(" ",strip=True) if soup.title else ""),240)
    if not title or title in {"イベントカレンダー","イベント"}: return []
    # The city reuses this official page for the multi-venue festival each year.
    festival=(title=="稲沢まつり" and urlparse(url).hostname=="www.city.inazawa.aichi.jp" and urlparse(url).path=="/0000000913.html")
    if not festival and PARK_NAME not in text: return []
    if festival:
        # Read the overall dates, not the subsequent individual venue schedules.
        date_section=re.search(r"開催日\s*(.*?)\s*開催時間",text)
        time_section=re.search(r"開催時間\s*(.*?)\s*開催場所",text)
        if not date_section: return []
        dates=expand_dates_from_text("開催日 "+date_section.group(1))
        time=parse_time_from_text(time_section.group(1)) if time_section else ""
        venue="その他"
    else:
        dates=expand_dates_from_text(text)
        time=parse_time_from_text(text)
        venue=PARK_NAME
    today=jst_today(); dates=[d for d in dates if today-timedelta(days=45)<=d<=today+timedelta(days=420)]; price="無料" if "入場無料" in text or "入場料：なし" in text or "入場料:なし" in text else ""
    return [{"date":d.strftime("%Y-%m-%d"),"hall":venue,"venues":[venue],"time":time,"title":title,"price":price,"source":source,"official_url":url,"source_type":"city_event_calendar" if source=="city_event_calendar" else "other","source_url":url,"source_verified":source=="city_event_calendar","event_specific":source=="city_event_calendar","verified_fields":["date","title"]+(["hall"] if venue in text else [])+(["time"] if time else [])+(["price"] if price else [])} for d in dates]

def parse_city_park_events():
    today=jst_today(); seen=set(); events=[]; pages_ok=0
    for offset in range(13):
        y,m=month_add(datetime(today.year,today.month,1),offset); mon=f"{y:04d}{m:02d}"
        for page in range(1,6):
            url=CITY_EVENT_LIST.format(mon=mon,page=page)
            try: r=get(url); pages_ok+=1
            except Exception: break
            soup=BeautifulSoup(r.text,"html.parser"); links=[]
            for a in soup.find_all("a",href=True):
                href=urljoin(url,a["href"]); u=urlparse(href)
                if u.hostname!="www.city.inazawa.aichi.jp" or not re.fullmatch(r"/0{0,6}\d+\.html",u.path): continue
                if href not in seen: seen.add(href); links.append(href)
            if not links and page>1: break
            for href in links:
                try: events.extend(park_event_from_page(href,"city_event_calendar"))
                except Exception: continue
            if len(links)<8: break
    return dedupe(events),pages_ok

def parse_tourism_park_events():
    seen=set(); events=[]; pages_ok=0
    for page in range(1,4):
        url=TOURISM_EVENTS if page==1 else f"{TOURISM_EVENTS}/page/{page}"
        try: r=get(url); pages_ok+=1
        except Exception: break
        soup=BeautifulSoup(r.text,"html.parser")
        for a in soup.find_all("a",href=True):
            href=urljoin(url,a["href"]); u=urlparse(href)
            if u.hostname not in {"www.inazawa-kankou.jp","inazawa-kankou.jp"} or not re.fullmatch(r"/archives/\d+/?",u.path) or href in seen: continue
            seen.add(href)
            try: events.extend(park_event_from_page(href,"tourism"))
            except Exception: continue
    return dedupe(events),pages_ok

def verified_schedule_lock():
    """Protect visually checked months from count-only OCR replacement.

    The browser renders the verified JSON as a separate overlay. This lock
    prevents a later automated run from replacing the same months with raw OCR.
    A changed PDF is reported for review instead of guessed into confirmed data.
    """
    path=ROOT / "verified_schedule.json"
    if not path.exists(): return {}, ""
    data=json.loads(path.read_text(encoding="utf-8"))
    rows=data.get("events",[])
    if (data.get("schema_version")!=1 or len(rows)!=58 or
        sum(e.get("date","").startswith("2026-10") for e in rows)!=28 or
        sum(e.get("date","").startswith("2026-11") for e in rows)!=30 or
        not all(e.get("source_confirmed") is True and
                e.get("source_pdf_sha256")==data.get("source_pdf_sha256") for e in rows)):
        raise ValueError("照合済み予定表の形式が不正です")
    return {"2026-10", "2026-11"}, data["source_pdf_sha256"]


def verified_schedule_locks():
    """Every independently checked PDF period is protected by its own SHA."""
    old_months,old_sha=verified_schedule_lock()
    locked={month:old_sha for month in old_months}
    next_file=ROOT/"verified_schedule_2026_12_2027_01.json"
    if next_file.exists():
        data=json.loads(next_file.read_text(encoding="utf-8"))
        rows=data.get("events",[])
        sha=data.get("source_pdf_sha256")
        if (data.get("schema_version")!=1 or
            data.get("months")!=["2026-12","2027-01"] or
            not isinstance(sha,str) or
            not re.fullmatch(r"[0-9a-f]{64}",sha) or
            len(rows)!=45 or
            sum(e.get("date","").startswith("2026-12") for e in rows)!=24 or
            sum(e.get("date","").startswith("2027-01") for e in rows)!=21 or
            not all(e.get("source_confirmed") is True and
                    e.get("source_pdf_sha256")==sha and
                    e.get("source_url")==data.get("source_url")
                    for e in rows)):
            raise ValueError("12月・1月の確認済み催事予定表の形式が不正です")
        locked["2026-12"]=sha
        locked["2027-01"]=sha
    return locked


def load_verified_guide_rows():
    """Load both protected schedule periods before reconciling the city guide.

    Missing or malformed verified input must not be interpreted as an empty
    period. Keep the independent schedule JSON files unchanged.
    """
    paths = ("verified_schedule.json", "verified_schedule_2026_12_2027_01.json")
    for name in paths:
        if not (ROOT / name).is_file():
            raise ValueError("照合済み予定表がありません: " + name)
    locks = verified_schedule_locks()
    if set(locks) != {"2026-10", "2026-11", "2026-12", "2027-01"}:
        raise ValueError("照合済み予定表の対象月が不正です")
    rows = []
    for name in paths:
        data = json.loads((ROOT / name).read_text(encoding="utf-8"))
        period = data["events"]
        if not isinstance(period, list) or any(
            not isinstance(e, dict) or not valid_date(e.get("date"))
            or e.get("hall") not in HALLS or not isinstance(e.get("title"), str)
            or not e["title"].strip() or e.get("source_confirmed") is not True
            for e in period
        ):
            raise ValueError("照合済み予定表のイベント形式が不正です")
        rows.extend(period)
    return rows


def main():
    old=dedupe(load_required_events(EVENTS_FILE)); old=[e for e in old if not is_stale_event_guide_notice(e)]; old_meta=load_json(META_FILE,{}); run_at=now_iso(); notes=[]; guide=[]; schedule=[]; park=[]; jr_walk=[]; schedule_trusted=False; target_yms=set(); source_success=False; forum_success=False; park_success=False; jr_success=False
    previous_urls=old_meta.get("resolved_urls") or {}; event_guide_pref=previous_urls.get("events") or DEFAULT_EVENT_GUIDE; schedule_page_pref=previous_urls.get("schedule") or DEFAULT_SCHEDULE_PAGE; event_guide=event_guide_pref; schedule_page=schedule_page_pref
    try: event_guide,mode=discover_page("events",event_guide_pref); notes.append(f"イベント案内URL: {mode} {event_guide}")
    except Exception as e: notes.append(f"イベント案内URL探索失敗: {clean(e,180)}")
    try: schedule_page,mode=discover_page("schedule",schedule_page_pref); notes.append(f"催事予定表URL: {mode} {schedule_page}")
    except Exception as e: notes.append(f"催事予定表URL探索失敗: {clean(e,180)}")
    guide_reviews=[]
    try:
        candidates=parse_event_guide(event_guide)
        manual=json.loads((ROOT / "manual_events.json").read_text(encoding="utf-8"))
        verified=load_verified_guide_rows()
        if not isinstance(manual,list) or not isinstance(verified,list):
            raise ValueError("既存の手動・照合済みイベントを確認できません")
        old,guide,guide_reviews=reconcile_official_guide(
            old,candidates,manual,verified,run_at)
        if guide_reviews:
            notes.append(f"公式イベント案内: 同一性未確認の{len(guide_reviews)}件を保留（詳細はguide_review_candidates）")
        if guide:
            source_success=True;forum_success=True
            notes.append(f"公式イベント案内: 安全に採用した{len(guide)}件")
        else: notes.append("公式イベント案内: 確実に統合できる構造化イベント0件")
    except Exception as e: notes.append(f"公式イベント案内取得失敗: {clean(e,180)}")
    # 催事予定表OCRは無効です。新しい月は目視照合済みの原本だけを採用します。
    schedule_pdf_review=None
    schedule_pdf_periods=[]
    schedule_review_candidates=[]
    try:
        catalog=find_schedule_pdfs(schedule_page)
        locked=verified_schedule_locks()
        locked_months=set(locked)
        covered_locked=set()
        for source in catalog:
            months=set(source["months"])
            entry={"months":source["months"],"label":clean(source["label"],160),
                   "source_url":source["source_url"]}
            protected=months & locked_months
            pending=months - locked_months
            expected_values={locked[m] for m in protected}
            if (protected and pending) or len(expected_values)>1:
                # A file claiming both protected and new months is ambiguous.
                # Never extrapolate an old baseline onto an unverified period.
                entry["status"]="period_overlap_review"
                notes.append("催事予定表の新旧月が混在し、照合を保留: "+
                             ", ".join(source["months"]))
                schedule_pdf_periods.append(entry)
                continue
            try:
                pdf=get(source["source_url"]).content
                if not pdf.startswith(b"%PDF-") or len(pdf)<100:
                    raise ValueError("公式PDFの内容が不正です")
                digest=hashlib.sha256(pdf).hexdigest()
                entry["sha256"]=digest
                if protected:
                    covered_locked.update(protected)
                    expected_sha=next(iter(expected_values))
                    old_period=protected.issubset({"2026-10","2026-11"})
                    if digest==expected_sha:
                        if old_period:
                            schedule_pdf_review={
                                "status":"unchanged",
                                "source_url":source["source_url"],
                                "baseline_sha256":expected_sha,
                                "current_sha256":digest,
                                "changed_count":0,"changed_rows":[]}
                        entry["status"]="verified_unchanged"
                        notes.append("確認済み催事予定表は変更なし: "+
                                     ", ".join(sorted(protected)))
                        source_success=True;forum_success=True
                    elif not old_period:
                        # Future PDF rows are pinned, but no image-cell baseline
                        # has been approved for this different PDF layout.
                        # Preserve all 45 rows and require independent review.
                        entry["status"]="verified_changed_requires_review"
                        entry["baseline_sha256"]=expected_sha
                        notes.append("12月以降の確認済み催事予定表PDFに変更あり（自動上書きせず再照合）: "+
                                     ", ".join(sorted(protected)))
                    else:
                        entry["status"]="verified_changed_requires_review"
                        try:
                            from schedule_pdf_diff import compare_against_pinned
                            schedule_pdf_review=compare_against_pinned(pdf)
                            schedule_pdf_review["source_url"]=source["source_url"]
                            if schedule_pdf_review["status"]=="rows_changed":
                                notes.append("確認済み催事予定表に変更候補"+
                                             str(schedule_pdf_review["changed_count"])+
                                             "行（詳細はschedule_pdf_review）")
                            elif schedule_pdf_review["status"]=="pdf_changed_no_row_changes":
                                notes.append("確認済み催事予定表PDFは更新されましたが、58行の表示は同じです")
                            else:
                                notes.append("確認済み催事予定表の構造が変更され、再照合が必要です")
                        except Exception as error:
                            schedule_pdf_review={
                                "status":"layout_review",
                                "reason":clean(error,160),
                                "source_url":source["source_url"],
                                "baseline_sha256":expected_sha,
                                "current_sha256":digest}
                            notes.append("確認済み催事予定表の変更を安全に比較できません")
                else:
                    # A new month has not been visually confirmed.
                    # Image-based PDFs cannot be converted into certified
                    # performances without independent source inspection.
                    entry["status"]="awaiting_verification"
                    review={"months":source["months"],
                            "source_url":source["source_url"],
                            "source_sha256":digest,
                            "reason":"催事予定表の新しい対象月は原本照合前のため保留"}
                    schedule_review_candidates.append(review)
                    notes.append("新しい催事予定表の照合待ち: "+", ".join(source["months"]))
                    source_success=True
            except Exception as error:
                entry["status"]="fetch_failed"
                entry["reason"]=clean(error,160)
                notes.append("催事予定表PDFの取得・検証失敗: "+
                             ", ".join(source["months"])+
                             "（既存データ保持）")
            schedule_pdf_periods.append(entry)
        if locked and covered_locked != locked_months:
            notes.append("旧版の確認済み催事予定表は取得できない月も保護します: "+
                         ", ".join(sorted(locked_months-covered_locked)))
    except Exception as error:
        notes.append("催事予定表確認失敗: "+clean(error,180))
    try:
        city_park,checked=parse_city_park_events()
        park.extend(city_park)
        park_success=park_success or checked>0
        source_success=source_success or checked>0
        notes.append(f"文化の丘公園（市公式） {len(city_park)}件 / カレンダー{checked}ページ確認")
    except Exception as e: notes.append(f"文化の丘公園（市公式）取得失敗: {clean(e,180)}")
    try: tourism_park,checked=parse_tourism_park_events(); park.extend(tourism_park); park_success=park_success or checked>0; source_success=source_success or checked>0; notes.append(f"文化の丘公園（観光協会） {len(tourism_park)}件 / {checked}ページ確認")
    except Exception as e: notes.append(f"文化の丘公園（観光協会）取得失敗: {clean(e,180)}")
    park=dedupe(park)
    jr_review={"status":"fetch_failed"}
    try:
        jr_walk,_jr_source=parse_jr_inazawa_walks()
        jr_success=True; source_success=True
        jr_review={"status":"api_ok","source_url":_jr_source,"count":len(jr_walk)}
        notes.append(f"JR東海さわやかウォーキング（稲沢駅スタート） {len(jr_walk)}件")
    except NoJrCourse:
        jr_success=True; source_success=True
        jr_review={"status":"no_match","count":0}
        notes.append("JR東海公式検索: 稲沢駅スタート該当なし（既存JRデータ維持）")
    except JrSearchUnavailable as error:
        prior=old_meta.get("jr_walking_review")
        try:
            jr_review=discover_brochure_review(prior)
            jr_review["api_error"]=clean(error,120)
            notes.append("JR東海公式検索取得不可。公式パンフレット"+
                         ("更新検知・" if jr_review["changed"] else "")+
                         "原本照合待ち（既存JRデータ維持）")
        except Exception as e:
            jr_review={"status":"fetch_failed","api_error":clean(error,120),
                       "reason":clean(e,180)}
            if isinstance(prior,dict) and prior.get("sha256"):
                jr_review["sha256"]=prior["sha256"]
                jr_review["source_url"]=prior.get("source_url","")
            notes.append("JR東海さわやかウォーキング取得失敗: "+clean(e,180))
    except Exception as e:
        jr_review["reason"]=clean(e,180)
        notes.append(f"JR東海さわやかウォーキング取得失敗: {clean(e,180)}")
    base=old
    if schedule_trusted: base=[e for e in base if not (ym(e) in target_yms and e.get("hall") in HALLS)]; base.extend(schedule)
    # A successful page request (or some parsed events) does not prove that all
    # city calendar pages and individual event pages were read. Never remove old
    # park events based on a partial/empty scrape; add independently found ones.
    # A cancellation or deletion needs separately confirmed event-level evidence.
    if any(PARK_NAME in (e.get("venues") or [e.get("hall")]) and
           any(s in str(e.get("source") or "") for s in ("city_event_calendar","tourism"))
           for e in old):
        notes.append("文化の丘公園: 既存イベントは保持（収集結果だけでは削除を判断しません）")
    base.extend(park)
    # Only event-specific identity permits a merge; an omitted course is
    # not a cancellation. Keep unrelated, missing and historic JR records.
    for candidate in jr_walk:
        identity=[i for i,e in enumerate(base)
                  if e.get("date")==candidate.get("date")
                  and e.get("hall")==JR_INAZAWA
                  and e.get("official_url")==candidate.get("official_url")]
        if len(identity)==1:
            i=identity[0]
            base[i]=combine_performance(base[i],candidate)
        elif not identity:
            base.append(candidate)
        else:
            notes.append("JR東海: 同一公式URLの既存候補が複数のため統合保留")
    merged=dedupe(base)
    if not merged: merged=old
    last_success=run_at if source_success else old_meta.get("last_successful_source_at") or old_meta.get("updated_at") or ""; last_forum=run_at if forum_success else old_meta.get("last_successful_forum_at") or old_meta.get("last_successful_source_at") or old_meta.get("updated_at") or ""; last_park=run_at if park_success else old_meta.get("last_successful_park_at") or ""; status="ok" if forum_success else ("partial" if source_success else "fallback")
    EVENTS_FILE.write_text(json.dumps(merged,ensure_ascii=False,indent=2),encoding="utf-8"); jst=timezone(timedelta(hours=9)); META_FILE.write_text(json.dumps({"status":status,"updated_at":run_at,"updated_at_jst":datetime.now(jst).strftime("%Y/%m/%d %H:%M"),"last_successful_source_at":last_success,"last_successful_forum_at":last_forum,"last_successful_park_at":last_park,"event_count":len(merged),"schedule_replaced":schedule_trusted,"guide_review_candidates":guide_reviews,"schedule_pdf_review":schedule_pdf_review,"schedule_pdf_periods":schedule_pdf_periods,"schedule_review_candidates":schedule_review_candidates,"jr_walking_review":jr_review,"notes":notes,"resolved_urls":{"events":event_guide,"schedule":schedule_page},"sources":[schedule_page,event_guide,"https://www.city.inazawa.aichi.jp/event2d/event_list.php?ev=2","https://www.inazawa-kankou.jp/archives/category/event",JR_WALK_HOME]},ensure_ascii=False,indent=2),encoding="utf-8"); print("\n".join(notes)); print(f"events: {len(old)} -> {len(merged)}; status={status}")

if __name__=="__main__":
    raise SystemExit("update_events.py の直接実行は無効です。update_events_no_ocr.py を使用してください。")
