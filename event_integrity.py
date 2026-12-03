"""Conservative identity/provenance rules for automatic event updates.

A calendar event (title/date) can contain several independently ticketed
performances. Unknown time or a door-opening time is NOT proof of identity.
Corrections to conflicting performances require reviewed IDs/evidence.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

POLICY_PATH = Path(__file__).with_name("event-policy.json")


def _load_policy() -> dict:
    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("イベント出典ポリシーを読み込めません") from exc
    if policy.get("schema_version") != 1:
        raise RuntimeError("イベント出典ポリシーのschema_versionが不正です")
    if not isinstance(policy.get("city_host"), str) or not policy["city_host"]:
        raise RuntimeError("イベント出典ポリシーのcity_hostが不正です")
    for key in ("x_hosts", "merge_fields", "manual_source_types", "source_groups"):
        if not isinstance(policy.get(key), list) or not policy[key]:
            raise RuntimeError(f"イベント出典ポリシーの{key}が不正です")
    for group in policy["source_groups"]:
        if (not isinstance(group, dict) or not isinstance(group.get("rank"), int)
                or not isinstance(group.get("source_types"), list) or not group["source_types"]):
            raise RuntimeError("イベント出典ポリシーのsource_groupsが不正です")
    return policy


EVENT_POLICY = _load_policy()
CITY_HOST = EVENT_POLICY["city_host"]
X_HOSTS = frozenset(EVENT_POLICY["x_hosts"])
FIELDS = tuple(EVENT_POLICY["merge_fields"])
MANUAL_SOURCE_TYPES = frozenset(EVENT_POLICY["manual_source_types"])
SOURCE_GROUPS = tuple(EVENT_POLICY["source_groups"])

def _group_source_types(name: str) -> frozenset[str]:
    for group in SOURCE_GROUPS:
        if group.get("name") == name:
            return frozenset(group["source_types"])
    raise RuntimeError(f"イベント出典ポリシーに{name}グループがありません")

CITY_SOURCE_TYPES = frozenset(
    kind for group in SOURCE_GROUPS if CITY_HOST in group.get("hosts", [])
    for kind in group["source_types"]
)


def normalize_title(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    return re.sub(r'[\s\u3000「」『』【】（）()・.,。,:：!?！？"\'“”‘’]+', "", text)


def time_parts(value: object) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return (start times, door times); do not mistake doors for starts."""
    text = unicodedata.normalize("NFKC", str(value or "")).replace("：", ":")
    clock = r"(\d{1,2}):(\d{2})"
    def extract(pattern: str) -> tuple[str, ...]:
        result = []
        for match in re.finditer(pattern, text):
            h, m = int(match.group(1)), int(match.group(2))
            if h < 24 and m < 60:
                value = f"{h:02d}:{m:02d}"
                if value not in result:
                    result.append(value)
        return tuple(result)
    starts = extract(r"(?:開演|開始)\s*" + clock)
    doors = extract(r"開場\s*" + clock)
    if not starts:
        leading = re.match(r"^\s*" + clock + r"(?!\s*開場)", text)
        if leading:
            h, m = map(int, leading.groups())
            if h < 24 and m < 60:
                starts = (f"{h:02d}:{m:02d}",)
                # Slash-delimited two showtimes, unlike a start/end range.
                if "/" in text:
                    starts = extract(clock)
    return starts, doors


def venue_names(e: dict) -> set[str]:
    places = e.get("venues")
    if isinstance(places, list) and places:
        return {v.strip() for v in places if isinstance(v, str) and v.strip()}
    place = e.get("hall")
    return {place.strip()} if isinstance(place, str) and place.strip() else set()


