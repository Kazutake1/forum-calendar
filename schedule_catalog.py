"""Read-only catalog of official two-month hall-schedule PDFs.

This does NOT OCR, extract, confirm or publish event rows. A PDF can become
a source of confirmed events only after its contents are independently checked.
"""
import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

CITY_HOST = "www.city.inazawa.aichi.jp"
MONTH_RE = re.compile(
    r"(?:(?P<era>令和)\s*(?P<reiwa>\d{1,2})年|(?P<western>20\d{2})年)?\s*"
    r"(?P<month>\d{1,2})月"
)

class AmbiguousSchedulePeriod(ValueError):
    pass

def parse_months(label):
    """Return consecutive YYYY-MM strings, handling December -> January.

    Never guess from today's month or an unrelated filename.
    """
    text = str(label or "")
    items = list(MONTH_RE.finditer(text))
    if len(items) != 2:
        raise AmbiguousSchedulePeriod("予定表の対象月が2つと特定できません")
    year = None
    result = []
    for match in items:
        explicit = (2018 + int(match["reiwa"]) if match["reiwa"] is not None
                    else int(match["western"]) if match["western"] is not None else None)
        month = int(match["month"])
        if not 1 <= month <= 12:
            raise AmbiguousSchedulePeriod("予定表の月が不正です")
        if explicit is not None:
            if not 2025 <= explicit <= 2035:
                raise AmbiguousSchedulePeriod("予定表の年が対象外です")
            year = explicit
        elif year is None:
            raise AmbiguousSchedulePeriod("予定表の年が不明です")
        elif result and month < int(result[-1][-2:]):
            year += 1
        result.append(f"{year:04d}-{month:02d}")
    a_year,a_month = map(int,result[0].split("-"))
    b_year,b_month = map(int,result[1].split("-"))
    expect = (a_year + (a_month==12), 1 if a_month==12 else a_month+1)
    if (b_year,b_month) != expect:
        raise AmbiguousSchedulePeriod("予定表の対象月が連続していません")
    return result

def extract_schedule_pdfs(html, page_url):
    """Enumerate every unambiguous official PDF, not only the page's first.

    Duplicate/overlapping months from multiple URLs are unsafe and rejected.
    """
    soup = BeautifulSoup(str(html), "html.parser")
    documents = []
    seen_urls = set()
    used_months = set()
    for anchor in soup.find_all("a", href=True):
        label = anchor.get_text(" ", strip=True)
        heading = anchor.find_previous("h2")
        heading_text = heading.get_text(" ", strip=True) if heading else ""
        if "催事予定表" not in label and "催事予定表" not in heading_text:
            continue
        url = urljoin(page_url, anchor["href"])
        parsed = urlparse(url)
        if (parsed.scheme != "https" or parsed.hostname != CITY_HOST or
                parsed.username or parsed.password or parsed.port or
                not parsed.path.lower().endswith(".pdf") or parsed.fragment):
            continue
        if url in seen_urls:
            continue
        # Prefer a distinct target label; heading is the fallback for links
        # labelled merely "PDF形式" or with no year.
        periods = []
        for text in (label, heading_text):
            try:
                periods = parse_months(text)
                break
            except AmbiguousSchedulePeriod:
                pass
        if not periods:
            continue
        if used_months.intersection(periods):
            raise AmbiguousSchedulePeriod("予定表の対象月が複数PDFに重複しています")
        seen_urls.add(url)
        used_months.update(periods)
        documents.append({"label": label or heading_text,
                          "source_url": url,
                          "months": periods})
    if not documents:
        raise AmbiguousSchedulePeriod("有効な催事予定表PDFを確認できません")
    # Old and new PDFs can coexist; the time order of HTML links is irrelevant.
    return sorted(documents,key=lambda d:d["months"][0])
