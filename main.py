import csv
import io
import json
import os
import re
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote_plus
from fastapi import FastAPI, Depends, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlmodel import Session, select
from models import create_db_and_tables, get_session, ResearchTopic, DraftSubmission, Associate
from analyzer import analyze_upload
from pricing import (
    calculate_project_quote,
    BASE_RATE_PER_1K_WORDS,
    DISCIPLINE_MULTIPLIERS,
    URGENCY_MULTIPLIERS,
)

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = os.getenv("FAHAMU_ADMIN_PASSWORD", "fahamu2026")
SECRET_KEY = os.getenv("FAHAMU_SECRET_KEY", "fahamu-inc-super-secret-session-key-2026")


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield


app = FastAPI(title="Fahamu Incorporated Platform", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    same_site="lax",
    https_only=False,
)

os.makedirs("uploads", exist_ok=True)
templates = Jinja2Templates(directory="templates")


def is_admin_authenticated(request: Request) -> bool:
    return request.session.get("is_admin") is True


def format_kenyan_whatsapp_phone(contact: Optional[str]) -> Optional[str]:
    if not contact:
        return None
    if "@" in contact and not any(ch.isdigit() for ch in contact.split("@")[0]):
        return None
    digits = re.sub(r"\D", "", contact)
    if digits.startswith("0") and len(digits) == 10:
        return "254" + digits[1:]
    if digits.startswith("254") and len(digits) == 12:
        return digits
    if digits.startswith("7") and len(digits) == 9:
        return "254" + digits
    if digits.startswith("1") and len(digits) == 9:
        return "254" + digits
    return None


def build_whatsapp_url(topic: ResearchTopic, base_url: str) -> Optional[str]:
    phone = format_kenyan_whatsapp_phone(topic.client_contact)
    if not phone:
        return None

    portal_link = f"{base_url}?track={topic.tracking_code}#tracker"
    paid = round(topic.amount_paid or 0.0, 2)
    balance = max(round(topic.client_quote - paid, 2), 0.0)
    deposit = round(topic.client_quote * 0.50, 2)

    if topic.status == "Completed":
        msg = (
            f"Hello {topic.client_name}, your Fahamu Incorporated project "
            f"*{topic.tracking_code}* ({topic.title}) is now *COMPLETED*.\n"
            f"• Total Quote: KES {topic.client_quote:,.2f}\n"
            f"• Balance Due: KES {balance:,.2f}\n"
            f"Download your final deliverables & receipt here: {portal_link}"
        )
    elif topic.status == "Under Review":
        msg = (
            f"Hello {topic.client_name}, a draft for your Fahamu Incorporated project "
            f"*{topic.tracking_code}* ({topic.title}) is currently *Under Quality Review*.\n"
            f"• Balance Due: KES {balance:,.2f}\n"
            f"Track status & updates here: {portal_link}"
        )
    elif paid <= 0:
        msg = (
            f"Hello {topic.client_name}, thank you for submitting your brief to Fahamu Incorporated.\n"
            f"• Tracking Code: *{topic.tracking_code}*\n"
            f"• Project: {topic.title}\n"
            f"• Total Quote: KES {topic.client_quote:,.2f} (50% Deposit: KES {deposit:,.2f})\n"
            f"View your quote & track progress here: {portal_link}"
        )
    else:
        msg = (
            f"Hello {topic.client_name}, update on your Fahamu Incorporated project "
            f"*{topic.tracking_code}* ({topic.title}):\n"
            f"• Current Stage: *{topic.status}*\n"
            f"• Paid: KES {paid:,.2f} | Balance Due: KES {balance:,.2f}\n"
            f"Track live progress here: {portal_link}"
        )

    return f"https://wa.me/{phone}?text={quote_plus(msg)}"