def same_source_record(a: dict, b: dict) -> bool:
    """Recognize an exact record re-read from the same source.

    This is deliberately stricter than event identity: date, normalized title,
    venue set, time, source label and source URL must all match. It prevents a
    time-unknown notice from being appended on every automatic update without
    merging distinct showtimes.
    """
    if a.get("date") != b.get("date") or normalize_title(a.get("title")) != normalize_title(b.get("title")):
        return False
    if venue_names(a) != venue_names(b) or not venue_names(a):
        return False
    if str(a.get("time") or "").strip() != str(b.get("time") or "").strip():
        return False
    source_a = str(a.get("source") or a.get("source_type") or "").strip()
    source_b = str(b.get("source") or b.get("source_type") or "").strip()
    if not source_a or source_a != source_b:
        return False
    url_a = str(a.get("source_url") or a.get("official_url") or "").strip()
    url_b = str(b.get("source_url") or b.get("official_url") or "").strip()
    return bool(url_a and url_a == url_b)


def same_performance(a: dict, b: dict) -> bool:
    if a.get("date") != b.get("date") or normalize_title(a.get("title")) != normalize_title(b.get("title")):
        return False
    if not (venue_names(a) & venue_names(b)):
        return False
    # JR course links identify individual courses; identical titles and start
    # reception times, or the same station-search URL, cannot override them.
    if "JR稲沢駅" in venue_names(a) and "JR稲沢駅" in venue_names(b):
        url_a = str(a.get("official_url") or "").strip()
        url_b = str(b.get("official_url") or "").strip()
        if url_a and url_b and url_a != url_b:
            return False
    if same_source_record(a, b):
        return True
    id_a, id_b = a.get("performance_id"), b.get("performance_id")
    if id_a and id_b:
        return id_a == id_b  # Reviewed stable IDs can identify corrected times.
    starts_a, doors_a = time_parts(a.get("time"))
    starts_b, doors_b = time_parts(b.get("time"))
    if len(starts_a) == len(starts_b) == 1:
        return starts_a == starts_b
    if starts_a or starts_b:
        return bool(a.get("time")) and a.get("time") == b.get("time")
    if doors_a and doors_b:
        return doors_a == doors_b
    # Even two missing times are not proof, unless they refer to one exact URL.
    if not a.get("time") and not b.get("time"):
        return bool(id_a and id_b and id_a == id_b)
    return False


def field_provenance(e: dict, field: str) -> dict:
    stored = e.get("field_sources")
    if isinstance(stored, dict) and isinstance(stored.get(field), dict):
        return dict(stored[field])
    kind = e.get(f"{field}_source_type") or e.get("source_type") or e.get("source") or "other"
    url = e.get(f"{field}_source_url") or e.get("source_url") or e.get("official_url") or ""
    verified = e.get(f"{field}_source_verified", e.get("source_verified", False)) is True
    allowed = e.get("verified_fields")
    if isinstance(allowed, list) and field not in allowed: verified = False
    specific = e.get(f"{field}_event_specific", e.get("event_specific", False)) is True
    return {"source_type": kind, "source_url": url, "verified": verified, "event_specific": specific}

def manual_source_valid(e: dict) -> bool:
    """Validate the top-level source contract for a manual event."""
    kind = str(e.get("source_type") or "")
    if kind not in MANUAL_SOURCE_TYPES:
        return False
    try:
        parsed = urlparse(str(e.get("source_url") or ""))
    except (TypeError, ValueError):
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    if kind == "x":
        return parsed.hostname in X_HOSTS
    if kind in CITY_SOURCE_TYPES:
        return e.get("source_verified") is True and parsed.hostname == CITY_HOST
    return True


def source_rank(e: dict, field: str) -> int:
    """Return the verified source rank defined in event-policy.json."""
    info = field_provenance(e, field)
    if info.get("verified") is not True:
        return 0
    try:
        parsed = urlparse(info.get("source_url") or "")
        if parsed.scheme != "https" or not parsed.hostname:
            return 0
    except (TypeError, ValueError):
        return 0
    kind = str(info.get("source_type") or "")
    host = parsed.hostname
    for group in SOURCE_GROUPS:
        if kind not in group["source_types"]:
            continue
        if group.get("require_event_specific") is True and info.get("event_specific") is not True:
            continue
        hosts = group.get("hosts")
        if isinstance(hosts, list) and hosts and host not in hosts:
            continue
        forbidden = group.get("forbidden_hosts")
        if isinstance(forbidden, list) and host in forbidden:
            continue
        return int(group["rank"])
    return 0

