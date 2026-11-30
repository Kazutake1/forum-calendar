"""New bimonthly official schedules must be visible without any OCR or event loss."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import schedule_catalog as catalog
import update_events

PAGE="https://www.city.inazawa.aichi.jp/ica/0000004875.html"
OLD="https://www.city.inazawa.aichi.jp/ica/cmsfiles/contents/0000004/4875/event26_1011.pdf"
NEW="https://www.city.inazawa.aichi.jp/ica/cmsfiles/contents/0000004/4875/event2612-2701.pdf"

HTML=f"""<html><body>
<h2>令和8年10月・11月ホール催事予定表（9月1日現在）</h2>
<a href="{OLD}">令和8年10月・11月ホール催事予定表 (PDF形式)</a>
<h2>令和8年12月・令和9年1月ホール催事予定表（11月6日現在）</h2>
<a href="{NEW}">令和8年12月・令和9年1月ホール催事予定表 (PDF形式)</a>
</body></html>"""

class ScheduleCatalogTests(unittest.TestCase):
    def test_year_rollover_and_future_periods(self):
        samples={
            "令和8年10月・11月ホール催事予定表":["2026-10","2026-11"],
            "令和8年12月・令和9年1月ホール催事予定表":["2026-12","2027-01"],
            "令和8年12月・1月ホール催事予定表":["2026-12","2027-01"],
            "令和9年2月・3月ホール催事予定表":["2027-02","2027-03"],
            "2026年12月・2027年1月催事予定表":["2026-12","2027-01"],
        }
        for source,want in samples.items():
            with self.subTest(source=source):
                self.assertEqual(catalog.parse_months(source),want)

    def test_ambiguous_months_never_guess_current_year(self):
        for label in ("12月・1月", "令和8年12月・2月",
                      "令和8年13月・令和9年1月",
                      "令和8年12月・令和8年1月",
                      "令和8年12月・令和9年1月・2月"):
            with self.subTest(label=label),self.assertRaises(catalog.AmbiguousSchedulePeriod):
                catalog.parse_months(label)

    def test_find_all_pdfs_including_future_even_when_not_first(self):
        found=catalog.extract_schedule_pdfs(HTML,PAGE)
        self.assertEqual([r["months"] for r in found],
                         [["2026-10","2026-11"],["2026-12","2027-01"]])
        self.assertEqual([r["source_url"] for r in found],[OLD,NEW])
        with patch("update_events.get",return_value=type("Response",(),{"text":HTML})()):
            self.assertEqual(update_events.find_schedule_pdfs(PAGE),found)
            self.assertEqual(update_events.find_schedule_pdf(PAGE)[1],NEW)

    def test_excludes_external_untrusted_or_ambiguous_pdf_links(self):
        other='''<h2>令和8年12月・令和9年1月催事予定表</h2>
        <a href="https://evil.example.com/fake.pdf">催事予定表</a>
        <a href="http://www.city.inazawa.aichi.jp/evil.pdf">催事予定表</a>
        <a href="https://admin@www.city.inazawa.aichi.jp/fake.pdf">催事予定表</a>
        <a href="https://www.city.inazawa.aichi.jp/ica/future.pdf">催事予定表</a>
        <a href="https://www.city.inazawa.aichi.jp/ica/future.pdf">催事予定表</a>'''
        result=catalog.extract_schedule_pdfs(other,PAGE)
        self.assertEqual(len(result),1)
        with self.assertRaises(catalog.AmbiguousSchedulePeriod):
            catalog.extract_schedule_pdfs(HTML+'''<h2>令和8年12月・令和9年1月催事予定表</h2>
              <a href="/ica/different.pdf">催事予定表</a>''',PAGE)

    def test_approved_new_period_is_locked_as_separate_original(self):
        locks=update_events.verified_schedule_locks()
        self.assertEqual(set(locks),{"2026-10","2026-11","2026-12","2027-01"})
        self.assertEqual(locks["2026-12"],locks["2027-01"])
        self.assertNotEqual(locks["2026-10"],locks["2026-12"])

    def test_unreviewed_next_period_is_reported_without_event_overwrite(self):
        original={"date":"2027-02-12","title":"既存イベントを保護する",
                  "hall":"中ホール","time":"14:00〜","price":"1,000円"}
        # A later PDF is not yet reviewed. Its catalog
        # metadata is useful, but never authorizes an invented event row.
        with tempfile.TemporaryDirectory() as tmp:
            ev=Path(tmp)/"events.json"
            meta=Path(tmp)/"update-meta.json"
            ev.write_text(json.dumps([original],ensure_ascii=False),encoding="utf-8")
            meta.write_text("{}",encoding="utf-8")
            payload=b"%PDF-1.7\n"+b"P"*200
            source={"label":"令和9年2月・3月ホール催事予定表",
                    "months":["2027-02","2027-03"],"source_url":NEW.replace("event2612-2701","event2702-03")}
            with (patch.object(update_events,"EVENTS_FILE",ev),
                  patch.object(update_events,"META_FILE",meta),
                  patch("update_events.discover_page",
                        side_effect=RuntimeError("test: offline")),
                  patch("update_events.parse_event_guide",return_value=[]),
                  patch("update_events.find_schedule_pdfs",return_value=[source]),
                  patch("update_events.get",
                        return_value=type("Response",(),{"content":payload})()),
                  patch("update_events.parse_city_park_events",return_value=([],0)),
                  patch("update_events.parse_tourism_park_events",return_value=([],0)),
                  patch("update_events.parse_jr_inazawa_walks",
                        side_effect=RuntimeError("test: offline"))):
                update_events.main()
            result=json.loads(ev.read_text(encoding="utf-8"))
            m=json.loads(meta.read_text(encoding="utf-8"))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["date"],original["date"])
        self.assertEqual(result[0]["title"],original["title"])
        self.assertEqual(result[0]["time"],original["time"])
        self.assertEqual(result[0]["price"],original["price"])
        self.assertEqual(result[0]["venues"],["中ホール"])
        self.assertEqual(m["schedule_pdf_periods"][0]["status"],"awaiting_verification")
        self.assertEqual(m["schedule_review_candidates"][0]["months"],
                         ["2027-02","2027-03"])
        self.assertEqual(m["schedule_review_candidates"][0]["source_url"],NEW.replace("event2612-2701","event2702-03"))
        self.assertFalse(m["schedule_replaced"])
        self.assertEqual(m["schedule_pdf_review"],None)
        self.assertTrue(any("照合待ち" in n for n in m["notes"]))

if __name__=="__main__":
    unittest.main()