def build_invoice_context(topic: ResearchTopic, is_admin: bool = False) -> dict:
    billable_words = max(topic.word_count, 1000)
    base_amount = round((billable_words / 1000.0) * BASE_RATE_PER_1K_WORDS, 2)
    disc_mult = DISCIPLINE_MULTIPLIERS.get(topic.discipline, 1.0)
    urg_mult = URGENCY_MULTIPLIERS.get(topic.urgency, 1.0)
    funded_mult = 1.10 if topic.is_funded else 1.0

    deposit_amount = round(topic.client_quote * 0.50, 2)
    amount_paid = round(topic.amount_paid or 0.0, 2)
    balance_due = max(round(topic.client_quote - amount_paid, 2), 0.0)

    return {
        "topic": topic,
        "is_admin": is_admin,
        "billable_words": billable_words,
        "base_rate": BASE_RATE_PER_1K_WORDS,
        "base_amount": base_amount,
        "disc_mult": disc_mult,
        "urg_mult": urg_mult,
        "funded_mult": funded_mult,
        "deposit_amount": deposit_amount,
        "amount_paid": amount_paid,
        "balance_due": balance_due,
    }


# ==========================================
# PUBLIC CLIENT PORTAL & LANDING PAGE
# ==========================================

@app.get("/", response_class=HTMLResponse)
def landing_page(
    request: Request,
    track: Optional[str] = None,
    submitted: Optional[str] = None,
    note_added: Optional[str] = None,
    session: Session = Depends(get_session),
):
    tracked_topic = None
    tracked_drafts = []
    track_error = None

    lookup_code = (track or submitted or "").strip().upper()
    if lookup_code:
        tracked_topic = session.exec(
            select(ResearchTopic).where(ResearchTopic.tracking_code == lookup_code)
        ).first()
        if tracked_topic:
            tracked_drafts = session.exec(
                select(DraftSubmission)
                .where(DraftSubmission.topic_id == tracked_topic.id)
                .order_by(DraftSubmission.uploaded_at.desc())
            ).all()
        else:
            track_error = f"No project found with tracking code '{lookup_code}'."

    return templates.TemplateResponse(
        request=request,
        name="landing.html",
        context={
            "tracked_topic": tracked_topic,
            "tracked_drafts": tracked_drafts,
            "track_error": track_error,
            "newly_submitted_code": submitted,
            "note_added": note_added,
            "is_admin": is_admin_authenticated(request),
        },
    )


@app.post("/client/submit")
def client_submit_topic(
    title: str = Form(...),
    client_name: str = Form(...),
    client_contact: str = Form(...),
    discipline: str = Form(...),
    citation_style: str = Form("APA 7th"),
    urgency: str = Form(...),
    deadline: str = Form(""),
    word_count: int = Form(...),
    instructions: str = Form(""),
    is_funded: bool = Form(False),
    initial_file: Optional[UploadFile] = File(None),
    session: Session = Depends(get_session),
):
    quote = calculate_project_quote(
        word_count=word_count,
        discipline=discipline,
        urgency=urgency,
        is_funded=is_funded,
    )
    new_topic = ResearchTopic(
        title=title.strip(),
        client_name=client_name.strip(),
        client_contact=client_contact.strip(),
        discipline=discipline,
        citation_style=citation_style,
        urgency=urgency,
        deadline=deadline or None,
        word_count=word_count,
        instructions=instructions.strip() or None,
        is_funded=is_funded,
        client_quote=quote["client_quote"],
        associate_payout=quote["associate_payout"],
    )
    session.add(new_topic)
    session.commit()
    session.refresh(new_topic)

    new_topic.tracking_code = f"FHM-{1000 + new_topic.id}"
    session.add(new_topic)
    session.commit()

    if initial_file and initial_file.filename:
        safe_filename = f"topic_{new_topic.id}_v1_CLIENT_{initial_file.filename}"
        file_location = os.path.join("uploads", safe_filename)
        with open(file_location, "wb") as buffer:
            shutil.copyfileobj(initial_file.file, buffer)

        report = analyze_upload(file_location, target_words=word_count)
        draft = DraftSubmission(
            topic_id=new_topic.id,
            file_path=file_location,
            version=1,
            notes="Client Initial Attachment",
            detected_word_count=report.get("total_words"),
            sample_size=report.get("sample_size_rows"),
            analysis_summary=json.dumps(report),
        )
        session.add(draft)
        session.commit()

    return RedirectResponse(url=f"/?submitted={new_topic.tracking_code}#tracker", status_code=303)


