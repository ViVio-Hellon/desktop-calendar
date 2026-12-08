import io
import socket
import unittest
import urllib.error

from desktop_calendar.ical.fetch import FetchError, fetch_text

URL = "https://calendar.google.com/calendar/ical/secret-token/basic.ics"


class Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Opener:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def open(self, req, timeout=None):
        self.calls.append((req, timeout))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FetchTest(unittest.TestCase):
    def test_ok_strips_bom(self):
        op = Opener(Resp("﻿BEGIN:VCALENDAR\r\n日本".encode("utf-8")))
        self.assertEqual(fetch_text(URL, opener=op), "BEGIN:VCALENDAR\r\n日本")
        self.assertEqual(op.calls[0][1], 30)

    def test_http_error(self):
        err = urllib.error.HTTPError(URL, 404, "Not Found", {}, None)
        with self.assertRaises(FetchError) as cm:
            fetch_text(URL, opener=Opener(err))
        self.assertEqual(cm.exception.kind, "http")
        self.assertEqual(cm.exception.status, 404)
        self.assertNotIn("secret-token", str(cm.exception))
        self.assertNotIn("secret-token", repr(cm.exception.args))

    def test_connection_failure(self):
        err = urllib.error.URLError(OSError("boom " + URL))
        with self.assertRaises(FetchError) as cm:
            fetch_text(URL, opener=Opener(err))
        self.assertEqual(cm.exception.kind, "network")
        self.assertNotIn("secret-token", str(cm.exception))

    def test_timeout(self):
        with self.assertRaises(FetchError) as cm:
            fetch_text(URL, opener=Opener(socket.timeout("timed out")))
        self.assertEqual(cm.exception.kind, "network")

    def test_too_large(self):
        op = Opener(Resp(b"a" * (21 * 1024 * 1024)))
        with self.assertRaises(FetchError) as cm:
            fetch_text(URL, opener=op)
        self.assertEqual(cm.exception.kind, "too_large")

    def test_exactly_limit_ok(self):
        self.assertEqual(len(fetch_text(URL, opener=Opener(Resp(b"a" * 10)), limit=10)), 10)

    def test_rejects_non_https(self):
        with self.assertRaises(ValueError):
            fetch_text("http://example.com/a.ics", opener=Opener(Resp(b"")))

    def test_bad_utf8_is_fetch_error(self):
        with self.assertRaises(FetchError) as cm:
            fetch_text(URL, opener=Opener(Resp(b"\xff\xfe\x00bad")))
        self.assertEqual(cm.exception.kind, "decode")


class FetchFixesTest(unittest.TestCase):
    def test_incomplete_read_is_network(self):
        import http.client
        for exc in (http.client.IncompleteRead(b"x"), http.client.BadStatusLine("x")):
            with self.assertRaises(FetchError) as cm:
                fetch_text(URL, opener=Opener(exc))
            self.assertEqual(cm.exception.kind, "network")

    def test_incomplete_read_during_read(self):
        import http.client

        class Bad(Resp):
            def read(self, n=-1):
                raise http.client.IncompleteRead(b"x")
        with self.assertRaises(FetchError) as cm:
            fetch_text(URL, opener=Opener(Bad(b"")))
        self.assertEqual(cm.exception.kind, "network")

    def test_redirect_to_http_rejected(self):
        import urllib.request
        from desktop_calendar.ical.fetch import _HttpsOnlyRedirect
        req = urllib.request.Request(URL)
        with self.assertRaises(urllib.error.URLError):
            _HttpsOnlyRedirect().redirect_request(
                req, None, 302, "Found", {}, "http://example.com/x")

    def test_scheme_case_insensitive(self):
        up = "HTTPS://calendar.google.com/a.ics"
        self.assertEqual(fetch_text(up, opener=Opener(Resp(b"ok"))), "ok")
