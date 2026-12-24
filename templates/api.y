import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel
from sqlmodel import Session, select

from models import Associate, DraftSubmission, ResearchTopic, get_session
from pricing import calculate_project_quote

router = APIRouter(prefix="/api/v1", tags=["Mobile API"])

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = os.getenv("FAHAMU_ADMIN_PASSWORD", "fahamu2026")
SECRET_KEY = os.getenv("FAHAMU_SECRET_KEY", "fahamu-inc-super-secret-session-key-2026")
ALGORITHM = "HS256"
TOKEN_EXPIRE_HOURS = 24 * 7  # 7 days for mobile sessions


# ---------- Auth & Password Helpers ----------

def verify_password(plain_password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
        dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), 200_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def create_access_token(data: dict) -> str:
    payload = data.copy()
    payload["exp"] = datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HOURS)
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid authentication token.")


# ---------- Request Schemas ----------

class QuoteRequest(BaseModel):
    discipline: str
    urgency: str = "Standard"
    word_count: int = 3000
    is_funded: bool = False


class ClientSubmitRequest(BaseModel):
    title: str
    client_name: str
    client_contact: str
    discipline: str
    citation_style: str = "APA 7th"
    urgency: str = "Standard"
    word_count: int = 3000
    deadline: Optional[str] = None
    instructions: Optional[str] = None
    is_funded: bool = False


class ClientNoteRequest(BaseModel):
    client_note: str


class LoginRequest(BaseModel):
    username: str
    password: str


# ---------- Public Client Endpoints ----------

@router.post("/quote")
def api_calculate_quote(req: QuoteRequest):
    quote = calculate_project_quote(
        word_count=req.word_count,
        discipline=req.discipline,
        urgency=req.urgency,
        is_funded=req.is_funded,
    )
    return {
        "client_quote": round(quote["client_quote"], 2),
        "deposit_50_percent": round(quote["client_quote"] * 0.5, 2),
        "currency": "KES",
    }


@router.post("/client/submit")
def api_client_submit(req: ClientSubmitRequest, session: Session = Depends(get_session)):
    quote = calculate_project_quote(
        word_count=req.word_count,
        discipline=req.discipline,
        urgency=req.urgency,
        is_funded=req.is_funded,
    )

    new_topic = ResearchTopic(
        title=req.title.strip(),
        client_name=req.client_name.strip(),
        client_contact=req.client_contact.strip(),
        discipline=req.discipline,
        citation_style=req.citation_style,
        urgency=req.urgency,
        word_count=req.word_count,
        deadline=req.deadline or None,
        instructions=req.instructions.strip() if req.instructions else None,
        is_funded=req.is_funded,
        client_quote=quote["client_quote"],
        associate_payout=quote["associate_payout"],
    )
    session.add(new_topic)
    session.commit()
    session.refresh(new_topic)

    new_topic.tracking_code = f"FHM-{1000 + new_topic.id}"
    session.add(new_topic)
    session.commit()

    return {
        "message": "Submission received",
        "tracking_code": new_topic.tracking_code,
        "client_quote": new_topic.client_quote,
        "status": new_topic.status,
    }


@router.get("/track/{tracking_code}")
def api_track_order(tracking_code: str, session: Session = Depends(get_session)):
    code = tracking_code.strip().upper()
    topic = session.exec(
        select(ResearchTopic).where(ResearchTopic.tracking_code == code)
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail=f"No project found for tracking code {code}")

    drafts = session.exec(
        select(DraftSubmission)
        .where(DraftSubmission.topic_id == topic.id)
        .order_by(DraftSubmission.uploaded_at.desc())
    ).all()

    paid = topic.amount_paid or 0.0
    balance = max(topic.client_quote - paid, 0.0)

    return {
        "tracking_code": topic.tracking_code,
        "title": topic.title,
        "client_name": topic.client_name,
        "discipline": topic.discipline,
        "citation_style": topic.citation_style,
        "urgency": topic.urgency,
        "word_count": topic.word_count,
        "deadline": topic.deadline,
        "status": topic.status,
        "payment_status": topic.payment_status,
        "client_quote": topic.client_quote,
        "amount_paid": round(paid, 2),
        "balance_due": round(balance, 2),
        "mpesa_code": topic.mpesa_code,
        "invoice_url": f"/track/{topic.tracking_code}/invoice",
        "deliverables": [
            {
                "id": d.id,
                "version": d.version,
                "notes": d.notes,
                "download_url": f"/drafts/{d.id}/download",
            }
            for d in drafts
        ],
    }


