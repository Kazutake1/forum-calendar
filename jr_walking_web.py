#!/usr/bin/env python3
"""JR Central Sawayaka Walking web-source parser.

Uses JR Central's official course search API and official detail pages.
Only courses whose start station is exactly 稲沢 are returned.
If no Inazawa course is published, raise an exception so the caller keeps any
existing JR-derived data instead of deleting it on an uncertain/empty result.
"""
from datetime import date
import hashlib
import re
from urllib.parse import quote_from_bytes, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://walking.jr-central.co.jp/"
SEARCH_API = urljoin(BASE, "common/_api/course_search")
TARGET_STATION = "稲沢"
UA = "forum-calendar-auto-updater/2.0 (+GitHub Actions)"
ALLOWED_HOST = "walking.jr-central.co.jp"
MAX_DOWNLOAD = 10 * 1024 * 1024
MAX_REDIRECTS = 5
BROCHURE_MAX_DOWNLOAD = 32 * 1024 * 1024
HOME = urljoin(BASE, "index.html")


class NoJrCourse(RuntimeError):
    """A well-formed official search contains no target station."""


class JrSearchUnavailable(RuntimeError):
    """The official API refused access; no conclusion about courses."""


def _get(url, *, max_download=None):
    max_download = MAX_DOWNLOAD if max_download is None else max_download
    for redirects in range(MAX_REDIRECTS + 1):
        u = urlparse(url)
        if (u.scheme != "https" or u.hostname != ALLOWED_HOST
                or u.username is not None or u.password is not None
                or u.port not in (None, 443)):
            raise RuntimeError("JR東海の許可されたHTTPS URLではありません")
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30,
                         stream=True, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308):
            destination = r.headers.get("Location")
            r.close()
            if not destination or redirects == MAX_REDIRECTS:
                raise RuntimeError("JR東海のリダイレクトが不正または上限超過です")
            url = urljoin(url, destination)
            continue
        try:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(65536):
                if chunk:
                    data.extend(chunk)
                    if len(data) > max_download:
                        raise RuntimeError("JR東海レスポンスが大きすぎます")
            r._content = bytes(data)
            r._content_consumed = True
        except Exception:
            r.close()
            raise
        break
    ctype = r.headers.get("Content-Type", "").lower()
    if "text" in ctype or "json" in ctype or "javascript" in ctype:
        r.encoding = r.apparent_encoding or r.encoding
    return r


def _clean(value, limit=300):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _detail_time(detail_url):
    text = BeautifulSoup(_get(detail_url).text, "html.parser").get_text(" ", strip=True)
    m = re.search(r"スタート受付時間\s*(\d{1,2}:\d{2})\s*[～〜~\-－]\s*(\d{1,2}:\d{2})", text)
    if not m:
        return ""
    return f"{m.group(1)}〜{m.group(2)}"


