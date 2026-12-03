import json
from pathlib import Path
import unittest

from update_events import dedupe

from event_integrity import (
    city_verified, combine_performance, same_performance, time_parts, source_rank, field_provenance,
)


def event(time, **extra):
    return {"date": "2026-10-31", "title": "演奏会", "hall": "中ホール", "time": time, **extra}


class IdentityAndEvidenceTests(unittest.TestCase):
    def test_two_explicit_performances_remain_distinct(self):
        self.assertFalse(same_performance(event("開演10:00"), event("開演18:00")))
        self.assertFalse(same_performance(event("10:00〜"), event("18:00〜")))
        self.assertFalse(same_performance(event("13:00〜 / 17:30〜"), event("13:00〜")))

    def test_doors_are_not_mistaken_for_start(self):
        self.assertEqual(time_parts("開場17:30／開演18:00"), (("18:00",), ("17:30",)))
        self.assertTrue(same_performance(event("開場17:30／開演18:00"), event("開演18:00")))
        self.assertFalse(same_performance(event("開場17:30"), event("開演18:00")))

    def test_duplicate_merge_preserves_selected_verified_end(self):
        full = event("開場09:40／開演10:00（終演10:30）")
        self.assertEqual(combine_performance(full, full)["time"], full["time"])
        full = event("開場09:40／開演10:00／終演10:30")
        self.assertEqual(combine_performance(full, full)["time"],
                         "開場09:40／開演10:00（終演10:30）")
        self.assertFalse(same_performance(full, event("開演11:00")))

    def test_component_rank_survives_repeated_merges(self):
        guide = dict(source_type="city_event_guide",
                     source_url="https://www.city.inazawa.aichi.jp/ica/0000002507.html",
                     source_verified=True, verified_fields=["time"])
        schedule = dict(guide, source_type="city_schedule",
                        source_url="https://www.city.inazawa.aichi.jp/ica/0000004875.html")
        old = event("開場09:40／開演10:00（終演10:30）", **schedule)
        mixed = combine_performance(old, event("10:00〜", **guide))
        self.assertEqual(mixed["time"], old["time"])
        self.assertEqual(mixed["time_component_sources"]["end"]["proof"]["source_type"], "city_schedule")
        revised = combine_performance(mixed, event("10:00〜10:45", **guide))
        self.assertEqual(revised["time"], "開場09:40／開演10:00（終演10:45）")
        self.assertEqual(revised["time_component_sources"]["door"]["proof"]["source_type"], "city_schedule")

    def test_unknown_time_requires_evidence(self):
        self.assertFalse(same_performance(event(""), event("18:00〜")))
        self.assertFalse(same_performance(event(""), event("")))
        self.assertFalse(same_performance(event("", official_url="https://example.org/event"),
                                          event("", official_url="https://example.org/event")))
        self.assertTrue(same_performance(event("", performance_id="verified-show"),
                                         event("", performance_id="verified-show")))


    def test_exact_same_source_record_can_identify_unknown_time(self):
        a = event(
            "", source="event_guide",
            official_url="https://www.city.inazawa.aichi.jp/ica/0000002507.html",
        )
        b = event(
            "", source="event_guide",
            source_type="city_schedule",
            source_url="https://www.city.inazawa.aichi.jp/ica/0000002507.html",
        )
        self.assertTrue(same_performance(a, b))

        self.assertFalse(same_performance(
            a,
            event("", source="event_guide", official_url="https://example.org/event"),
        ))
        self.assertFalse(same_performance(
            a,
            event("", source="other", official_url=a["official_url"]),
        ))
        self.assertFalse(same_performance(
            event("13:00〜", source="event_guide", official_url=a["official_url"]),
            event("17:00〜", source="event_guide", official_url=a["official_url"]),
        ))

    def test_reviewed_performance_identity_supports_correction(self):
        self.assertTrue(same_performance(event("10:00〜", performance_id="show-a"),
                                         event("10:30〜", performance_id="show-a")))
        self.assertFalse(same_performance(event("18:00〜", performance_id="show-b"),
                                          event("18:00〜", performance_id="show-a")))

    def test_field_specific_city_evidence(self):
        city = event("18:00〜", source_type="city_official", source_verified=True,
                     source_url="https://www.city.inazawa.aichi.jp/0000123456.html",
                     hall_source_type="x", hall_source_url="https://x.com/post/1")
        self.assertTrue(city_verified(city, "time"))
        self.assertFalse(city_verified(city, "hall"))
        auto = event("17:00〜", price="500円", hall="中ホール")
        result = combine_performance(auto, city)
        self.assertEqual(result["time"], "18:00〜")
        self.assertEqual(result["price"], "500円")
        self.assertFalse(city_verified(result, "hall"))

    def test_verified_field_ranking_and_protection(self):
        base=event('開演18:00',source_type='x',source_url='https://x.com/a/status/1',source_verified=True,verified_fields=['time'])
        city=event('開演18:00',source_type='city_schedule',source_url='https://www.city.inazawa.aichi.jp/ica/0000002507.html',source_verified=True,verified_fields=['time'])
        official=event('開演18:00',source_type='event_official',source_url='https://example.org/events/1',source_verified=True,event_specific=True,verified_fields=['time'])
        self.assertEqual([source_rank(x,'time') for x in (base,city,official)],[1,2,4])
        merged=combine_performance(base,city)
        self.assertEqual(merged['field_sources']['time']['source_type'],'city_schedule')
        merged=combine_performance(merged,official)
        self.assertEqual(merged['field_sources']['time']['source_type'],'event_official')
        self.assertEqual(source_rank(event('開演18:00',source_type='event_official',source_url='https://example.org',source_verified=True),'time'),0)

    def test_unverified_city_link_is_not_verification(self):
        item = event("18:00〜", source="event_guide",
                     official_url="https://www.city.inazawa.aichi.jp/ica/0000002507.html")
        self.assertFalse(city_verified(item, "time"))
        item.update(source_verified=True, verified_fields=["title", "date"])
        self.assertFalse(city_verified(item, "time"))
        self.assertTrue(city_verified(item, "title"))

    def test_shared_merge_contract_fixture(self):
        fixture_path = Path(__file__).with_name("event_merge_contract.json")
        cases = json.loads(fixture_path.read_text(encoding="utf-8"))
        for case in cases:
            with self.subTest(case=case["name"]):
                merged = dedupe(case["base"] + case["manual"])
                self.assertEqual(len(merged), case["expected"]["count"])
                self.assertEqual([event.get("time", "") for event in merged], case["expected"]["times"])
                if "price" in case["expected"]:
                    self.assertEqual(merged[0].get("price"), case["expected"]["price"])
                if "time_source" in case["expected"]:
                    self.assertEqual(field_provenance(merged[0], "time")["source_type"],
                                     case["expected"]["time_source"])




if __name__ == "__main__":
    unittest.main()
