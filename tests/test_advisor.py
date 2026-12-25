"""Yerel yapay zekâ yorumu: modele giden veri, uydurma denetimi, hata yolları ve yetki. Gerçek model çağrılmaz."""
import json
import urllib.error

from fastapi.testclient import TestClient
import pytest

from backend.services import advisor
from tests.test_core import app, client, login  # noqa: F401
from tests.test_dos import Feed

GOOD = {"causes": ["Yazılım hatası"], "checks": ["Cihazı kontrol edin."]}


@pytest.fixture
def alert(client):
    feed = Feed(client)
    feed.calm()
    return feed.send(30_000, 64)["alerts"][0]


def reply(monkeypatch, *answers):
    calls, queue = [], list(answers)

    def ask(payload):
        calls.append(payload)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)
    monkeypatch.setattr(advisor, "ask", ask)
    return calls


def explain(c, alert, language="tr"):
    return c.post(f"/api/dos/alerts/{alert['id']}/advice", json={"language": language})


def test_advice_is_stored_and_changes_nothing_else(client, alert, monkeypatch):
    calls = reply(monkeypatch, GOOD)
    response = explain(client, alert)
    assert response.status_code == 200, response.text
    after = client.get("/api/dos").json()["alerts"][0]
    assert after["advice"]["tr"]["causes"] == GOOD["causes"] and after["advice"]["tr"]["model"] == advisor.model_name()
    assert {k: v for k, v in after.items() if k != "advice"} == {k: v for k, v in alert.items() if k != "advice"}
    assert after["advice"]["tr"]["measured"] == "Port 5 (CNC-014) 30.000 paket/sn hızla trafik gönderiyor; bu, portun normalinin yaklaşık 600 katı."
    sent = calls[0]["messages"][1]["content"]
    facts = json.loads(sent)
    assert facts["alarm"]["cihaz"] == "CNC-014" and facts["alarm"]["olculen"] == "30.000 paket/sn" and facts["alarm"]["normalin_kac_kati"] == "600"
    # Yönetim adresi, uç IP/MAC, kullanıcı ve model yetkisi gönderilmez.
    assert "tools" not in calls[0]
    for private in ("192.168.", "00:1B:44", "admin", "host", "auth_key"):
        assert private not in sent


def test_invented_or_broken_answers_are_rejected(client, alert, monkeypatch):
    reply(monkeypatch, {**GOOD, "checks": ["portun_normali: 50"]}, GOOD)
    assert explain(client, alert).json()["checks"] == GOOD["checks"]
    fake = {**GOOD, "causes": ["PLC-999 cihazı 45.678 paket gönderiyor"]}
    calls = reply(monkeypatch, fake, GOOD)
    assert explain(client, alert).status_code == 200 and len(calls) == 2
    reply(monkeypatch, "bozuk", fake)
    response = explain(client, alert)
    assert response.status_code == 502 and response.json()["code"] == "llm_unreliable"
    # Başarısız deneme önceki yorumu silmez.
    assert client.get("/api/dos").json()["alerts"][0]["advice"]["tr"]["causes"] == GOOD["causes"]


def test_relation_between_ports_is_written_by_code():
    source = {"role": "source", "port_number": 2, "device_code": "CNC-015"}
    target = {"role": "target", "port_number": 3, "device_code": None}
    text = advisor.relation(source, target, "tr")
    assert text == advisor.relation(target, source, "tr")
    assert "Port 2 (CNC-015) olağandışı trafik gönderiyor, Port 3 (kayıtlı cihaz yok) ise alıyor" in text


@pytest.mark.parametrize("error,status,code", [
    (urllib.error.URLError(ConnectionRefusedError()), 503, "llm_unavailable"),
    (urllib.error.HTTPError("u", 404, "x", None, None), 503, "llm_model_missing"),
    (urllib.error.HTTPError("u", 500, "x", None, None), 502, "llm_error"),
    (TimeoutError(), 504, "llm_timeout"),
])
def test_service_errors_are_explained(client, alert, monkeypatch, error, status, code):
    reply(monkeypatch, error, {**GOOD})
    response = explain(client, alert)
    assert (response.status_code, response.json()["code"]) == (status, code)
    # Hata kilidi açık bırakmaz.
    assert explain(client, alert).status_code == 200


def test_one_request_at_a_time_and_access(app, monkeypatch):
    with TestClient(app) as c:
        assert explain(c, {"id": 1}).status_code == 401
        login(c)
        feed = Feed(c)
        feed.calm(2)
        alert = feed.send(30_000, 64)["alerts"][0]
        assert explain(c, {"id": 999}).status_code == 404
        assert explain(c, alert, "de").status_code == 422
        login(c, "teknisyen")
        reply(monkeypatch, GOOD)
        advisor._busy.acquire()
        try:
            assert explain(c, alert).status_code == 409
        finally:
            advisor._busy.release()
        assert explain(c, alert, "en").status_code == 200
        c.headers.pop("X-CSRF-Token")
        assert explain(c, alert).status_code == 403
