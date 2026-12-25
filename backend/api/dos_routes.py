# DoS tespiti API'si: alarm görünümü, port trafik geçmişi ve sorumlu kararı.
from typing import Literal
from fastapi import APIRouter, Depends
from pydantic import Field
from backend.api.routes import authenticated, database, get_record, manager
from backend.db.database import transaction
from backend.schemas import Input
from backend.services import advisor, dos

router = APIRouter(prefix="/api/dos", tags=["DoS"])


class AlertDecision(Input):
    decision: Literal["attack", "expected", "false_alarm"]
    reason: str = Field(min_length=3, max_length=2000)
    version: int = Field(ge=1)


class AdviceRequest(Input):
    language: Literal["tr", "en"] = "tr"


@router.get("")
def overview(user=Depends(authenticated), db=Depends(database)):
    return dos.overview(db)


@router.get("/ports/{port_id}")
def port_traffic(port_id: int, user=Depends(authenticated), db=Depends(database)):
    get_record(db, "switch_ports", port_id)
    return dos.history(db, port_id)


@router.post("/alerts/{alert_id}/decision")
def decide(alert_id: int, data: AlertDecision, user=Depends(manager), db=Depends(database)):
    with transaction(db):
        return dos.decide(db, alert_id, data.decision, data.reason, data.version, user["id"])


# Yorum uzun sürebilir; bu sırada veritabanında yazma kilidi tutulmaz.
@router.post("/alerts/{alert_id}/advice")
def advice(alert_id: int, data: AdviceRequest, user=Depends(authenticated), db=Depends(database)):
    return advisor.explain(db, alert_id, data.language, user["id"])