@app.post("/track/{tracking_code}/note")
def add_client_note(
    tracking_code: str,
    client_note: str = Form(...),
    session: Session = Depends(get_session),
):
    code = tracking_code.strip().upper()
    topic = session.exec(
        select(ResearchTopic).where(ResearchTopic.tracking_code == code)
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Project not found")

    clean_note = client_note.strip()
    if clean_note:
        prefix = f"[Client Note]: {clean_note}"
        topic.instructions = f"{topic.instructions}\n{prefix}" if topic.instructions else prefix
        session.add(topic)
        session.commit()

    return RedirectResponse(url=f"/?track={code}&note_added=1#tracker", status_code=303)


@app.get("/track/{tracking_code}/invoice", response_class=HTMLResponse)
def client_view_invoice(
    request: Request,
    tracking_code: str,
    session: Session = Depends(get_session),
):
    code = tracking_code.strip().upper()
    topic = session.exec(
        select(ResearchTopic).where(ResearchTopic.tracking_code == code)
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Quote or invoice not found")

    return templates.TemplateResponse(
        request=request,
        name="invoice.html",
        context=build_invoice_context(topic, is_admin=is_admin_authenticated(request)),
    )


# ==========================================
# ADMIN AUTHENTICATION (LOGIN / LOGOUT)
# ==========================================

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if is_admin_authenticated(request):
        return RedirectResponse(url="/admin", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": None},
    )


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    if username.strip().lower() == ADMIN_USERNAME.lower() and password.strip() == ADMIN_PASSWORD:
        request.session["is_admin"] = True
        return RedirectResponse(url="/admin", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": "Invalid admin username or password."},
        status_code=401,
    )


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


# ==========================================
# PROTECTED ADMIN OPERATIONS PORTAL
# ==========================================

@app.get("/admin", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    q: str = "",
    status: str = "All",
    discipline: str = "All",
    funded_only: bool = False,
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    all_topics = session.exec(
        select(ResearchTopic).order_by(ResearchTopic.created_at.desc())
    ).all()
    associates = session.exec(
        select(Associate).order_by(Associate.full_name.asc())
    ).all()

    associate_stats = []
    for assoc in associates:
        assigned = [t for t in all_topics if t.assigned_to == assoc.full_name]
        active_jobs = sum(1 for t in assigned if t.status in ("In Progress", "Under Review"))
        completed_payout = sum(t.associate_payout for t in assigned if t.status == "Completed")
        pending_payout = sum(t.associate_payout for t in assigned if t.status in ("In Progress", "Under Review"))
        associate_stats.append({
            "id": assoc.id,
            "full_name": assoc.full_name,
            "role": assoc.role,
            "specialty": assoc.specialty,
            "contact": assoc.contact,
            "active_jobs": active_jobs,
            "completed_payout": completed_payout,
            "pending_payout": pending_payout,
        })

    total_pipeline = sum(t.client_quote for t in all_topics)
    collected_revenue = sum((t.amount_paid or 0.0) for t in all_topics)
    funded_count = sum(1 for t in all_topics if t.is_funded)
    completed_count = sum(1 for t in all_topics if t.status == "Completed")

    filtered_topics = all_topics
    search_term = q.strip().lower()
    if search_term:
        filtered_topics = [
            t for t in filtered_topics
            if search_term in t.tracking_code.lower()
            or search_term in t.title.lower()
            or search_term in t.client_name.lower()
            or (t.assigned_to and search_term in t.assigned_to.lower())
            or (t.mpesa_code and search_term in t.mpesa_code.lower())
        ]
    if status != "All":
        filtered_topics = [t for t in filtered_topics if t.status == status]
    if discipline != "All":
        filtered_topics = [t for t in filtered_topics if t.discipline == discipline]
    if funded_only:
        filtered_topics = [t for t in filtered_topics if t.is_funded]

    base_url = str(request.base_url)
    whatsapp_links = {
        t.id: build_whatsapp_url(t, base_url)
        for t in filtered_topics
    }

    raw_drafts = session.exec(
        select(DraftSubmission).order_by(DraftSubmission.uploaded_at.desc())
    ).all()

    drafts = []
    for d in raw_drafts:
        parsed_report = {}
        if d.analysis_summary:
            try:
                parsed_report = json.loads(d.analysis_summary)
            except Exception:
                parsed_report = {}
        drafts.append({
            "id": d.id,
            "topic_id": d.topic_id,
            "version": d.version,
            "notes": d.notes,
            "detected_word_count": d.detected_word_count,
            "sample_size": d.sample_size,
            "report": parsed_report,
        })

    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "topics": filtered_topics,
            "whatsapp_links": whatsapp_links,
            "total_leads_count": len(all_topics),
            "associates": associates,
            "associate_stats": associate_stats,
            "drafts": drafts,
            "total_pipeline": total_pipeline,
            "collected_revenue": collected_revenue,
            "funded_count": funded_count,
            "completed_count": completed_count,
            "filters": {
                "q": q,
                "status": status,
                "discipline": discipline,
                "funded_only": funded_only,
            },
        },
    )


@app.get("/admin/export/csv")
def export_financial_ledger_csv(
    request: Request,
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    topics = session.exec(
        select(ResearchTopic).order_by(ResearchTopic.created_at.desc())
    ).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Tracking Code",
        "Created Date",
        "Title",
        "Client Name",
        "Client Contact",
        "Discipline",
        "Style / Tool",
        "Urgency",
        "Target Words",
        "Funded Lead",
        "Workflow Status",
        "Payment Status",
        "M-Pesa Code",
        "Assigned Associate",
        "Client Quote (KES)",
        "Amount Paid (KES)",
        "Balance Due (KES)",
        "Associate Payout (KES)",
        "Platform Margin (KES)",
    ])

    for t in topics:
        paid = round(t.amount_paid or 0.0, 2)
        balance = max(round(t.client_quote - paid, 2), 0.0)
        platform_margin = round(t.client_quote - t.associate_payout, 2)
        writer.writerow([
            t.tracking_code,
            t.created_at.strftime("%Y-%m-%d"),
            t.title,
            t.client_name,
            t.client_contact or "",
            t.discipline,
            t.citation_style,
            t.urgency,
            t.word_count,
            "Yes" if t.is_funded else "No",
            t.status,
            t.payment_status,
            t.mpesa_code or "",
            t.assigned_to or "Unassigned",
            f"{t.client_quote:.2f}",
            f"{paid:.2f}",
            f"{balance:.2f}",
            f"{t.associate_payout:.2f}",
            f"{platform_margin:.2f}",
        ])

    output.seek(0)
    filename = f"fahamu_ledger_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.post("/admin/associates/create")
