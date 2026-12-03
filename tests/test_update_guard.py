"""Regression cases for auto-update safety and source precedence; no network calls."""
import json
import tempfile
import unittest
import update_events
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from event_integrity import combine_performance, same_performance, source_rank
from update_events import (
    dedupe, is_non_event_guide_notice, is_stale_event_guide_notice, load_required_events,
    parse_event_guide, park_event_from_page, reconcile_official_guide,
)


class UpdateSafetyTests(unittest.TestCase):
    def _collect_park_fixture(self, city_events, city_checked, tourism_events=None, tourism_checked=0):
        """Run the real updater with only fictional sources and disposable files."""
        old_city = {
            "date": "2027-02-05", "title": "既存の市公式公園催事",
            "hall": "文化の丘公園", "venues": ["文化の丘公園"],
            "time": "10:00〜", "price": "無料", "source": "city_event_calendar",
            "official_url": "https://www.city.inazawa.aichi.jp/0000009991.html",
        }
        old_tourism = {
            "date": "2027-02-06", "title": "既存の観光協会公園催事",
            "hall": "文化の丘公園", "venues": ["文化の丘公園"],
            "time": "11:00〜", "price": "", "source": "tourism",
            "official_url": "https://www.inazawa-kankou.jp/archives/9991",
        }
        old_hall = {
            "date": "2027-02-07", "title": "既存のホール演奏会",
            "hall": "大ホール", "time": "14:00〜", "price": "",
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events = root / "events.json"
            meta = root / "update-meta.json"
            events.write_text(json.dumps([old_city, old_tourism, old_hall],
                                         ensure_ascii=False), encoding="utf-8")
            meta.write_text("{}", encoding="utf-8")
            with (
                patch.object(update_events, "EVENTS_FILE", events),
                patch.object(update_events, "META_FILE", meta),
                patch("update_events.discover_page",
                      side_effect=RuntimeError("fictional source unavailable")),
                patch("update_events.parse_event_guide", return_value=[]),
                patch("update_events.find_schedule_pdfs",
                      side_effect=RuntimeError("fictional PDF unavailable")),
                patch("update_events.parse_city_park_events",
                      return_value=(city_events, city_checked)),
                patch("update_events.parse_tourism_park_events",
                      return_value=(tourism_events or [], tourism_checked)),
                patch("update_events.parse_jr_inazawa_walks",
                      side_effect=RuntimeError("fictional JR unavailable")),
            ):
                update_events.main()
            rows = json.loads(events.read_text(encoding="utf-8"))
            written_meta = json.loads(meta.read_text(encoding="utf-8"))
        return rows, written_meta, [old_city, old_tourism, old_hall]

    def _collect_jr_fixture(self, outcomes):
        old = {"date":"2027-01-05","hall":"JR稲沢駅","venues":["JR稲沢駅"],
               "title":"以前のJR催事","time":"09:00〜11:00","price":"",
               "official_url":"https://walking.jr-central.co.jp/course/detail/101.html",
               "source":"jr_walking","source_type":"event_official",
               "source_url":"https://walking.jr-central.co.jp/course/detail/101.html",
               "source_verified":True,"event_specific":True,
               "verified_fields":["date","title","hall","time"]}
        brochure = {"status":"review_required","source_url":"https://walking.jr-central.co.jp/_pdf/SW_autumn.pdf",
                    "sha256":"a"*64,"changed":True,"reason":"原本照合待ち"}
        with tempfile.TemporaryDirectory() as tmp:
            events, meta = Path(tmp)/"events.json", Path(tmp)/"update-meta.json"
            events.write_text(json.dumps([old],ensure_ascii=False),encoding="utf-8")
            meta.write_text("{}",encoding="utf-8")
            with (patch.object(update_events,"EVENTS_FILE",events),
                  patch.object(update_events,"META_FILE",meta),
                  patch("update_events.discover_page",side_effect=RuntimeError("offline")),
                  patch("update_events.parse_event_guide",return_value=[]),
                  patch("update_events.find_schedule_pdfs",side_effect=RuntimeError("offline")),
                  patch("update_events.parse_city_park_events",return_value=([],0)),
                  patch("update_events.parse_tourism_park_events",return_value=([],0)),
                  patch("update_events.parse_jr_inazawa_walks",side_effect=outcomes),
                  patch("update_events.discover_brochure_review",return_value=brochure) as fallback):
                for _ in outcomes:
                    update_events.main()
                result = json.loads(events.read_text(encoding="utf-8"))
                metadata = json.loads(meta.read_text(encoding="utf-8"))
            return result, metadata, old, fallback.call_count

    def test_jr_partial_results_add_without_deleting_prior_and_replay_is_safe(self):
        new = {"date":"2027-01-17","hall":"JR稲沢駅","venues":["JR稲沢駅"],
               "title":"新しいJR催事","time":"","price":"",
               "official_url":"https://walking.jr-central.co.jp/course/detail/102.html",
               "source":"jr_walking","source_type":"event_official",
               "source_url":"https://walking.jr-central.co.jp/course/detail/102.html",
               "source_verified":True,"event_specific":True,
               "verified_fields":["date","title","hall"]}
        results, meta, old, calls = self._collect_jr_fixture(
            [([new],"https://walking.jr-central.co.jp/common/_api/course_search")]*2)
        self.assertEqual(len(results),2)
        self.assertIn(old["official_url"],{row["official_url"] for row in results})
        self.assertEqual(meta["jr_walking_review"]["status"],"api_ok")
        self.assertEqual(calls,0)

    def test_jr_distinct_course_urls_survive_final_dedupe_and_replay(self):
        common = {"date":"2027-01-05","hall":"JR稲沢駅","venues":["JR稲沢駅"],
                  "title":"以前のJR催事","time":"09:00〜11:00","price":"",
                  "source":"jr_walking","source_type":"event_official",
                  "source_url":"https://walking.jr-central.co.jp/common/_api/course_search?stname=%88%EE%91%F2",
                  "source_verified":True,"event_specific":True,
                  "verified_fields":["date","title","hall","time"]}
        first = dict(common, official_url="https://walking.jr-central.co.jp/course/detail/101.html")
        second = dict(common, official_url="https://walking.jr-central.co.jp/course/detail/102.html")
        self.assertFalse(same_performance(first, second))
        self.assertEqual(len(dedupe([first, second, first, second])), 2)
        for time in ("09:00〜11:00", ""):
            with self.subTest(time=time):
                candidate = dict(second, time=time)
                rows, _, old, _ = self._collect_jr_fixture(
                    [([candidate], common["source_url"])] * 2)
                self.assertEqual(len(rows), 2)
                self.assertEqual({e["official_url"] for e in rows},
                                 {first["official_url"], second["official_url"]})
                self.assertEqual(next(e["time"] for e in rows if e["official_url"] == old["official_url"]),
                                 old["time"])

    def test_jr_refusal_uses_brochure_and_preserves_existing_events(self):
        rows, meta, old, calls = self._collect_jr_fixture(
            [update_events.JrSearchUnavailable("HTTP 403")])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["official_url"],old["official_url"])
        self.assertEqual(meta["jr_walking_review"]["status"],"review_required")
        self.assertEqual(meta["jr_walking_review"]["sha256"],"a"*64)
        self.assertEqual(calls,1)

    def test_jr_no_match_preserves_data_and_does_not_fetch_brochure(self):
        rows, meta, old, calls = self._collect_jr_fixture(
            [update_events.NoJrCourse("該当なし")])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["official_url"],old["official_url"])
        self.assertEqual(meta["jr_walking_review"]["status"],"no_match")
        self.assertEqual(calls,0)

    def test_empty_successful_city_calendar_cannot_delete_saved_park_events(self):
        rows, meta, original = self._collect_park_fixture([], 13)
        self.assertEqual(len(rows), 3)
        self.assertEqual({(e["date"], e["title"]) for e in rows},
                         {(e["date"], e["title"]) for e in original})
        self.assertTrue(any("既存イベントは保持" in note for note in meta["notes"]))

    def test_partial_city_calendar_adds_new_without_deleting_unseen_old_events(self):
        new = {
            "date": "2027-02-08", "title": "新しい市公式公園催事",
            "hall": "文化の丘公園", "venues": ["文化の丘公園"],
            "time": "13:00〜", "price": "", "source": "city_event_calendar",
            "official_url": "https://www.city.inazawa.aichi.jp/0000009992.html",
        }
        for pages_checked in (1, 13, 65):
            with self.subTest(pages_checked=pages_checked):
                rows, _, old = self._collect_park_fixture([new], pages_checked)
                pairs = {(e["date"], e["title"]) for e in rows}
                self.assertEqual(len(rows), 4)
                self.assertTrue({(e["date"], e["title"]) for e in old}.issubset(pairs))
                self.assertIn((new["date"], new["title"]), pairs)

    def test_tourism_results_cannot_remove_other_saved_park_events(self):
        new = {
            "date": "2027-02-09", "title": "新しい観光協会公園催事",
            "hall": "文化の丘公園", "venues": ["文化の丘公園"],
            "time": "15:00〜", "price": "", "source": "tourism",
            "official_url": "https://www.inazawa-kankou.jp/archives/9992",
        }
        rows, _, old = self._collect_park_fixture([], 13, [new], 1)
        pairs = {(e["date"], e["title"]) for e in rows}
        self.assertEqual(len(rows), 4)
        self.assertTrue({(e["date"], e["title"]) for e in old}.issubset(pairs))
        self.assertIn((new["date"], new["title"]), pairs)

    def test_park_source_failure_keeps_saved_records(self):
        rows, _, old = self._collect_park_fixture([], 0)
        self.assertEqual({(e["date"], e["title"]) for e in rows},
                         {(e["date"], e["title"]) for e in old})

    def test_saved_data_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.json"
            for value in (None, "{broken", "[]", "{}", '[{"date":"bad","title":"演奏会","hall":"中ホール"}]'):
                if value is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(value, encoding="utf-8")
                with self.subTest(value=value):
                    with self.assertRaises(RuntimeError):
                        load_required_events(path)
            valid = [{"date": "2026-10-31", "title": "演奏会", "hall": "中ホール", "time": "開演18:00"}]
            path.write_text(json.dumps(valid, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(load_required_events(path), valid)

    def test_separate_performances_and_opening_time(self):
        a = {"date": "2026-10-31", "title": "演奏会", "hall": "中ホール", "time": "開演10:00"}
        b = dict(a, time="開演18:00")
        self.assertEqual(len(dedupe([a, b])), 2)
        with_opening = dict(b, time="開場17:30／開演18:00")
        self.assertTrue(same_performance(b, with_opening))
        self.assertEqual(len(dedupe([b, with_opening])), 1)
        self.assertEqual(dedupe([b, with_opening])[0]["time"], "開場17:30／開演18:00")

    def test_verified_event_official_over_city_over_x(self):
        base = {"date": "2026-10-31", "title": "演奏会", "hall": "中ホール", "time": "開演18:00"}
        x = dict(base, price="X価格", source_type="x", source_url="https://x.com/sample/status/123",
                 source_verified=True, verified_fields=["price"])
        city = dict(base, price="市価格", source_type="city_schedule",
                    source_url="https://www.city.inazawa.aichi.jp/ica/0000002507.html",
                    source_verified=True, verified_fields=["price"])
        official = dict(base, price="公式価格", source_type="event_official",
                        source_url="https://example.org/events/concert", source_verified=True,
                        event_specific=True, verified_fields=["price"])
        self.assertEqual([source_rank(item, "price") for item in (x, city, official)], [1, 2, 4])
        merged = combine_performance(x, city)
        self.assertEqual(merged["price"], "市価格")
        self.assertEqual(combine_performance(merged, official)["price"], "公式価格")
        self.assertEqual(combine_performance(official, x)["price"], "公式価格")
        self.assertEqual(source_rank(dict(official, event_specific=False), "price"), 0)


    def test_event_guide_has_distinct_city_source_type(self):
        html = """
        <html><body>
          <h2>テストコンサート</h2>
          <p>開催日 令和9年3月22日</p>
          <p>会場 大ホール</p>
          <p>開催時間 14時00分</p>
        </body></html>
        """
        response = type("Response", (), {"text": html})()
        with patch("update_events.get", return_value=response):
            rows = parse_event_guide("https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertEqual(len(rows), 1)
        event = rows[0]
        self.assertEqual(event["source"], "event_guide")
        self.assertEqual(event["source_type"], "city_event_guide")
        self.assertEqual(event["source_url"], "https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertEqual(source_rank(event, "date"), 3)
        self.assertEqual(source_rank(event, "title"), 3)
        self.assertEqual(source_rank(event, "hall"), 3)
        self.assertEqual(source_rank(event, "time"), 3)

    def test_event_guide_parses_h2_with_labeled_h3_sections(self):
        html = """
        <html><body>
          <h2>〖財団主催事業〗テストコンサート（発売中）</h2>
          <p>紹介文に別の時間などがあっても、項目の記載を優先する。</p>
          <h3>開催日</h3><p>令和9年3月22日（月曜日）</p>
          <h3>時間</h3><p>午後2時（開場：午後1時30分）</p>
          <h3>開催場所</h3><p>大ホール</p>
          <h2>〖財団主催事業〗「音楽三昧」合唱団員募集（申込受付中）</h2>
          <h3>開催日</h3><p>令和9年3月22日</p>
          <h3>開催場所</h3><p>大ホール</p>
        </body></html>
        """
        response = type("Response", (), {"text": html})()
        with patch("update_events.get", return_value=response):
            rows = parse_event_guide("https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2027-03-22")
        self.assertEqual(rows[0]["title"], "テストコンサート")
        self.assertEqual(rows[0]["hall"], "大ホール")
        self.assertEqual(rows[0]["time"], "開場13:30／開演14:00")
        self.assertEqual(rows[0]["source_type"], "city_event_guide")
        self.assertNotIn("official_url", rows[0])
        self.assertEqual(source_rank(rows[0], "time"), 3)

    def test_event_guide_skips_ambiguous_multiple_dates_and_performances(self):
        html = """
        <html><body>
          <h2>複数日開催公演</h2>
          <h3>開催日</h3><ol>
            <li>令和9年3月21日</li><li>令和9年3月22日</li>
          </ol>
          <h3>時間</h3><p>午後2時</p>
          <h3>開催場所</h3><p>大ホール</p>
          <h2>複数回開催公演</h2>
          <h3>開催日</h3><p>令和9年3月22日</p>
          <h3>時間</h3><ol>
            <li>午後1時（開場：午後0時30分）</li>
            <li>午後5時30分（開場：午後5時）</li>
          </ol>
          <h3>開催場所</h3><p>大ホール</p>
          <h2>会場が複数の催事</h2>
          <h3>開催日</h3><p>令和9年3月22日</p>
          <h3>時間</h3><p>午後2時</p>
          <h3>開催場所</h3><p>小ホールと中ホール</p>
        </body></html>
        """
        response = type("Response", (), {"text": html})()
        with patch("update_events.get", return_value=response):
            rows = parse_event_guide("https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertEqual(rows, [])

    def test_event_guide_preserves_event_specific_official_url(self):
        current = {
            "date": "2027-03-22", "title": "テストコンサート",
            "hall": "大ホール", "time": "14:00〜",
            "official_url": "https://example.org/performances/concert",
        }
        city = {
            **current, "source_type": "city_event_guide",
            "source_url": "https://www.city.inazawa.aichi.jp/ica/0000002507.html",
            "source_verified": True, "verified_fields": ["date", "title", "hall", "time"],
        }
        del city["official_url"]
        merged = dedupe([current, city])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["official_url"], current["official_url"])

    def test_guide_same_day_hall_conflict_is_held_not_appended(self):
        saved = {
            "date": "2027-03-22", "title": "以前確認した公演",
            "hall": "大ホール", "time": "14:00〜",
            "official_url": "https://example.org/old-show",
        }
        conflicting = {
            "date": "2027-03-22", "title": "別名で掲載された催事",
            "hall": "大ホール", "time": "14:00〜", "source": "event_guide",
            "source_type": "city_event_guide",
            "source_url": "https://www.city.inazawa.aichi.jp/ica/0000002507.html",
            "source_verified": True, "verified_fields": ["date", "title", "hall", "time"],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events_path, meta_path = root / "events.json", root / "update-meta.json"
            events_path.write_text(json.dumps([saved], ensure_ascii=False), encoding="utf-8")
            meta_path.write_text("{}", encoding="utf-8")
            with (
                patch.object(update_events, "EVENTS_FILE", events_path),
                patch.object(update_events, "META_FILE", meta_path),
                patch("update_events.discover_page",
                      side_effect=RuntimeError("fixture source unavailable")),
                patch("update_events.parse_event_guide", return_value=[conflicting]),
                patch("update_events.find_schedule_pdfs",
                      side_effect=RuntimeError("fixture schedule unavailable")),
                patch("update_events.parse_city_park_events", return_value=([], 0)),
                patch("update_events.parse_tourism_park_events", return_value=([], 0)),
                patch("update_events.parse_jr_inazawa_walks",
                      side_effect=RuntimeError("fixture JR unavailable")),
            ):
                update_events.main()
            actual = json.loads(events_path.read_text(encoding="utf-8"))
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(len(actual), 1)
        self.assertEqual(actual[0]["title"], saved["title"])
        self.assertEqual(actual[0]["official_url"], saved["official_url"])
        self.assertTrue(any("1件を保留" in note for note in metadata["notes"]))

    def test_verified_guide_corrects_stale_names_and_times_idempotently(self):
        guide_url = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
        specs = [
            ("2026-11-01", "大ホール",
             'KAZUYOSHI SAITO LIVE TOUR 2026 “日常 Days”',
             'KAZUYOSHI SAITO LIVE TOUR2026"日常 Days"', "17:00〜", "17:00〜"),
            ("2026-11-05", "小ホール", "Morning Classic Vol.3",
             "モーニングクラシックVol.3", "", "10:00〜"),
            ("2026-11-15", "中ホール",
             "音楽家の集い Vol.113 峰岸桂子＆ルイス・サルトール「ラテンの魅力」",
             "音楽家の集いVol.113「ラテンの魅力 峰岸桂子＆ルイス・サルトール」",
             "16:00〜", "14:00〜"),
            ("2026-12-13", "大ホール", "劇団四季「コーラスライン」",
             "劇団四季「コーラスライン」", "16:30〜", "16:30〜"),
            ("2027-01-10", "中ホール",
             "音楽家の集い Vol.114 尾髙詩音里＆新庄龍馬 デュオリサイタル",
             "音楽家の集いVol.114「尾髙詩音里＆新庄龍馬デュオリサイタル」",
             "14:00〜", "14:00〜"),
            ("2027-01-23", "小ホール", "春風亭朝枝独演会",
             "古今亭文菊独演会", "", "14:00〜"),
        ]
        saved = [
            {"date": day, "hall": hall, "title": older, "time": old_time,
             "price": "既存料金", "venues": [hall]}
            for day, hall, older, newer, old_time, new_time in specs
        ]
        candidates = [
            {"date": day, "hall": hall, "title": newer, "time": new_time,
             "source": "event_guide", "source_type": "city_event_guide",
             "source_url": guide_url, "source_verified": True,
             "verified_fields": ["date", "title", "hall", "time"]}
            for day, hall, older, newer, old_time, new_time in specs
        ]
        schedule = [
            {"date": day, "hall": hall, "title": newer, "time": new_time,
             "source_confirmed": True}
            for day, hall, older, newer, old_time, new_time in specs[:3]
        ]
        updated, accepted, conflicts = reconcile_official_guide(
            saved, candidates, [], schedule, "2026-11-08T00:00:00+00:00")
        self.assertEqual(len(updated), 6)
        self.assertEqual(len(accepted), 6)
        self.assertEqual(conflicts, [])
        by_date = {e["date"]: e for e in updated}
        self.assertEqual(by_date["2026-11-15"]["time"], "14:00〜")
        self.assertEqual(by_date["2026-11-15"]["price"], "既存料金")
        self.assertEqual(by_date["2027-01-23"]["title"], "古今亭文菊独演会")
        self.assertIn("春風亭朝枝独演会",
                      by_date["2027-01-23"]["previous_titles"])
        self.assertIn("Morning Classic Vol.3",
                      by_date["2026-11-05"]["previous_titles"])
        self.assertTrue(all(e["source_verified"] for e in updated))
        self.assertTrue(all(e["official_change_history"] for e in updated if e.get("previous_titles")))
        self.assertTrue(all(e["verified_fields"] == ["date", "title", "hall", "time"]
                            for e in updated))

        again, _, followup = reconcile_official_guide(
            updated, candidates, [], schedule, "2026-11-09T00:00:00+00:00")
        self.assertEqual(again, updated)
        self.assertEqual(followup, [])

    def test_current_official_guide_supersedes_two_reviewed_2027_entries(self):
        """No duplicate, no price loss, and no repeat changes on daily runs."""
        official = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
        originals = [
            {
                "date": "2027-02-27", "hall": "中ホール",
                "venues": ["中ホール"], "time": "14:00〜",
                "title": "音楽家の集い Vol.115 パクスコーラス モーツァルト／レクイエム",
                "price": "1,000円"
            },
            {
                "date": "2027-03-22", "hall": "大ホール",
                "venues": ["大ホール"], "time": "",
                "title": "ワンコインコンサートスペシャル 音楽三昧「ドイツ編」",
                "price": "1,000円"
            },
            {"date": "2027-03-22", "hall": "中ホール",
             "title": "別の会場の催事", "time": "14:00〜", "price": "2,000円"}
        ]
        html = """
          <html><body>
            <h2>【財団主催事業】音楽家の集い2026「モーツァルト レクイエムニ短調K.626」</h2>
            <h3>開催日</h3><p>令和9年2月27日（土曜日）</p>
            <h3>時間</h3><p>午後2時（開場：午後1時30分）</p>
            <h3>開催場所</h3><p>中ホール</p>
            <h2>【財団主催事業】ワンコインコンサートスペシャル「音楽三昧」～ドイツ編～（12/4発売開始）</h2>
            <h3>開催日</h3><p>令和9年3月22日（月曜日・祝日）</p>
            <h3>時間</h3><p>午後2時（開場：午後1時30分）</p>
            <h3>開催場所</h3><p>大ホール</p>
          </body></html>
        """
        response = type("Response", (), {"text": html})()
        with patch("update_events.get", return_value=response):
            candidates = parse_event_guide(official)
        self.assertEqual(len(candidates), 2)
        self.assertTrue(all(x["source_type"] == "city_event_guide"
                            and x["source_verified"] for x in candidates))
        updated, accepted, held = reconcile_official_guide(
            originals, candidates, [], [], "2026-12-01T00:00:00+00:00")
        self.assertEqual(len(updated), 3)
        self.assertEqual(len(accepted), 2)
        self.assertEqual(held, [])
        for old, new in zip(originals[:2], updated[:2]):
            self.assertEqual(new["title"], candidates[updated.index(new)]["title"])
            self.assertEqual(new["time"], "開場13:30／開演14:00")
            self.assertEqual(new["price"], "1,000円")
            self.assertEqual(new["previous_titles"], [old["title"]])
            self.assertEqual(new["source_url"], official)
            self.assertEqual(new["source_type"], "city_event_guide")
            self.assertEqual(new["field_sources"]["time"]["source_url"], official)
            self.assertTrue(any(change["field"] == "title" for change in new["official_change_history"]))
        self.assertEqual(updated[2], originals[2])
        self.assertEqual(
            [change["field"] for change in updated[1]["official_change_history"]],
            ["title", "time"])
        again, _, review_again = reconcile_official_guide(
            updated, candidates, [], [], "2026-12-02T00:00:00+00:00")
        self.assertEqual(again, updated)
        self.assertEqual(review_again, [])

    def test_reviewed_guide_identity_never_matches_unrelated_performance(self):
        official = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
        contender = {
            "date": "2027-02-27", "hall": "中ホール",
            "title": "音楽家の集い2026「モーツァルト レクイエムニ短調K.626」",
            "time": "14:00〜", "source_type": "city_event_guide",
            "source_url": official, "source_verified": True,
            "verified_fields": ["date", "title", "hall", "time"]
        }
        unrelated = dict(contender, title="別の団体による無関係な公演")
        updated, accepted, held = reconcile_official_guide(
            [unrelated], [contender])
        self.assertEqual(updated, [unrelated])
        self.assertEqual(accepted, [])
        self.assertEqual(len(held), 1)

    def test_guide_conflicts_record_proof_without_overwriting(self):
        source_url = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
        old = {"date": "2027-03-22", "hall": "大ホール",
               "title": "元の公演", "time": "14:00〜", "price": "500円"}
        different = {"date": "2027-03-22", "hall": "大ホール",
                     "title": "別の公演", "time": "14:00〜",
                     "source_type": "city_event_guide", "source_verified": True,
                     "source_url": source_url, "verified_fields": ["date", "title", "hall", "time"]}
        updated, candidates, review = reconcile_official_guide(
            [old], [different], [], [], "2026-11-08T00:00:00+00:00")
        self.assertEqual(updated, [old])
        self.assertEqual(candidates, [])
        self.assertEqual(review[0]["existing"][0]["title"], "元の公演")
        self.assertEqual(review[0]["source_url"], source_url)
        self.assertIn("同一公演", review[0]["reason"])

        manual = [{"date": "2027-03-22", "hall": "大ホール",
                   "title": "未照合の手動催事", "time": "14:00〜"}]
        updated, _, review = reconcile_official_guide(
            [dict(old, title="別の公演")], [different], manual, [])
        self.assertEqual(updated[0]["title"], "別の公演")
        self.assertIn("手動", review[0]["reason"])

        # A manual alias must not turn into a duplicate when the automatic
        # record is later renamed by a stronger official source.
        guide_new = dict(different, date="2026-11-05", hall="小ホール",
                         title="モーニングクラシックVol.3", time="10:00〜")
        guide_old = {"date":"2026-11-05", "hall":"小ホール",
                     "title":"Morning Classic Vol.3", "time":"10:00〜"}
        updated, _, review = reconcile_official_guide(
            [guide_old], [guide_new], [dict(guide_old)], [])
        self.assertEqual(updated,[guide_old])
        self.assertIn("手動",review[0]["reason"])

        protected = dict(old, title="別の公演", source_type="event_official",
                         source_url="https://example.org/event", source_verified=True,
                         event_specific=True, verified_fields=["title"])
        updated, _, review = reconcile_official_guide([protected], [different])
        self.assertEqual(updated, [protected])
        self.assertIn("個別公演公式", review[0]["reason"])

    def test_guide_reads_both_verified_periods_and_blocks_unmatched_new_rows(self):
        rows = update_events.load_verified_guide_rows()
        self.assertEqual(len(rows), 103)
        self.assertEqual({row["date"][:7] for row in rows},
                         {"2026-10", "2026-11", "2026-12", "2027-01"})
        for month in ("2026-12", "2027-01"):
            schedule = next(row for row in rows if row["date"].startswith(month))
            candidate = {"date":schedule["date"], "hall":schedule["hall"],
                         "title":"未照合の公式案内候補", "time":"10:00〜",
                         "source_type":"city_event_guide",
                         "source_url":update_events.DEFAULT_EVENT_GUIDE,
                         "source_verified":True, "verified_fields":["date","title","hall","time"]}
            updated, accepted, review = reconcile_official_guide([], [candidate], [], rows)
            self.assertEqual(updated, [])
            self.assertEqual(accepted, [])
            self.assertEqual(len(review), 1)
            self.assertIn("照合済み予定表", review[0]["reason"])

    def test_future_guide_preserves_reviewed_identities_and_rejects_other_rows(self):
        rows = update_events.load_verified_guide_rows()
        for identity, title in (
            ("schedule-12-10", "劇団四季「コーラスライン」"),
            ("schedule-01-05", "音楽家の集いVol.114「尾髙詩音里＆新庄龍馬デュオリサイタル」"),
            ("schedule-01-14", "古今亭文菊独演会"),
        ):
            schedule = next(row for row in rows if row["id"] == identity)
            candidate = {"date":schedule["date"], "hall":schedule["hall"],
                         "title":title, "time":"15:00〜",
                         "source_type":"city_event_guide",
                         "source_url":update_events.DEFAULT_EVENT_GUIDE,
                         "source_verified":True, "verified_fields":["date","title","hall","time"]}
            current = dict(candidate, time=schedule["time"], price="既存料金")
            updated, accepted, review = reconcile_official_guide([current], [candidate], [], [schedule])
            self.assertEqual(review, [], identity)
            self.assertEqual(len(accepted), 1, identity)
            self.assertEqual(len(updated), 1)
            self.assertEqual(updated[0]["time"], "15:00〜")
            self.assertEqual(updated[0]["price"], "既存料金")
            replay, accepted_again, review_again = reconcile_official_guide(
                updated, [candidate], [], [schedule])
            self.assertEqual(replay, updated)
            self.assertEqual(len(accepted_again), 1)
            self.assertEqual(review_again, [])
            other = dict(schedule, id="unrelated", title="無関係な別公演")
            updated, accepted, review = reconcile_official_guide([current], [candidate], [], [schedule,other])
            self.assertEqual(updated, [current])
            self.assertEqual(accepted, [])
            self.assertEqual(len(review), 1)

    def test_unmapped_future_time_change_stays_held_until_identity_review(self):
        # The browser merges unmapped rows only when their starts agree.
        # An old matching title/start is not evidence that a newly listed
        # different start replaces it rather than adds a separate performance.
        rows = update_events.load_verified_guide_rows()
        schedule = next(row for row in rows if row["id"] == "schedule-12-01")
        current = {"date":schedule["date"], "hall":schedule["hall"],
                   "title":schedule["title"], "time":schedule["time"],
                   "price":"既存料金"}
        candidate = dict(current, time="23:00〜",
                         source_type="city_event_guide",
                         source_url=update_events.DEFAULT_EVENT_GUIDE,
                         source_verified=True,
                         verified_fields=["date","title","hall","time"])
        updated, accepted, review = reconcile_official_guide(
            [current], [candidate], [], rows)
        self.assertEqual(updated, [current])
        self.assertEqual(accepted, [])
        self.assertEqual(len(review), 1)
        self.assertIn("照合済み予定表", review[0]["reason"])

    def test_missing_future_schedule_cannot_be_treated_as_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "verified_schedule.json").write_bytes(
                (update_events.ROOT / "verified_schedule.json").read_bytes())
            with patch.object(update_events, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "照合済み予定表がありません"):
                    update_events.load_verified_guide_rows()

    def test_guide_sales_date_not_part_of_event_name(self):
        html = """
        <html><body>
          <h2>【財団主催事業】古今亭文菊独演会（10/16発売開始）</h2>
          <h3>開催日</h3><p>令和9年1月23日（土曜日）</p>
          <h3>時間</h3><p>午後2時（開場：午後1時30分）</p>
          <h3>開催場所</h3><p>小ホール</p>
        </body></html>
        """
        response = type("Response", (), {"text": html})()
        with patch("update_events.get", return_value=response):
            rows = parse_event_guide("https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "古今亭文菊独演会")
        self.assertEqual(rows[0]["time"], "開場13:30／開演14:00")

    def test_morning_classic_reviewed_name_and_opening_time(self):
        official = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
        name = "モーニングクラシックVol.4「コントラバスアンサンブル」"
        old = {"date": "2027-03-18", "hall": "小ホール", "venues": ["小ホール"],
               "title": "Morning Classic Vol.4", "time": "", "price": "1,000円"}
        for suffix in ("（2月5日発売開始）", "（２月５日 発売開始）", "(2/5発売開始)"):
            html = f"""<h2>{name}{suffix}</h2>
                <h3>開催日</h3><p>令和9年3月18日</p>
                <h3>時間</h3><p>午前10時（開場：午前9時40分）</p>
                <h3>開催場所</h3><p>小ホール</p>"""
            response = type("Response", (), {"text": html})()
            with patch("update_events.get", return_value=response), \
                 patch("update_events.jst_today", return_value=date(2026, 12, 3)):
                rows = parse_event_guide(official)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["title"], name)
            self.assertEqual(rows[0]["time"], "開場09:40／開演10:00")
            updated, accepted, held = reconcile_official_guide(
                [old], rows, checked_at="2026-12-03T00:00:00+00:00")
            self.assertEqual(len(updated), 1)
            self.assertEqual(len(accepted), 1)
            self.assertEqual(held, [])
            self.assertEqual(updated[0]["price"], "1,000円")
            self.assertEqual(updated[0]["previous_titles"], [old["title"]])
            saved = updated[0]
            partial = dict(rows[0], time="10:00〜")
            again, _, held = reconcile_official_guide([saved], [partial])
            self.assertEqual(again, [saved])
            self.assertEqual(held, [])
            for incoming, expected in (
                    ("開場09:30／開演10:00", "開場09:30／開演10:00"),
                    ("11:00〜", "11:00〜")):
                revised, _, held = reconcile_official_guide(
                    [saved], [dict(rows[0], time=incoming)])
                self.assertEqual(revised[0]["time"], expected)
                self.assertEqual(held, [])
            unrelated = dict(old, title="別の演奏会")
            same, accepted, held = reconcile_official_guide([unrelated], rows)
            self.assertEqual(same, [unrelated])
            self.assertEqual(accepted, [])
            self.assertEqual(len(held), 1)

    def test_guide_door_only_or_ambiguous_time_is_not_a_start(self):
        for raw in ("開場：午前9時40分",
                    "午前10時（開場：午前11時）",
                    "午前10時（開場：午前9時40分） 午後2時（開場：午後1時40分）"):
            self.assertEqual(update_events._guide_time(raw), ("", False))
        self.assertEqual(update_events._guide_time("午前10時"), ("10:00〜", True))
        self.assertEqual(update_events._guide_time("午前10時（開場：未定）"), ("10:00〜", True))
        self.assertEqual(update_events._guide_time("午前10時〜午前10時30分（開場：未定）"), ("10:00〜10:30", True))
        self.assertEqual(update_events._guide_time("午前10時（開場：未定） 午後2時（開場：未定）"), ("", False))

    def test_guide_unknown_door_does_not_drop_confirmed_event(self):
        html = """<h2>確認済み演奏会</h2>
            <h3>開催日</h3><p>令和9年3月18日</p>
            <h3>時間</h3><p>午前10時（開場：未定）</p>
            <h3>開催場所</h3><p>小ホール</p>"""
        response = type("Response", (), {"text": html})()
        with patch("update_events.get", return_value=response), \
             patch("update_events.jst_today", return_value=date(2026, 12, 3)):
            rows = parse_event_guide("https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["time"], "10:00〜")
        self.assertIn("time", rows[0]["verified_fields"])

    def test_guide_adds_end_without_erasing_verified_door(self):
        url = "https://www.city.inazawa.aichi.jp/ica/0000002507.html"
        current = {"date": "2027-03-18", "hall": "小ホール", "title": "確認済み演奏会",
                   "time": "開場09:40／開演10:00", "price": "1,000円",
                   "source": "event_guide", "source_type": "city_event_guide",
                   "source_url": url, "source_verified": True,
                   "verified_fields": ["date", "title", "hall", "time"]}
        incoming = dict(current, time="10:00〜10:30", price="")
        rows, accepted, held = reconcile_official_guide([current], [incoming])
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(held, [])
        full = rows[0]
        self.assertEqual(full["time"], "開場09:40／開演10:00（終演10:30）")
        self.assertEqual(full["price"], "1,000円")
        self.assertEqual(full["opening_time_sources"][0]["source_url"], url)
        again, _, _ = reconcile_official_guide([full], [incoming])
        self.assertEqual(again, [full])
        omitted, _, _ = reconcile_official_guide([full], [dict(incoming, time="10:00〜")])
        self.assertEqual(omitted, [full])
        revised, _, _ = reconcile_official_guide([full], [dict(incoming, time="10:00〜10:45")])
        self.assertEqual(revised[0]["time"], "開場09:40／開演10:00（終演10:45）")
        moved, _, _ = reconcile_official_guide([full], [dict(incoming, time="11:00〜11:30")])
        self.assertEqual(moved[0]["time"], "11:00〜11:30")
        self.assertNotIn("opening_time_sources", moved[0])
        self.assertEqual(dedupe([full, full])[0]["time"], full["time"])
        # A newer explicit opening time must not remove a verified end.
        door_changed, _, _ = reconcile_official_guide(
            [full], [dict(incoming, time="開場09:30／開演10:00")])
        self.assertEqual(door_changed[0]["time"], "開場09:30／開演10:00（終演10:30）")
        no_doors = dict(current, time="10:00〜10:30")
        end_kept, _, _ = reconcile_official_guide([no_doors], [dict(incoming, time="10:00〜")])
        self.assertEqual(end_kept[0]["time"], "10:00〜10:30")

    def test_city_event_calendar_uses_city_rank_not_event_official_rank(self):
        event_date = date.today() + timedelta(days=30)
        html = f"""
        <html><body>
          <h1>稲沢まつり</h1>
          <p>開催日 {event_date.year}年{event_date.month}月{event_date.day}日</p>
          <p>開催時間 10時00分〜16時00分</p>
          <p>開催場所 文化の丘公園ほか</p>
        </body></html>
        """
        response = type("Response", (), {"text": html})()
        url = "https://www.city.inazawa.aichi.jp/0000000913.html"
        with patch("update_events.get", return_value=response):
            rows = park_event_from_page(url, "city_event_calendar")
        self.assertEqual(len(rows), 1)
        event = rows[0]
        self.assertEqual(event["source"], "city_event_calendar")
        self.assertEqual(event["source_type"], "city_event_calendar")
        self.assertEqual(event["source_url"], url)
        self.assertTrue(event["source_verified"])
        self.assertEqual(source_rank(event, "date"), 2)
        self.assertEqual(source_rank(event, "title"), 2)
        self.assertEqual(source_rank(event, "time"), 2)
        self.assertEqual(source_rank(event, "hall"), 0)


    def test_recruitment_notices_are_not_calendar_events(self):
        for title in (
            "出演者募集",
            "出演者募集中",
            "参加者を募集します",
            "参加者を募集しています",
            "参加者募集受付中",
            "ボランティア募集要項",
            "「音楽三昧」合唱団員募集（申込受付中）",
            "出演者募集のお知らせ",
        ):
            with self.subTest(title=title):
                self.assertTrue(is_non_event_guide_notice(title))
        for title in (
            "ワンコインコンサートスペシャル 音楽三昧「ドイツ編」",
            "募集作品展",
            "合唱団演奏会",
        ):
            with self.subTest(title=title):
                self.assertFalse(is_non_event_guide_notice(title))

        stale = {
            "date": "2027-03-22", "title": "出演者募集", "hall": "その他",
            "source": "event_guide",
        }
        self.assertTrue(is_stale_event_guide_notice(stale))
        self.assertFalse(is_stale_event_guide_notice(dict(stale, source="manual")))

    def test_same_source_unknown_time_dedupes_without_merging_other_records(self):
        base = {
            "date": "2027-03-22", "title": "テストイベント", "hall": "その他",
            "venues": ["その他"], "time": "", "price": "", "source": "event_guide",
            "official_url": "https://www.city.inazawa.aichi.jp/ica/0000002507.html",
        }
        richer = dict(
            base,
            source_type="city_schedule",
            source_url="https://www.city.inazawa.aichi.jp/ica/0000002507.html",
            source_verified=True,
            verified_fields=["date", "title"],
        )
        self.assertEqual(len(dedupe([base, richer])), 1)

        early = dict(base, title="同日同名公演", time="13:00〜")
        late = dict(base, title="同日同名公演", time="17:00〜")
        self.assertEqual(len(dedupe([early, late])), 2)

        other_url = dict(base, official_url="https://example.org/event")
        self.assertEqual(len(dedupe([base, other_url])), 2)

    def test_x_cannot_silently_overwrite_unverified_legacy(self):
        base = {"date": "2026-10-31", "title": "演奏会", "hall": "中ホール", "time": "開演18:00", "price": "旧データ"}
        x = dict(base, price="X価格", source_type="x", source_url="https://x.com/sample/status/123",
                 source_verified=True, verified_fields=["price"])
        self.assertEqual(combine_performance(base, x)["price"], "旧データ")


if __name__ == "__main__":
    unittest.main()
