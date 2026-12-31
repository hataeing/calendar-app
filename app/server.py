#!/usr/bin/env python3
"""캘린더 공유 일정·카테고리 API — nginx 정적 서버 대신 사용.
GET  /                → index.html
GET  /api/events      → 일정 JSON
POST /api/events      → 일정 저장 (body: 일정 배열, 대체)
GET  /api/categories  → 카테고리 JSON (default 항상 포함)
POST /api/categories  → 카테고리 저장 (body: 카테고리 배열, 대체)
"""

import copy
import json
import os
import re
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

DATA_DIR = os.environ.get("DATA_DIR", "/data")
EVENTS_FILE = os.path.join(DATA_DIR, "events.json")
CATEGORIES_FILE = os.path.join(DATA_DIR, "categories.json")
INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
FAVICON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "favicon.svg")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_CATEGORY = {
    "id": "default",
    "name": "기본",
    "description": "",
    "color": "#4f8cff",
    "icon": "calendar",
    "type": "allday",
}
CATEGORY_TYPES = ("allday", "timed", "recurring")
RECURRENCES = ("daily", "weekly", "monthly", "yearly")
ICONS = (
    "calendar",
    "calendar-days",
    "calendar-check",
    "calendar-clock",
    "calendar-heart",
    "calendar-plus",
    "calendar-minus",
    "calendar-x",
    "clock",
    "alarm-clock",
    "timer",
    "hourglass",
    "briefcase",
    "book-open",
    "graduation-cap",
    "school",
    "heart",
    "star",
    "bookmark",
    "flag",
    "home",
    "building",
    "map-pin",
    "plane",
    "car",
    "bus",
    "train",
    "bike",
    "coffee",
    "utensils",
    "shopping-cart",
    "shopping-bag",
    "gift",
    "party-popper",
    "cake",
    "ticket",
    "music",
    "film",
    "gamepad-2",
    "camera",
    "headphones",
    "mic",
    "palette",
    "brush",
    "code",
    "laptop",
    "smartphone",
    "monitor",
    "wifi",
    "mail",
    "phone",
    "message-circle",
    "users",
    "user",
    "hand-heart",
    "baby",
    "dumbbell",
    "pill",
    "stethoscope",
    "activity",
    "leaf",
    "sun",
    "moon",
    "cloud",
)
lock = threading.Lock()


def load_events():
    try:
        with open(EVENTS_FILE, encoding="utf-8") as f:
            arr = json.load(f)
        return arr if isinstance(arr, list) else []
    except (OSError, ValueError):
        return []