@router.post("/track/{tracking_code}/note")
def api_add_client_note(
    tracking_code: str,
    req: ClientNoteRequest,
    session: Session = Depends(get_session),
):
    code = tracking_code.strip().upper()
    topic = session.exec(
        select(ResearchTopic).where(ResearchTopic.tracking_code == code)
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Tracking code not found")

    clean_note = req.client_note.strip()
    if clean_note:
        prefix = f"[Client Note]: {clean_note}"
        topic.instructions = f"{topic.instructions}\n{prefix}" if topic.instructions else prefix
        session.add(topic)
        session.commit()

    return {"message": "Note added", "tracking_code": code}


# ---------- Staff Auth & Protected Endpoints ----------

@router.post("/auth/login")
def api_login(req: LoginRequest, session: Session = Depends(get_session)):
    clean_user = req.username.strip().lower()
    clean_pass = req.password.strip()

    if clean_user == ADMIN_USERNAME.lower() and clean_pass == ADMIN_PASSWORD:
        token = create_access_token({"sub": ADMIN_USERNAME, "role": "admin"})
        return {"access_token": token, "token_type": "bearer", "role": "admin", "name": "Admin"}

    assoc = session.exec(
        select(Associate).where(Associate.username == clean_user)
    ).first()
    if assoc and assoc.is_active and verify_password(clean_pass, assoc.password_hash):
        token = create_access_token({"sub": assoc.username, "role": "associate", "associate_id": assoc.id})
        return {
            "access_token": token,
            "token_type": "bearer",
            "role": "associate",
            "name": assoc.full_name,
        }

    raise HTTPException(status_code=401, detail="Invalid username or password")


@router.get("/associate/workspace")
def api_associate_workspace(
    user: dict = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if user.get("role") != "associate":
        raise HTTPException(status_code=403, detail="Associate access required")

    assoc = session.get(Associate, user["associate_id"])
    if not assoc or not assoc.is_active:
        raise HTTPException(status_code=404, detail="Associate account not found")

    topics = session.exec(
        select(ResearchTopic)
        .where(ResearchTopic.assigned_to == assoc.full_name)
        .order_by(ResearchTopic.created_at.desc())
    ).all()

    pending = sum(t.associate_payout for t in topics if t.status in ("In Progress", "Under Review"))
    earned = sum(t.associate_payout for t in topics if t.status == "Completed")

    return {
        "associate": {
            "full_name": assoc.full_name,
            "role": assoc.role,
            "specialty": assoc.specialty,
        },
        "metrics": {
            "assigned_count": len(topics),
            "pending_payout": round(pending, 2),
            "earned_payout": round(earned, 2),
        },
        "topics": [
            {
                "id": t.id,
                "tracking_code": t.tracking_code,
                "title": t.title,
                "discipline": t.discipline,
                "status": t.status,
                "deadline": t.deadline,
                "word_count": t.word_count,
                "associate_payout": t.associate_payout,
            }
            for t in topics
        ],
    }


@router.get("/admin/overview")
def api_admin_overview(
    user: dict = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    topics = session.exec(
        select(ResearchTopic).order_by(ResearchTopic.created_at.desc())
    ).all()
    return {
        "metrics": {
            "total_leads": len(topics),
            "completed": sum(1 for t in topics if t.status == "Completed"),
            "pipeline_value": round(sum(t.client_quote for t in topics), 2),
            "collected": round(sum((t.amount_paid or 0.0) for t in topics), 2),
        },
        "topics": [
            {
                "id": t.id,
                "tracking_code": t.tracking_code,
                "title": t.title,
                "client_name": t.client_name,
                "status": t.status,
                "payment_status": t.payment_status,
                "client_quote": t.client_quote,
                "assigned_to": t.assigned_to,
            }
            for t in topics
        ],
    }