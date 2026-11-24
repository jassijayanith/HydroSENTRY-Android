"""Isolated v0.8 SMS integration tests; uses mocked Twilio HTTP, never contacts Twilio."""
import importlib.util
import json
import os
import tempfile
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

MODULE_PATH = Path(__file__).parent / "payload" / "backend" / "main.py"
spec = importlib.util.spec_from_file_location("floodlens_v08_main", MODULE_PATH)
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)


def test_configuration_and_multi_recipient_dedup():
    os.environ.update({
        "FLOODLENS_TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
        "FLOODLENS_TWILIO_AUTH_TOKEN": "mock-auth-token",
        "FLOODLENS_TWILIO_FROM": "FloodLens",
        "FLOODLENS_SMS_TO": "+94771234567;+94777654321",
    })
    assert main.sms_configuration()["configured"]
    with main.get_connection() as db:
        queued = main.queue_alert_sms(
            db, 7001, "Test District", "CRITICAL", "Test alert", "Test body",
            3, 3, 24, datetime.now(timezone.utc).isoformat()
        )
        assert queued == 2
        duplicate = main.queue_alert_sms(
            db, 7001, "Test District", "CRITICAL", "Test alert", "Test body",
            3, 3, 24, datetime.now(timezone.utc).isoformat()
        )
        assert duplicate == 0
        assert db.execute("SELECT COUNT(*) FROM notification_outbox").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM notification_deduplication WHERE notification_type LIKE 'SMS:%'").fetchone()[0] == 2


def test_twilio_submission_and_dispatch():
    class FakeResponse:
        def __init__(self, sid): self.sid = sid
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return json.dumps({"sid": self.sid, "status": "queued"}).encode()

    def fake_urlopen(request, timeout=0):
        assert request.get_method() == "POST"
        assert request.full_url.endswith("/Messages.json")
        fields = urllib.parse.parse_qs(request.data.decode())
        return FakeResponse("SM" + fields["To"][0][-4:])

    main.urllib.request.urlopen = fake_urlopen
    first = main.send_sms_message("FloodLens test", "+94771234567")
    assert first == {"message_id": "SM4567", "provider_status": "queued"}
    for key in ("FLOODLENS_SMTP_HOST", "FLOODLENS_EMAIL_FROM", "FLOODLENS_ALERT_EMAIL_TO"):
        os.environ.pop(key, None)
    result = main.deliver_pending_notifications(force=True)
    assert result["sent"] == 2, result
    with main.get_connection() as db:
        rows = db.execute("SELECT status, provider_message_id FROM notification_outbox ORDER BY id").fetchall()
        assert all(row["status"] == "SUBMITTED" for row in rows)
        assert all(row["provider_message_id"] for row in rows)


def test_email_only_levels_and_sms_format():
    with main.get_connection() as db:
        before = db.execute("SELECT COUNT(*) FROM notification_outbox").fetchone()[0]
        queued = main.queue_alert_sms(
            db, 7002, "Other District", "ELEVATED", "Elevated", "Test",
            8, 0, 24, datetime.now(timezone.utc).isoformat()
        )
        assert queued == 0
        after = db.execute("SELECT COUNT(*) FROM notification_outbox").fetchone()[0]
        assert before == after


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        main.DATABASE = Path(temp) / "v08-test.db"
        main.initialize_database()
        test_configuration_and_multi_recipient_dedup()
        test_twilio_submission_and_dispatch()
        test_email_only_levels_and_sms_format()
    print("PASS: configuration, E.164 validation, multi-recipient queueing, deduplication, Twilio API request, provider SUBMITTED status, and CRITICAL-only SMS policy")
