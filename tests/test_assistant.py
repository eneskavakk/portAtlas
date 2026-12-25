"""PortAtlas'a Sor: varlık ve tarih bulma, cevapların kayıtlardan gelmesi, yalnızca okuma ve modelsiz çalışma."""
from datetime import datetime
import json
import re

from fastapi.testclient import TestClient
import pytest

from backend.db.database import closing_connection
from backend.services import advisor, assistant
from tests.test_core import app, change, client, login  # noqa: F401


@pytest.fixture(autouse=True)
def model(monkeypatch):
    """Varsayılan: model kapalı. Test, modelin seçeceği konuyu state['topic'] ile belirler."""
    state = {"topic": None, "sent": []}

    def ask(payload, timeout=None):
        state["sent"].append(payload)
        if state["topic"] is None:
            raise ConnectionRefusedError()
        return json.dumps({"topic": state["topic"]})
    monkeypatch.setattr(advisor, "ask", ask)
    return state


def ask(c, question, context=None, language="tr"):
    response = c.post("/api/assistant", json={"question": question, "language": language, "context": context})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("text,match", [("cnc14 nerede", True), ("CNC 14 nerede", True), ("CNC-014'ün", True), ("cnc-0140", False), ("acnc-14", False)])
def test_asset_codes_are_found_as_people_type_them(text, match):
    assert bool(re.search(assistant.code_pattern("CNC-014"), assistant.fold(text))) is match


@pytest.mark.parametrize("text,start,end", [
    ("bugun", "2026-12-23", "2026-12-24"), ("dun", "2026-12-22", "2026-12-23"), ("bu hafta", "2026-12-21", "2026-12-24"),
    ("gecen hafta", "2026-12-14", "2026-12-21"), ("gecen ay", "2026-11-01", "2026-12-01"), ("son 3 gun", "2026-12-20", "2026-12-24")])
def test_relative_dates(text, start, end):
    found = assistant.period(text, datetime(2026, 12, 23, 15, 0, tzinfo=assistant.ZONE))
    assert [x[:10] for x in found] == [start, end]
    assert assistant.period("degisiklikler") is None


def test_changes_come_from_records_and_follow_up_keeps_topic(client, model):
    assert client.post("/api/connection-changes", json=change()).status_code in (200, 201)
    model["topic"] = "changes"
    first = ask(client, "cnc 14 bugün taşındı mı")
    assert first["ai"] and first["total"] == 1 and "CNC-014" in first["understood"]
    assert "SW-HAT2-01 / Port 5 → SW-HAT2-01 / Port 8" in first["rows"][0]["detail"] and "Eski portta fiziksel hasar" in first["rows"][0]["detail"]
    assert ask(client, "cnc 14 dün taşındı mı")["total"] == 0
    # Model takip sorusunda başka konu söylese de önceki konu sürer.
    model["topic"] = "location"
    after = ask(client, "peki PRS-003", first["context"])
    assert after["context"]["topic"] == "changes" and "PRS-003" in after["understood"]
    # Modele yalnızca soru ve önceki konu gider, kayıt gitmez.
    assert json.loads(model["sent"][-1]["messages"][1]["content"]) == {"onceki_konu": "changes", "soru": "peki PRS-003"}


def test_location_answers(client, model):
    model["topic"] = "location"
    assert "SW-HAT2-01 / Port 5" in ask(client, "cnc-014 nerede")["rows"][0]["title"]
    assert ask(client, "SW-HAT2-01 port 5te kim var")["rows"][0]["title"] == "Port 5: CNC-014"
    assert "kayıtlı bağlantı yok" in ask(client, "SW-HAT2-01 8. portta ne var")["text"]
    assert "99 numaralı port yok" in ask(client, "SW-HAT2-01 port 99")["text"]
    assert ask(client, "XYZ-777 nerede")["rows"] == []


def test_every_topic_runs_in_both_languages_without_writing(client, app, model):
    def dump():
        with closing_connection(app.state.db_path) as db:
            return [line for line in db.iterdump()]
    before = dump()
    for topic in assistant.TOPICS:
        model["topic"] = topic
        for language in ("tr", "en"):
            result = ask(client, "SW-HAT2-01 port 5 CNC-014 bugün", language=language)
            assert result["text"] and result["understood"].startswith(assistant.TOPICS[topic][language == "en"])
            assert ask(client, "genel", language=language)["text"]
            assert len(result["rows"]) <= assistant.LIMIT
    assert dump() == before


def test_commands_are_refused_and_model_is_optional(client, model):
    model["topic"] = "command"
    assert "yalnızca kayıtları okuyabilirim" in ask(client, "port 5'i kapat")["text"]
    model["topic"] = None
    for question, topic in [("son değişiklikler", "changes"), ("açık arızalar", "incidents"), ("CNC-014 nerede", "location"), ("5. portu kapat", None)]:
        result = ask(client, question)
        assert result["ai"] is False and (result["context"] or {}).get("topic") == topic
    # Listede olmayan konu kabul edilmez.
    model["topic"] = "drop_table"
    assert ask(client, "son değişiklikler")["ai"] is False


def test_access_and_input_limits(app, model):
    with TestClient(app) as c:
        assert c.post("/api/assistant", json={"question": "durum"}).status_code == 401
        login(c, "teknisyen")
        assert ask(c, "genel durum")["rows"]
        for bad in ({"question": "x"}, {"question": "a" * 301}, {"question": "peki", "context": {"topic": "sil"}}, {"question": "peki", "context": {"topic": "changes", "period": ["x", "y"]}}):
            assert c.post("/api/assistant", json=bad).status_code == 422
        c.headers.pop("X-CSRF-Token")
        assert c.post("/api/assistant", json={"question": "durum"}).status_code == 403