def city_verified(e: dict, field: str) -> bool:
    info = field_provenance(e, field)
    try: host = urlparse(info.get("source_url") or "").hostname
    except (TypeError, ValueError): return False
    return host == CITY_HOST and source_rank(e, field) >= 2

def single_time_components(value):
    """Parse only explicit, unambiguous single-performance clock formats."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    clock = r"\d{1,2}:\d{2}"
    match = re.fullmatch(
        rf"(?:開場\s*(?P<door>{clock})\s*/\s*)?"
        rf"(?:開演|開始)?\s*(?P<start>{clock})"
        rf"(?:\s*[〜~\-]\s*(?P<range_end>{clock})?)?"
        rf"(?:\s*(?:/\s*(?:終演|終了)\s*(?P<slash_end>{clock})|"
        rf"\(\s*(?:終演|終了)\s*(?P<paren_end>{clock})\s*\)))?"
        rf"(?:\s*\(\s*開場\s*(?P<post_door>{clock})\s*\))?", text)
    if not match:
        return None

    def normalize(value):
        if not value:
            return ""
        hour, minute = map(int, value.split(":"))
        return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else ""

    starts = normalize(match["start"])
    doors = [normalize(match[k]) for k in ("door", "post_door") if match[k]]
    ends = [normalize(match[k]) for k in ("range_end", "slash_end", "paren_end") if match[k]]
    if not starts or len(doors) > 1 or len(ends) > 1:
        return None
    door = doors[0] if doors else ""
    end = ends[0] if ends else ""
    if door and door > starts:
        return None
    # An invalid end is not a confirmed clock.
    return {"start": starts, "door": door, "end": end if end >= starts else ""}


def _component_evidence(record, component, value):
    saved = record.get("time_component_sources")
    item = saved.get(component) if isinstance(saved, dict) else None
    if isinstance(item, dict) and item.get("value") == value and isinstance(item.get("proof"), dict):
        return dict(item["proof"])
    if component == "door":
        old = record.get("opening_time_sources")
        # Legacy mixed-source records can carry a separate door proof.
        if isinstance(old, list) and len(old) == 1 and isinstance(old[0], dict):
            return dict(old[0])
    return field_provenance(record, "time")


def merge_single_times(current, incoming, selected, *, prefer_incoming=False):
    """Merge compatible clock components after the caller verifies identity.

    Never infer an end or door for a different start. Retain field-specific
    evidence so a higher-ranked start cannot promote a lower-ranked end.
    """
    a = single_time_components(current.get("time"))
    b = single_time_components(incoming.get("time"))
    chosen = single_time_components(selected)
    if not a or not b or not chosen or a["start"] != b["start"] or chosen["start"] != a["start"]:
        return None
    if not any(a[k] or b[k] for k in ("door", "end")):
        return None
    values, proofs, conflicts = {}, {}, []
    for key in ("start", "door", "end"):
        x, y = a[key], b[key]
        xp, yp = _component_evidence(current, key, x), _component_evidence(incoming, key, y)
        xr = source_rank({"field_sources": {"time": xp}}, "time")
        yr = source_rank({"field_sources": {"time": yp}}, "time")
        # End-time enrichment must be verified or already selected by the
        # caller's existing source-priority rules. Do not add an X guess.
        if key == "end" and x != y and not (x and y):
            if x and xr < 2 and chosen[key] != x:
                x = ""
            if y and yr < 2 and chosen[key] != y:
                y = ""
        use_new = not x or bool(y and (yr > xr or (prefer_incoming and yr == xr)))
        if x and y and x != y and xr == yr and xr > 0 and not prefer_incoming:
            conflict = {"field": "opening_time" if key == "door" else "end_time",
                        "existing": x, "incoming": y, "source_url": yp.get("source_url", "")}
            if conflict not in conflicts:
                conflicts.append(conflict)
        value, proof = (y, yp) if use_new else (x, xp)
        if value:
            values[key] = value
            proofs[key] = {"value": value, "proof": proof}
    start = values["start"]
    door, end = values.get("door", ""), values.get("end", "")
    if door:
        result = f"開場{door}／開演{start}" + (f"（終演{end}）" if end else "")
    elif end:
        result = selected if chosen["end"] == end else f"{start}〜{end}"
    else:
        result = selected if not chosen["end"] and not chosen["door"] else f"{start}〜"
    return result, proofs, conflicts


def apply_time_component_evidence(record, proofs):
    """Keep separate evidence only when necessary; preserve legacy time proof."""
    start_proof = proofs["start"]["proof"]
    fields = dict(record.get("field_sources") or {})
    fields["time"] = start_proof
    record["field_sources"] = fields
    if any(item["proof"] != start_proof for item in proofs.values()):
        record["time_component_sources"] = proofs
    else:
        record.pop("time_component_sources", None)
    if "door" in proofs:
        record["opening_time_sources"] = [proofs["door"]["proof"]]
    else:
        record.pop("opening_time_sources", None)


def combine_performance(current: dict, incoming: dict) -> dict:
    """Merge a *proven* single performance; keep conflicts for review."""
    merged = dict(current)
    evidence = dict(current.get("field_sources") or {})
    conflicts = list(current.get("review_conflicts") or [])
    for field in FIELDS:
        old,new=current.get(field),incoming.get(field)
        old_rank,new_rank=source_rank(current,field),source_rank(incoming,field)
        if new and (not old or (new_rank > old_rank and not (old_rank == 0 and new_rank == 1))):
            merged[field]=new
            evidence[field]=field_provenance(incoming,field)
        elif old == new and new_rank > old_rank:
            evidence[field]=field_provenance(incoming,field)
        elif (old and new and old != new and old_rank == new_rank and old_rank > 0
      and not (field == "time" and len(time_parts(old)[0]) == len(time_parts(new)[0]) == 1
               and time_parts(old)[0] == time_parts(new)[0])):
            conflict={"field":field,"existing":old,"incoming":new,"source_url":field_provenance(incoming,field).get("source_url","")}
            if conflict not in conflicts: conflicts.append(conflict)
        elif old and field not in evidence:
            evidence[field]=field_provenance(current,field)
    resolved = merge_single_times(current, incoming, merged.get("time"))
    if resolved:
        merged["time"], proofs, time_conflicts = resolved
        merged["field_sources"] = evidence
        apply_time_component_evidence(merged, proofs)
        evidence = merged["field_sources"]
        for conflict in time_conflicts:
            if conflict not in conflicts:
                conflicts.append(conflict)
    elif merged.get("time") != current.get("time"):
        for name in ("time_component_sources", "opening_time_sources"):
            merged.pop(name, None)
            if name in incoming:
                merged[name] = incoming[name]
    if merged.get("hall") != current.get("hall"):
        merged["venues"]=incoming.get("venues") or [incoming["hall"]]
    if evidence: merged["field_sources"]=evidence
    history = list(current.get("official_change_history") or [])
    for change in incoming.get("official_change_history") or []:
        if change not in history:
            history.append(change)
    for field in FIELDS:
        old, new = current.get(field), merged.get(field)
        proof = field_provenance(merged, field)
        if (not old or not new or old == new or source_rank(incoming, field) < 2
                or source_rank(incoming, field) < source_rank(current, field)):
            continue
        if not any(change.get("field") == field and change.get("previous") == old
                   and change.get("official") == new and change.get("source_url") == proof.get("source_url")
                   for change in history):
            history.append({"field": field, "previous": old, "official": new,
                            "source_url": proof.get("source_url", ""),
                            "checked_at": incoming.get("checked_at") or datetime.now(timezone.utc).isoformat()})
        if field == "title":
            merged["previous_titles"] = list(dict.fromkeys([
                *(current.get("previous_titles") or []), *(incoming.get("previous_titles") or []), old]))
    if history: merged["official_change_history"] = history
    if conflicts: merged["review_conflicts"]=conflicts
    for key in ("event_id","performance_id"):
        if not merged.get(key) and incoming.get(key): merged[key]=incoming[key]
    sources=[]
    for record in (current,incoming):
        for token in str(record.get("source") or "").split("+"):
            if token and token not in sources: sources.append(token)
    if sources: merged["source"]="+".join(sources)
    return merged
