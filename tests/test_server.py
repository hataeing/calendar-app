#!/usr/bin/env python3
"""Server API and validation tests (stdlib only)."""

import copy
import http.client
import importlib.util
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "app" / "server.py"
DATA_FILE = ROOT / "data" / "events.json"
CATEGORIES_FILE = ROOT / "data" / "categories.json"

_tmp = tempfile.mkdtemp(prefix="calendar-test-")
os.environ["DATA_DIR"] = _tmp
spec = importlib.util.spec_from_file_location("calendar_server", SERVER_PATH)
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)

DEFAULT = {
    "id": "default",
    "name": "기본",
    "description": "",
    "color": "#4f8cff",
    "icon": "calendar",
    "type": "allday",
}
EVENT = {
    "id": "e1",
    "date": "2026-12-31",
    "title": "test",
    "time": "",
    "color": "#4f8cff",
}


def category(**kw):
    c = dict(DEFAULT)
    c.update(kw)
    return c


class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp, ignore_errors=True)
        os.makedirs(_tmp)


class ValidationTests(Base):
    def test_existing_events_file_passes(self):
        events = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        self.assertTrue(events)
        for event in events:
            self.assertTrue(srv.valid_event(event), event)

    def test_legacy_event_without_type_passes(self):
        self.assertTrue(srv.valid_event(EVENT))

    def test_timed_event_validation(self):
        timed = dict(EVENT, type="timed", startTime="09:00", endTime="10:30")
        self.assertTrue(srv.valid_event(timed))
        for bad in (
            dict(timed, endTime="09:00"),
            dict(timed, startTime="99:99"),
            dict(timed, endTime="10:00", start="2026-12-30", end="2026-12-31"),
            dict(timed, endTime=None),
        ):
            self.assertFalse(srv.valid_event(bad), bad)

    def test_timed_multi_day_validation_and_normalization(self):
        multi = dict(
            EVENT,
            type="timed",
            date="2026-12-15",
            start="2026-12-15",
            end="2026-12-17",
            startTime="14:00",
            endTime="10:00",
            time="14:00",
        )
        self.assertTrue(srv.valid_event(multi))
        out = srv.normalize_event(multi)
        self.assertEqual(out["start"], "2026-12-15")
        self.assertEqual(out["end"], "2026-12-17")
        self.assertEqual(out["startTime"], "14:00")
        self.assertEqual(out["endTime"], "10:00")
        self.assertEqual(out["time"], "14:00")

        # 여러 날이면 종료시간이 시작시간과 같거나 빨라도 된다.
        for et in ("10:00", "14:00", "08:00"):
            self.assertTrue(srv.valid_event(dict(multi, endTime=et)), et)
        # 하루짜리는 종료시간 > 시작시간이어야 한다.
        one_day = dict(
            EVENT,
            type="timed",
            date="2026-12-15",
            start="2026-12-15",
            end="2026-12-15",
            startTime="14:00",
            endTime="14:00",
        )
        self.assertFalse(srv.valid_event(one_day))
        self.assertTrue(srv.valid_event(dict(one_day, endTime="15:00")))
        # 다일 timed 오류: 시작일/date 불일치, 종료일 < 시작일, 시간 누락/형식 오류.
        for bad in (
            dict(multi, start="2026-12-14"),
            dict(multi, end="2026-12-14"),
            dict(multi, startTime=None),
            dict(multi, endTime=""),
            dict(multi, endTime="9:00"),
            dict(multi, date="2026-12-16"),
            dict(multi, end="2026-12-15", startTime="14:00", endTime="10:00"),
        ):
            self.assertFalse(srv.valid_event(bad), bad)

    def test_timed_multi_day_without_start_end_rejected(self):
        ev = dict(
            EVENT,
            type="timed",
            startTime="09:00",
            endTime="10:00",
            start="2026-12-30",
            end="2026-12-31",
        )
        self.assertFalse(srv.valid_event(ev))

    def test_allday_selected_time_validation_and_normalization(self):
        # order2 요청 4: order1의 "allday 시간 제거" 규칙을 대체한다.
        ev = dict(EVENT, type="allday", startTime="09:00", endTime="10:00")
        self.assertTrue(srv.valid_event(ev))
        out = srv.normalize_event(ev)
        self.assertEqual(out["startTime"], "09:00")
        self.assertEqual(out["endTime"], "10:00")
        self.assertEqual(out["time"], "")
        self.assertFalse(srv.valid_event(dict(EVENT, type="other")))

        for bad in (
            dict(ev, endTime=None),
            dict(ev, startTime=None),
            dict(ev, startTime="", endTime="10:00"),
            dict(ev, startTime="9:00", endTime="10:00"),
            dict(ev, startTime="09:00", endTime="10:60"),
            dict(ev, startTime="10:00", endTime="10:00"),
            dict(ev, startTime="11:00", endTime="10:00"),
            dict(
                ev,
                date="2026-12-31",
                start="2026-12-31",
                end="2026-12-31",
                startTime="11:00",
                endTime="10:00",
            ),
        ):
            self.assertFalse(srv.valid_event(bad), bad)

        # 여러 날 일정은 시작일 시작시간이 종료일 종료시간보다 늦어도 된다.
        multi = dict(
            ev,
            date="2026-12-15",
            start="2026-12-15",
            end="2026-12-17",
            startTime="14:00",
            endTime="10:00",
        )
        self.assertTrue(srv.valid_event(multi))
        self.assertEqual(srv.normalize_event(multi)["startTime"], "14:00")
        self.assertEqual(srv.normalize_event(multi)["endTime"], "10:00")

        # 빈 문자열 한쪽/양쪽 처리
        self.assertTrue(srv.valid_event(dict(ev, startTime="", endTime="")))
        out_empty = srv.normalize_event(dict(ev, startTime="", endTime=""))
        self.assertNotIn("startTime", out_empty)
        self.assertNotIn("endTime", out_empty)

    def test_allday_legacy_time_preserved(self):
        ev = dict(EVENT, type="allday", time="09:00")
        self.assertTrue(srv.valid_event(ev))
        self.assertEqual(srv.normalize_event(ev)["time"], "09:00")

    def test_recurrence_validation(self):
        rec = dict(EVENT, type="allday", recurrence="daily")
        for value in ("daily", "weekly", "monthly", "yearly"):
            ev = dict(rec, recurrence=value)
            self.assertTrue(srv.valid_event(ev), value)
            self.assertTrue(srv.valid_event(dict(ev, repeatUntil="2026-12-31")))
            self.assertTrue(srv.valid_event(dict(ev, repeatUntil="2027-01-01")))
            self.assertFalse(srv.valid_event(dict(ev, repeatUntil="2026-12-30")))
            self.assertFalse(srv.valid_event(dict(ev, repeatUntil="")))
            self.assertFalse(srv.valid_event(dict(ev, repeatUntil="2027-1-1")))
            self.assertFalse(
                srv.valid_event(dict(ev, repeatUntil="2027-01-01", start="2026-12-30"))
            )
            self.assertFalse(
                srv.valid_event(dict(ev, start="2026-12-31", end="2027-01-01"))
            )
            self.assertTrue(
                srv.valid_event(dict(ev, start="2026-12-31", end="2026-12-31"))
            )
            self.assertFalse(srv.valid_event(dict(ev, startTime="09:00")))
            self.assertFalse(srv.valid_event(dict(ev, endTime="10:00")))
            self.assertTrue(srv.valid_event(dict(ev, startTime="", endTime="")))
            self.assertTrue(srv.valid_event(dict(ev, time="")))
            self.assertFalse(srv.valid_event(dict(ev, time="09:00")))

        self.assertTrue(srv.valid_event(dict(rec, type="allday", startTime="")))
        self.assertFalse(srv.valid_event(dict(rec, type="timed")))
        self.assertFalse(srv.valid_event({k: v for k, v in rec.items() if k != "type"}))
        self.assertFalse(srv.valid_event(dict(EVENT, recurrence="")))
        self.assertFalse(srv.valid_event(dict(EVENT, recurrence="hourly")))
        self.assertFalse(srv.valid_event(dict(EVENT, repeatUntil="2027-01-01")))
        self.assertFalse(
            srv.valid_event(dict(EVENT, recurrence="daily", repeatUntil=""))
        )
        # type이 없어도 repeatUntil 단독은 거부한다.
        self.assertFalse(srv.valid_event(dict(EVENT, repeatUntil="2027-01-01")))

    def test_event_category_id_validation(self):
        self.assertTrue(srv.valid_event(dict(EVENT, categoryId="default")))
        self.assertTrue(srv.valid_event(dict(EVENT, categoryId="")))
        self.assertFalse(srv.valid_event(dict(EVENT, categoryId=1)))

    def test_legacy_time_format_strict(self):
        self.assertTrue(srv.valid_event(dict(EVENT, time="09:00")))
        self.assertFalse(srv.valid_event(dict(EVENT, time="99:99")))
        self.assertFalse(srv.valid_event(dict(EVENT, time="9:00")))

    def test_categories_validation(self):
        self.assertTrue(srv.valid_categories([category()]))
        self.assertTrue(
            srv.valid_categories([category(), category(id="work", name="업무")])
        )
        for kind in ("allday", "timed", "recurring"):
            self.assertTrue(
                srv.valid_categories(
                    [category(), category(id="work", name="업무", type=kind)]
                )
            )
        # type 없는 기존 카테고리는 allday로 읽는다.
        no_type = category()
        no_type.pop("type")
        self.assertTrue(srv.valid_categories([no_type]))
        self.assertEqual(srv.normalize_category(no_type)["type"], "allday")
        bad_default = category(type="timed")
        self.assertFalse(srv.valid_categories([bad_default]))
        self.assertFalse(srv.valid_categories([category(type="recurring")]))
        self.assertFalse(
            srv.valid_categories(
                [category(), category(id="work", name="업무", type="nope")]
            )
        )

        bad_cases = [
            "nope",
            [],
            [category(id="work")],
            [category(name="다른이름")],
            [category(), category()],
            [category(icon="unknown-icon")],
            [category(color="red")],
            [category(name="")],
            [category(name="x" * 51)],
            [category(description="x" * 201)],
            [category(), category(id="work", name="업무", color="#12345")],
            [category(), category(id="work", name="")],
        ]
        for arr in bad_cases:
            self.assertFalse(srv.valid_categories(arr), arr)

    def test_missing_categories_file_returns_default(self):
        self.assertEqual(srv.load_categories(), [DEFAULT])

    def test_save_and_load_categories_normalizes_description_and_type(self):
        no_type = category()
        no_type.pop("type")
        srv.save_categories([no_type, category(id="work", name="업무", type="timed")])
        loaded = srv.load_categories()
        self.assertEqual(loaded[0]["id"], "default")
        self.assertEqual(loaded[0]["type"], "allday")
        self.assertEqual(loaded[1]["description"], "")
        self.assertEqual(loaded[1]["type"], "timed")

    def test_existing_categories_file_reads_with_allday_type(self):
        shutil.copy(CATEGORIES_FILE, Path(_tmp, "categories.json"))
        loaded = srv.load_categories()
        self.assertEqual(len(loaded), 3)
        self.assertEqual([c["type"] for c in loaded], ["allday", "allday", "timed"])
        self.assertEqual(loaded[0]["id"], "default")

    def test_corrupt_categories_file_returns_default(self):
        Path(_tmp, "categories.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(srv.load_categories(), [DEFAULT])


class ApiTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def test_index_and_original_events(self):
        code, body = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn(b"<!DOCTYPE html>", body)
        self.assertIn(
            b'<link rel="icon" type="image/svg+xml" href="/favicon.svg">', body
        )
        expected = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        shutil.copy(DATA_FILE, Path(_tmp, "events.json"))
        code, body = self.request("/api/events")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), expected)

    def test_favicon_routes(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/favicon.svg")
        with urllib.request.urlopen(req) as res:
            self.assertEqual(res.status, 200)
            self.assertEqual(res.headers.get("Content-Type"), "image/svg+xml")
            body = res.read()
        self.assertIn(b"<svg", body)
        self.assertIn(b"#3d6bcc", body)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/favicon.ico")
        res = conn.getresponse()
        body = res.read()
        self.assertEqual(res.status, 204)
        self.assertEqual(body, b"")
        conn.close()

    def test_categories_round_trip_and_validation(self):
        code, body = self.request("/api/categories")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), [DEFAULT])

        work = category(
            id="work",
            name="업무",
            description="일",
            color="#3fb27f",
            icon="briefcase",
            type="timed",
        )
        code, _ = self.request("/api/categories", [DEFAULT, work])
        self.assertEqual(code, 200)
        code, body = self.request("/api/categories")
        stored = json.loads(body)
        self.assertEqual([c["id"] for c in stored], ["default", "work"])
        self.assertEqual(stored[1]["type"], "timed")

        for bad in (
            [work],
            [category(name="기본아님")],
            [category(type="timed")],
            [category(type="recurring")],
            [category(), category(id="work", name="업무", type="nope")],
            [category(), category(icon="nope")],
            [category(), category(id="x", name="x", color="#zzzzzz")],
            [category(), category(id="x", name="", color="#112233")],
            [category(), category(id="x", name="x", description="x" * 201)],
            [category(), category()],
        ):
            code, _ = self.request("/api/categories", bad)
            self.assertEqual(code, 400, bad)

    def test_legacy_categories_api_normalizes_type(self):
        shutil.copy(CATEGORIES_FILE, Path(_tmp, "categories.json"))
        code, body = self.request("/api/categories")
        self.assertEqual(code, 200)
        stored = json.loads(body)
        self.assertEqual(len(stored), 3)
        self.assertEqual([c["type"] for c in stored], ["allday", "allday", "timed"])

    def test_events_post_and_allday_time_preserved(self):
        allday = dict(
            EVENT,
            id="a1",
            type="allday",
            start="2026-12-15",
            end="2026-12-17",
            startTime="14:00",
            endTime="10:00",
        )
        timed = dict(
            EVENT,
            id="t2",
            type="timed",
            startTime="09:00",
            endTime="10:00",
            time="09:00",
        )
        recurring = dict(
            EVENT,
            id="r1",
            type="allday",
            recurrence="monthly",
            repeatUntil="2027-06-30",
        )
        code, _ = self.request("/api/events", [EVENT, allday, timed, recurring])
        self.assertEqual(code, 200)
        code, body = self.request("/api/events")
        self.assertEqual(code, 200)
        stored = json.loads(body)
        self.assertEqual(len(stored), 4)
        self.assertEqual(stored[1]["startTime"], "14:00")
        self.assertEqual(stored[1]["endTime"], "10:00")
        self.assertEqual(stored[2]["startTime"], "09:00")
        self.assertEqual(stored[3]["recurrence"], "monthly")
        self.assertEqual(stored[3]["repeatUntil"], "2027-06-30")

    def test_events_post_multi_day_timed_round_trip(self):
        multi = dict(
            EVENT,
            id="md1",
            type="timed",
            date="2026-12-15",
            start="2026-12-15",
            end="2026-12-17",
            startTime="14:00",
            endTime="10:00",
            time="14:00",
        )
        code, _ = self.request("/api/events", [multi])
        self.assertEqual(code, 200)
        code, body = self.request("/api/events")
        self.assertEqual(code, 200)
        stored = json.loads(body)
        self.assertEqual(stored, [multi])

    def test_post_rejects_empty_and_oversized_body(self):
        for length in (0, 5_000_001):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            conn.putrequest("POST", "/api/events")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(length))
            conn.endheaders()
            res = conn.getresponse()
            res.read()
            self.assertEqual(res.status, 400, length)
            conn.close()

    def test_events_post_rejects_bad_payloads(self):
        for bad in (
            {"not": "a list"},
            [dict(EVENT, type="timed", startTime="10:00", endTime="09:00")],
            [dict(EVENT, type="timed", startTime="99:99", endTime="10:00")],
            [
                dict(
                    EVENT,
                    type="timed",
                    startTime="09:00",
                    endTime="10:00",
                    start="2026-12-30",
                    end="2026-12-31",
                )
            ],
            [dict(EVENT, type="unknown")],
            [dict(EVENT, time="99:99")],
            [dict(EVENT, title="")],
            [dict(EVENT, type="allday", startTime="09:00")],
            [dict(EVENT, type="allday", startTime="09:00", endTime="99:99")],
            [dict(EVENT, type="allday", startTime="10:00", endTime="09:00")],
            [dict(EVENT, type="allday", recurrence="daily", startTime="09:00")],
            [dict(EVENT, type="allday", recurrence="daily", time="09:00")],
            [dict(EVENT, type="allday", recurrence="daily", repeatUntil="")],
            [dict(EVENT, type="allday", recurrence="daily", repeatUntil="2026-12-30")],
            [dict(EVENT, repeatUntil="2027-01-01")],
            [dict(EVENT, type="timed", recurrence="daily")],
        ):
            code, _ = self.request("/api/events", bad)
            self.assertEqual(code, 400, bad)


if __name__ == "__main__":
    unittest.main()