def create_associate(
    request: Request,
    full_name: str = Form(...),
    role: str = Form("Research Associate"),
    specialty: str = Form("Business & Finance"),
    contact: str = Form(""),
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    clean_name = full_name.strip()
    existing = session.exec(
        select(Associate).where(Associate.full_name == clean_name)
    ).first()
    if clean_name and not existing:
        new_assoc = Associate(
            full_name=clean_name,
            role=role,
            specialty=specialty,
            contact=contact.strip() or None,
        )
        session.add(new_assoc)
        session.commit()
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/associates/{associate_id}/delete")
def delete_associate(
    request: Request,
    associate_id: int,
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    assoc = session.get(Associate, associate_id)
    if assoc:
        session.delete(assoc)
        session.commit()
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/topics/{topic_id}/claim")
def claim_topic(
    request: Request,
    topic_id: int,
    associate_name: str = Form(...),
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    topic = session.get(ResearchTopic, topic_id)
    if topic and topic.status == "Open" and associate_name.strip():
        topic.assigned_to = associate_name.strip()
        topic.status = "In Progress"
        session.add(topic)
        session.commit()
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/topics/{topic_id}/status")
def update_topic_status(
    request: Request,
    topic_id: int,
    new_status: str = Form(...),
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    allowed_statuses = {"Open", "In Progress", "Under Review", "Completed"}
    topic = session.get(ResearchTopic, topic_id)
    if topic and new_status in allowed_statuses:
        topic.status = new_status
        session.add(topic)
        session.commit()
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/topics/{topic_id}/payment")
def update_payment_status(
    request: Request,
    topic_id: int,
    amount_paid: float = Form(...),
    mpesa_code: str = Form(""),
    redirect_to: str = Form("/admin"),
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    topic = session.get(ResearchTopic, topic_id)
    if topic:
        clean_paid = max(round(amount_paid, 2), 0.0)
        topic.amount_paid = clean_paid
        clean_mpesa = mpesa_code.strip().upper()
        if clean_mpesa:
            topic.mpesa_code = clean_mpesa
        elif clean_paid == 0.0:
            topic.mpesa_code = None

        if clean_paid <= 0:
            topic.payment_status = "Unpaid"
        elif clean_paid < topic.client_quote:
            topic.payment_status = "Deposit Paid"
        else:
            topic.payment_status = "Paid"

        session.add(topic)
        session.commit()
    return RedirectResponse(url=redirect_to, status_code=303)


@app.post("/admin/topics/{topic_id}/delete")
def delete_topic(
    request: Request,
    topic_id: int,
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    topic = session.get(ResearchTopic, topic_id)
    if topic:
        linked_drafts = session.exec(
            select(DraftSubmission).where(DraftSubmission.topic_id == topic_id)
        ).all()
        for d in linked_drafts:
            if d.file_path and os.path.exists(d.file_path):
                try:
                    os.remove(d.file_path)
                except OSError:
                    pass
            session.delete(d)
        session.delete(topic)
        session.commit()
    return RedirectResponse(url="/admin", status_code=303)


@app.get("/admin/topics/{topic_id}/invoice", response_class=HTMLResponse)
def view_topic_invoice(
    request: Request,
    topic_id: int,
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    topic = session.get(ResearchTopic, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Project not found")

    return templates.TemplateResponse(
        request=request,
        name="invoice.html",
        context=build_invoice_context(topic, is_admin=True),
    )


@app.post("/admin/topics/{topic_id}/upload")
def upload_draft(
    request: Request,
    topic_id: int,
    notes: str = Form(""),
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    topic = session.get(ResearchTopic, topic_id)
    target_words = topic.word_count if topic else 0

    existing_drafts = session.exec(
        select(DraftSubmission).where(DraftSubmission.topic_id == topic_id)
    ).all()
    next_version = len(existing_drafts) + 1

    safe_filename = f"topic_{topic_id}_v{next_version}_{file.filename}"
    file_location = os.path.join("uploads", safe_filename)
    with open(file_location, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    report = analyze_upload(file_location, target_words=target_words)

    draft = DraftSubmission(
        topic_id=topic_id,
        file_path=file_location,
        version=next_version,
        notes=notes,
        detected_word_count=report.get("total_words"),
        sample_size=report.get("sample_size_rows"),
        analysis_summary=json.dumps(report),
    )
    session.add(draft)
    session.commit()
    return RedirectResponse(url="/admin", status_code=303)


@app.get("/drafts/{draft_id}/download")
def download_draft(draft_id: int, session: Session = Depends(get_session)):
    draft = session.get(DraftSubmission, draft_id)
    if not draft or not os.path.exists(draft.file_path):
        raise HTTPException(status_code=404, detail="Draft file not found")
    return FileResponse(
        path=draft.file_path,
        filename=os.path.basename(draft.file_path),
    )