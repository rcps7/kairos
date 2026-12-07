"""Google Calendar connector."""

from kairos.connectors import google


class _Resp:
    status_code = 200
    def json(self):
        return {"items": [
            {"summary": "Standup", "start": {"dateTime": "2026-12-07T09:00:00Z"},
             "htmlLink": "https://calendar.example/e1"},
        ]}


def test_calendar_events(monkeypatch):
    monkeypatch.setattr(google, "_conf", lambda: {"enabled": True})
    monkeypatch.setattr(google, "_token", lambda: "token")
    monkeypatch.setattr(google.httpx, "get", lambda *a, **k: _Resp())
    out = google.list_events(5)
    assert "Standup" in out and "calendar.example" in out