def _atomic_save(path, arr):
    os.makedirs(DATA_DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(arr, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_events(arr):
    _atomic_save(EVENTS_FILE, arr)


def default_category():
    return copy.deepcopy(DEFAULT_CATEGORY)


def normalize_category(c):
    out = dict(c)
    if not isinstance(out.get("description"), str):
        out["description"] = ""
    if out.get("type") not in CATEGORY_TYPES:
        out["type"] = "allday"
    if out.get("id") == "default":
        out["type"] = "allday"
    return out


def load_categories():
    try:
        with open(CATEGORIES_FILE, encoding="utf-8") as f:
            arr = json.load(f)
        if valid_categories(arr):
            return [normalize_category(c) for c in arr]
    except (OSError, ValueError):
        pass
    return [default_category()]


def save_categories(arr):
    _atomic_save(CATEGORIES_FILE, [normalize_category(c) for c in arr])


def valid_event(e):
    if not (
        isinstance(e, dict)
        and isinstance(e.get("id"), str)
        and isinstance(e.get("title"), str)
        and e["title"]
        and isinstance(e.get("date"), str)
        and DATE_RE.match(e["date"])
        and (
            e.get("time") in (None, "")
            or (isinstance(e.get("time"), str) and HHMM_RE.match(e["time"]))
        )
        and isinstance(e.get("color"), str)
        and COLOR_RE.match(e["color"])
    ):
        return False
    if "categoryId" in e and not isinstance(e.get("categoryId"), str):
        return False
    # 기간 일정: start/end는 선택 필드 (기존 date 전용 형식도 그대로 허용)
    start, end = e.get("start"), e.get("end")
    if start is not None and not (isinstance(start, str) and DATE_RE.match(start)):
        return False
    if end is not None and not (isinstance(end, str) and DATE_RE.match(end)):
        return False
    if start and end and end < start:
        return False

    # 반복일정: type과 무관하게 항상 검증한다 (type 없는 기존 형식도 포함).
    recurrence = e.get("recurrence")
    if "recurrence" in e and recurrence not in RECURRENCES:
        return False
    if "repeatUntil" in e:
        until = e.get("repeatUntil")
        if not isinstance(until, str) or not DATE_RE.match(until):
            return False
        if not recurrence or until < e["date"]:
            return False
    if recurrence:
        if e.get("type") != "allday":
            return False
        if (start and start != e["date"]) or (end and end != e["date"]):
            return False
        if e.get("startTime") not in (None, "") or e.get("endTime") not in (None, ""):
            return False
        if e.get("time") not in (None, ""):
            return False

    etype = e.get("type")
    if etype is None:
        return True
    if etype not in ("allday", "timed"):
        return False
    if etype == "allday":
        st, et = e.get("startTime"), e.get("endTime")
        has_st, has_et = st not in (None, ""), et not in (None, "")
        if has_st != has_et:
            return False
        if has_st:
            if not (
                isinstance(st, str)
                and HHMM_RE.match(st)
                and isinstance(et, str)
                and HHMM_RE.match(et)
            ):
                return False
            s = start or e["date"]
            en = end or e["date"]
            if s == en and not et > st:
                return False
        return True
    st, et = e.get("startTime"), e.get("endTime")
    if not (
        isinstance(st, str)
        and HHMM_RE.match(st)
        and isinstance(et, str)
        and HHMM_RE.match(et)
    ):
        return False
    s = start or e["date"]
    en = end or e["date"]
    if s != e["date"] or s > en:
        return False
    return s < en or et > st


def normalize_event(e):
    out = dict(e)
    if out.get("categoryId") == "":
        out.pop("categoryId", None)
    if out.get("type") == "allday" and not out.get("recurrence"):
        # order2 요청 4: allday의 유효한 선택 시간은 제거하지 않고 보존한다.
        st, et = out.get("startTime"), out.get("endTime")
        if st in (None, "") and et in (None, ""):
            out.pop("startTime", None)
            out.pop("endTime", None)
    if out.get("recurrence"):
        out.pop("startTime", None)
        out.pop("endTime", None)
    return out


def valid_category(c):
    if not (
        isinstance(c, dict)
        and isinstance(c.get("id"), str)
        and bool(c["id"].strip())
        and isinstance(c.get("name"), str)
        and bool(c["name"].strip())
        and len(c["name"]) <= 50
        and (
            c.get("description") is None
            or (isinstance(c.get("description"), str) and len(c["description"]) <= 200)
        )
        and isinstance(c.get("color"), str)
        and bool(COLOR_RE.match(c["color"]))
        and c.get("icon") in ICONS
    ):
        return False
    if "type" in c and c.get("type") not in CATEGORY_TYPES:
        return False
    ctype = c.get("type", "allday")
    if ctype not in CATEGORY_TYPES:
        return False
    if c["id"] == "default" and ctype != "allday":
        return False
    return True


def valid_categories(arr):
    if not isinstance(arr, list) or not all(valid_category(c) for c in arr):
        return False
    ids = [c["id"] for c in arr]
    if len(ids) != len(set(ids)):
        return False
    defaults = [c for c in arr if c["id"] == "default"]
    return len(defaults) == 1 and defaults[0]["name"] == "기본"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code, body=b"", ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _read_json(self):
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > 5_000_000:
            raise ValueError("bad content length")
        return json.loads(self.rfile.read(n))

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/events":
            with lock:
                body = json.dumps(load_events(), ensure_ascii=False).encode()
            self._send(200, body)
        elif path == "/api/categories":
            with lock:
                body = json.dumps(load_categories(), ensure_ascii=False).encode()
            self._send(200, body)
        elif path in ("/", "/index.html"):
            try:
                with open(INDEX_FILE, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                self._send(500, b"index.html missing", "text/plain")
        elif path == "/favicon.svg":
            try:
                with open(FAVICON_FILE, "rb") as f:
                    self._send(200, f.read(), "image/svg+xml")
            except OSError:
                self._send(404, b'{"error":"not found"}')
        elif path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send(404, b'{"error":"not found"}')

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/events", "/api/categories"):
            self._send(404, b'{"error":"not found"}')
            return
        try:
            arr = self._read_json()
            if path == "/api/events":
                if not isinstance(arr, list) or not all(valid_event(e) for e in arr):
                    raise ValueError("invalid")
                arr = [normalize_event(e) for e in arr]
            elif not valid_categories(arr):
                raise ValueError("invalid")
        except (ValueError, OSError, UnicodeDecodeError):
            self._send(400, b'{"error":"invalid payload"}')
            return
        try:
            with lock:
                if path == "/api/events":
                    save_events(arr)
                else:
                    save_categories(arr)
        except OSError:
            self._send(500, b'{"error":"save failed"}')
            return
        self._send(200, json.dumps({"ok": True, "count": len(arr)}).encode())

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "80"))
    print(f"calendar API listening on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
