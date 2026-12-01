import unittest
import hashlib
import requests
from types import SimpleNamespace
from unittest.mock import patch

from event_integrity import source_rank, field_provenance
from jr_walking_web import (SEARCH_API, HOME, parse_jr_inazawa_walks,
                            discover_brochure_review, JrSearchUnavailable, NoJrCourse)


class JrWalkingWebTests(unittest.TestCase):
    def test_only_exact_inazawa_start_station_is_returned(self):
        rows = [
            {
                "station_name": "稲沢",
                "open_year": "2026",
                "open_month": "10",
                "open_day": "18",
                "detail_page": "/course/detail/123",
                "title": "歴史を歩く稲沢コース",
            },
            {
                "station_name": "稲沢駅",
                "open_year": "2026",
                "open_month": "10",
                "open_day": "19",
                "detail_page": "/course/detail/should-not-match",
                "title": "表記違い",
            },
            {
                "station_name": "尾張一宮",
                "open_year": "2026",
                "open_month": "10",
                "open_day": "20",
                "detail_page": "/course/detail/other-station",
                "title": "他駅コース",
            },
        ]
        search = SimpleNamespace(json=lambda: {"result_list": rows})
        detail = SimpleNamespace(text="<html><body>スタート受付時間 08:30～11:00</body></html>")

        def fake_get(url):
            if url.startswith(SEARCH_API + "?stname="):
                return search
            if url == "https://walking.jr-central.co.jp/course/detail/123":
                return detail
            self.fail(f"Unexpected JR URL: {url}")

        with patch("jr_walking_web._get", side_effect=fake_get):
            events, source = parse_jr_inazawa_walks()

        self.assertEqual(source, SEARCH_API)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["date"], "2026-10-18")
        self.assertEqual(event["hall"], "JR稲沢駅")
        self.assertEqual(event["venues"], ["JR稲沢駅"])
        self.assertEqual(event["time"], "08:30〜11:00")
        self.assertEqual(event["title"], "JR東海 さわやかウォーキング「歴史を歩く稲沢コース」")
        self.assertEqual(event["source"], "jr_walking")
        self.assertEqual(event["official_url"], "https://walking.jr-central.co.jp/course/detail/123")
        self.assertEqual(event["source_type"], "event_official")
        self.assertTrue(event["source_url"].startswith(SEARCH_API + "?stname="))
        for field in ("date", "title", "hall", "official_url"):
            self.assertEqual(field_provenance(event, field)["source_url"], event["source_url"])
        self.assertEqual(field_provenance(event, "time")["source_url"], event["official_url"])
        self.assertTrue(event["source_verified"])
        self.assertTrue(event["event_specific"])
        self.assertEqual(event["verified_fields"], ["date", "title", "hall", "time"])
        self.assertEqual(source_rank(event, "date"), 4)
        self.assertEqual(source_rank(event, "title"), 4)
        self.assertEqual(source_rank(event, "hall"), 4)
        self.assertEqual(source_rank(event, "time"), 4)
        self.assertEqual(source_rank(event, "price"), 0)

    def test_invalid_detail_path_is_not_accepted(self):
        rows = [{
            "station_name": "稲沢",
            "open_year": "2026",
            "open_month": "10",
            "open_day": "18",
            "detail_page": "/course/list/123",
            "title": "不正な詳細URL",
        }]
        search = SimpleNamespace(json=lambda: {"result_list": rows})
        with patch("jr_walking_web._get", return_value=search):
            with self.assertRaisesRegex(RuntimeError, "既存JRデータ維持"):
                parse_jr_inazawa_walks()

    def test_no_inazawa_course_fails_closed(self):
        search = SimpleNamespace(json=lambda: {"result_list": [{
            "station_name": "尾張一宮",
            "open_year": "2026",
            "open_month": "10",
            "open_day": "18",
            "detail_page": "/course/detail/999",
            "title": "他駅コース",
        }]})
        with patch("jr_walking_web._get", return_value=search):
            with self.assertRaisesRegex(RuntimeError, "既存JRデータ維持"):
                parse_jr_inazawa_walks()

    def test_refused_api_is_not_an_empty_search(self):
        response = requests.Response()
        response.status_code = 403
        with patch("jr_walking_web._get", side_effect=requests.HTTPError(response=response)):
            with self.assertRaises(JrSearchUnavailable):
                parse_jr_inazawa_walks()

    def test_zero_courses_is_distinct_from_malformed_response(self):
        search = SimpleNamespace(json=lambda: {"result_list": []})
        with patch("jr_walking_web._get", return_value=search):
            with self.assertRaises(NoJrCourse):
                parse_jr_inazawa_walks()
        search = SimpleNamespace(json=lambda: {"result_list": [{}]})
        with patch("jr_walking_web._get", return_value=search):
            with self.assertRaisesRegex(RuntimeError, "駅名が不正"):
                parse_jr_inazawa_walks()

    def test_brochure_hash_does_not_claim_zero_courses(self):
        url = "https://walking.jr-central.co.jp/_pdf/SW_autumn.pdf"
        data = b"%PDF-1.7\\n" + b"x" * 120
        home = SimpleNamespace(text='<a href="/_pdf/SW_autumn.pdf">パンフレット</a>'
            '<a href="/_pdf/SW_autumn.pdf">パンフレットはこちら</a>'
            '<a href="https://evil.example.com/_pdf/fake.pdf">パンフレット</a>')
        with patch("jr_walking_web._get", side_effect=[home, SimpleNamespace(content=data)]) as get:
            first = discover_brochure_review()
        self.assertEqual(first["source_url"],url)
        self.assertEqual(first["sha256"],hashlib.sha256(data).hexdigest())
        self.assertEqual(first["status"],"review_required")
        self.assertTrue(first["changed"])
        self.assertEqual(get.call_args_list[0].args,(HOME,))
        with patch("jr_walking_web._get", side_effect=[home, SimpleNamespace(content=data)]):
            second = discover_brochure_review(first)
        self.assertFalse(second["changed"])
        self.assertEqual(second["status"],"review_required")

    def test_ambiguous_brochures_never_select_arbitrarily(self):
        home = SimpleNamespace(text='<a href="/_pdf/one.pdf">パンフレット</a>'
                                     '<a href="/_pdf/two.pdf">パンフレット</a>')
        with patch("jr_walking_web._get",return_value=home) as get:
            with self.assertRaisesRegex(RuntimeError,"一意"):
                discover_brochure_review()
        self.assertEqual(get.call_count,1)

    def test_detail_failure_retains_confirmed_course_without_guessing_time(self):
        search = SimpleNamespace(json=lambda: {"result_list":[{
            "station_name":"稲沢","open_year":"2027","open_month":"1","open_day":"15",
            "detail_page":"/course/detail/123.html","title":"テストコース"}]})
        with patch("jr_walking_web._get", side_effect=[search,requests.ConnectionError("offline")]):
            events,_=parse_jr_inazawa_walks()
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["time"],"")
        self.assertEqual(events[0]["verified_fields"],["date","title","hall"])
        for field in ("date", "title", "hall", "official_url"):
            self.assertTrue(field_provenance(events[0], field)["source_url"].startswith(SEARCH_API + "?stname="))
            self.assertEqual(source_rank(events[0], field), 4)
        self.assertEqual(source_rank(events[0], "time"), 0)
        self.assertNotIn("time", events[0]["field_sources"])

    def test_unexpected_api_shape_is_rejected(self):
        search = SimpleNamespace(json=lambda: {"unexpected": []})
        with patch("jr_walking_web._get", return_value=search):
            with self.assertRaisesRegex(RuntimeError, "形式が想定外"):
                parse_jr_inazawa_walks()


if __name__ == "__main__":
    unittest.main()