def parse_jr_inazawa_walks():
    station_q = quote_from_bytes(TARGET_STATION.encode("shift_jis"))
    search_url = f"{SEARCH_API}?stname={station_q}"
    try:
        r = _get(search_url)
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code in (401, 403):
            raise JrSearchUnavailable(
                f"JR東海公式検索API HTTP {error.response.status_code}") from error
        raise
    try:
        payload = r.json()
    except Exception as e:
        raise RuntimeError("JR東海コース検索APIのJSON解析に失敗しました") from e

    rows = payload.get("result_list") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise RuntimeError("JR東海コース検索APIの形式が想定外です")

    if any(not isinstance(row, dict) or not isinstance(row.get("station_name"), str)
           or not _clean(row["station_name"]) for row in rows):
        raise RuntimeError("JR東海コース検索APIの駅名が不正です")
    if not any(_clean(row["station_name"], 50) == TARGET_STATION for row in rows):
        raise NoJrCourse("JR東海公式検索に稲沢駅スタートの公開コースなし（既存JRデータ維持）")
    verified = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if _clean(row.get("station_name"), 50) != TARGET_STATION:
            continue
        try:
            y = int(row.get("open_year"))
            m = int(row.get("open_month"))
            d = int(row.get("open_day"))
            event_date = date(y, m, d).isoformat()
        except Exception:
            continue

        detail_path = str(row.get("detail_page") or "")
        detail_url = urljoin(BASE, detail_path)
        parsed = urlparse(detail_url)
        if (parsed.scheme != "https" or parsed.hostname != ALLOWED_HOST
                or parsed.username is not None or parsed.password is not None
                or parsed.port not in (None, 443)
                or not re.fullmatch(r"/course/detail/[0-9]+(?:\.html)?", parsed.path)
                or parsed.query or parsed.fragment):
            continue

        title = _clean(row.get("title"), 240)
        if not title:
            continue

        # The list already certifies date, station and title. A detail-page
        # failure must not suppress the confirmed course or invent a time.
        try:
            detail_time = _detail_time(detail_url)
        except (requests.RequestException, RuntimeError, ValueError):
            detail_time = ""
        verified.append({
            "date": event_date,
            "hall": "JR稲沢駅",
            "venues": ["JR稲沢駅"],
            "time": detail_time,
            "title": f"JR東海 さわやかウォーキング「{title}」",
            "price": "",
            "source": "jr_walking",
            "official_url": detail_url,
            "source_type": "event_official",
            # The API row identifies the individual course, even if its linked
            # detail page cannot be retrieved. Attribute fields to the actual
            # response, not to an uninspected page.
            "source_url": search_url,
            "source_verified": True,
            "event_specific": True,
            "verified_fields": ["date", "title", "hall"] + (["time"] if detail_time else []),
            "field_sources": {
                **{field: {"source_type": "event_official", "source_url": search_url,
                           "verified": True, "event_specific": True}
                   for field in ("date", "title", "hall", "official_url")},
                **({"time": {"source_type": "event_official", "source_url": detail_url,
                             "verified": True, "event_specific": True}} if detail_time else {}),
            },
        })

    if not verified:
        raise RuntimeError("JR東海公式Webに稲沢駅スタートの公開コースなし（既存JRデータ維持）")

    deduped = {}
    for e in verified:
        deduped[(e["date"], e["title"], e["official_url"])] = e
    return list(deduped.values()), SEARCH_API


def discover_brochure_review(previous=None):
    """Find the current public brochure, hash it, and require visual review.

    Never interpret an image-only brochure as a confirmed empty course list.
    No OCR, automated PDF event extraction, or access restriction bypass.
    """
    soup = BeautifulSoup(_get(HOME).text, "html.parser")
    links = set()
    for a in soup.find_all("a", href=True):
        if "パンフレット" not in a.get_text(" ", strip=True):
            continue
        url = urljoin(HOME, a["href"])
        p = urlparse(url)
        if (p.scheme == "https" and p.hostname == ALLOWED_HOST
                and p.username is None and p.password is None
                and p.port in (None, 443) and not p.query and not p.fragment
                and re.fullmatch(r"/_pdf/[A-Za-z0-9_.-]+\.pdf", p.path)):
            links.add(url)
    if len(links) != 1:
        raise RuntimeError("JR東海公式パンフレットを一意に確認できません")
    url = links.pop()
    payload = _get(url, max_download=BROCHURE_MAX_DOWNLOAD).content
    if not payload.startswith(b"%PDF-") or len(payload) < 100:
        raise RuntimeError("JR東海公式パンフレットのPDF形式が不正です")
    digest = hashlib.sha256(payload).hexdigest()
    previous = previous if isinstance(previous, dict) else {}
    return {
        "status": "review_required",
        "source_url": url,
        "sha256": digest,
        "changed": previous.get("sha256") != digest,
        "reason": "公式検索API取得不可。パンフレット原本の稲沢駅スタート行を目視確認する必要があります",
    }
