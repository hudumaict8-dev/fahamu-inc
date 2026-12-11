import os

os.makedirs("uploads", exist_ok=True)
os.makedirs("templates", exist_ok=True)

models_code = """from datetime import datetime
from typing import Optional
from sqlmodel import Field, SQLModel, create_engine, Session

DATABASE_URL = "sqlite:///./fahamu.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


class ResearchTopic(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    discipline: str
    urgency: str = Field(default="Standard")
    word_count: int
    is_funded: bool = Field(default=False)
    status: str = Field(default="Open")
    client_quote: float = Field(default=0.0)
    associate_payout: float = Field(default=0.0)
    assigned_to: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class DraftSubmission(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    topic_id: int = Field(foreign_key="researchtopic.id")
    file_path: str
    version: int = Field(default=1)
    notes: Optional[str] = None
    detected_word_count: Optional[int] = None
    sample_size: Optional[int] = None
    analysis_summary: Optional[str] = None
    uploaded_at: datetime = Field(default_factory=datetime.utcnow)


def create_db_and_tables():
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
"""

pricing_code = """BASE_RATE_PER_1K_WORDS = 1500.0

DISCIPLINE_MULTIPLIERS = {
    "Business & Finance": 1.0,
    "Social Sciences": 1.0,
    "Statistical Data Analysis": 1.35,
    "Health & Medicine": 1.25,
    "ICT & Engineering": 1.30,
}

URGENCY_MULTIPLIERS = {
    "Standard": 1.0,
    "Urgent": 1.3,
    "Express": 1.6,
}

ASSOCIATE_SHARE_RATIO = 0.70


def calculate_project_quote(
    word_count: int,
    discipline: str,
    urgency: str,
    is_funded: bool = False,
) -> dict:
    billable_words = max(word_count, 1000)
    base_amount = (billable_words / 1000.0) * BASE_RATE_PER_1K_WORDS
    disc_mult = DISCIPLINE_MULTIPLIERS.get(discipline, 1.0)
    urg_mult = URGENCY_MULTIPLIERS.get(urgency, 1.0)
    funded_mult = 1.10 if is_funded else 1.0

    client_quote = round(base_amount * disc_mult * urg_mult * funded_mult, 2)
    associate_payout = round(client_quote * ASSOCIATE_SHARE_RATIO, 2)
    platform_margin = round(client_quote - associate_payout, 2)

    return {
        "currency": "KES",
        "client_quote": client_quote,
        "associate_payout": associate_payout,
        "platform_margin": platform_margin,
    }
"""

analyzer_code = """import os
import pandas as pd
from docx import Document


def inspect_docx(file_path: str, target_words: int = 0) -> dict:
    doc = Document(file_path)
    para_words = sum(len(p.text.split()) for p in doc.paragraphs)
    table_words = sum(
        len(cell.text.split())
        for table in doc.tables
        for row in table.rows
        for cell in row.cells
    )
    total_words = para_words + table_words
    completion_pct = round((total_words / target_words) * 100, 1) if target_words > 0 else 0.0

    return {
        "file_type": "DOCX Manuscript",
        "total_words": total_words,
        "paragraph_count": len([p for p in doc.paragraphs if p.text.strip()]),
        "table_count": len(doc.tables),
        "target_words": target_words,
        "completion_percentage": completion_pct,
    }


def inspect_dataset(file_path: str) -> dict:
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        df = pd.read_csv(file_path)
    elif ext in [".xlsx", ".xls"]:
        df = pd.read_excel(file_path)
    else:
        raise ValueError(f"Unsupported format: {ext}")

    return {
        "file_type": f"Dataset ({ext.upper()})",
        "sample_size_rows": int(df.shape[0]),
        "variables_columns": int(df.shape[1]),
        "missing_values_count": int(df.isna().sum().sum()),
    }


def analyze_upload(file_path: str, target_words: int = 0) -> dict:
    if not os.path.exists(file_path):
        return {"error": "File not found"}
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext == ".docx":
            return inspect_docx(file_path, target_words)
        elif ext in [".csv", ".xlsx", ".xls"]:
            return inspect_dataset(file_path)
    except Exception as e:
        return {"error": str(e)}
    return {"file_type": ext.upper(), "status": "Stored"}
"""

main_code = """import json
import os
import shutil
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select
from models import create_db_and_tables, get_session, ResearchTopic, DraftSubmission
from analyzer import analyze_upload
from pricing import calculate_project_quote


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield


app = FastAPI(title="Fahamu Incorporated Platform", lifespan=lifespan)

os.makedirs("uploads", exist_ok=True)
templates = Jinja2Templates(directory="templates")


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, session: Session = Depends(get_session)):
    topics = session.exec(
        select(ResearchTopic).order_by(ResearchTopic.created_at.desc())
    ).all()
    drafts = session.exec(
        select(DraftSubmission).order_by(DraftSubmission.uploaded_at.desc())
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"topics": topics, "drafts": drafts},
    )


@app.post("/topics/create")
def create_topic(
    title: str = Form(...),
    discipline: str = Form(...),
    urgency: str = Form(...),
    word_count: int = Form(...),
    is_funded: bool = Form(False),
    session: Session = Depends(get_session),
):
    quote = calculate_project_quote(
        word_count=word_count,
        discipline=discipline,
        urgency=urgency,
        is_funded=is_funded,
    )
    new_topic = ResearchTopic(
        title=title,
        discipline=discipline,
        urgency=urgency,
        word_count=word_count,
        is_funded=is_funded,
        client_quote=quote["client_quote"],
        associate_payout=quote["associate_payout"],
    )
    session.add(new_topic)
    session.commit()
    return RedirectResponse(url="/", status_code=303)


@app.post("/topics/{topic_id}/claim")
def claim_topic(
    topic_id: int,
    associate_name: str = Form(...),
    session: Session = Depends(get_session),
):
    topic = session.get(ResearchTopic, topic_id)
    if topic and topic.status == "Open":
        topic.assigned_to = associate_name.strip()
        topic.status = "In Progress"
        session.add(topic)
        session.commit()
    return RedirectResponse(url="/", status_code=303)


@app.post("/topics/{topic_id}/upload")
def upload_draft(
    topic_id: int,
    notes: str = Form(""),
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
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
    return RedirectResponse(url="/", status_code=303)
"""

html_code = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Fahamu Incorporated - Research & Analytics Hub</title>
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-slate-50 text-slate-800 font-sans">
    <nav class="bg-slate-900 text-white px-6 py-4 shadow">
        <div class="max-w-6xl mx-auto flex justify-between items-center">
            <h1 class="text-xl font-bold tracking-wide">Fahamu Incorporated</h1>
            <span class="text-xs bg-emerald-600 px-3 py-1 rounded-full">Active Build</span>
        </div>
    </nav>

    <main class="max-w-6xl mx-auto p-6 grid grid-cols-1 md:grid-cols-3 gap-8">
        <section class="bg-white p-6 rounded-lg shadow-sm border border-slate-200 h-fit">
            <h2 class="text-lg font-semibold mb-4">Submit Research Topic</h2>
            <form action="/topics/create" method="post" class="space-y-4">
                <div>
                    <label class="block text-sm font-medium mb-1">Topic Title</label>
                    <input type="text" name="title" required placeholder="e.g., SME Credit Access in Kisii County"
                           class="w-full border rounded px-3 py-2 text-sm">
                </div>
                <div>
                    <label class="block text-sm font-medium mb-1">Discipline</label>
                    <select name="discipline" class="w-full border rounded px-3 py-2 text-sm">
                        <option>Business & Finance</option>
                        <option>Statistical Data Analysis</option>
                        <option>Health & Medicine</option>
                        <option>Social Sciences</option>
                        <option>ICT & Engineering</option>
                    </select>
                </div>
                <div class="grid grid-cols-2 gap-3">
                    <div>
                        <label class="block text-sm font-medium mb-1">Urgency</label>
                        <select name="urgency" class="w-full border rounded px-3 py-2 text-sm">
                            <option>Standard</option>
                            <option>Urgent</option>
                            <option>Express</option>
                        </select>
                    </div>
                    <div>
                        <label class="block text-sm font-medium mb-1">Word Count</label>
                        <input type="number" name="word_count" value="3000" required
                               class="w-full border rounded px-3 py-2 text-sm">
                    </div>
                </div>
                <div class="flex items-center gap-2">
                    <input type="checkbox" name="is_funded" value="true" id="funded">
                    <label for="funded" class="text-sm">Funded Research Lead</label>
                </div>
                <button type="submit" class="w-full bg-slate-900 hover:bg-slate-800 text-white py-2 rounded text-sm font-medium">
                    Post Topic Lead
                </button>
            </form>
        </section>

        <section class="md:col-span-2 space-y-4">
            <h2 class="text-lg font-semibold">Active Research Leads ({{ topics|length }})</h2>
            {% if topics %}
                {% for topic in topics %}
                <div class="bg-white p-5 rounded-lg shadow-sm border border-slate-200">
                    <div class="flex flex-wrap justify-between items-start gap-2">
                        <div>
                            <span class="text-xs font-semibold uppercase tracking-wider text-blue-700 bg-blue-50 px-2 py-0.5 rounded">
                                {{ topic.discipline }}
                            </span>
                            {% if topic.is_funded %}
                            <span class="text-xs font-semibold uppercase tracking-wider text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded ml-1">
                                Funded Lead
                            </span>
                            {% endif %}
                            <h3 class="text-base font-bold mt-2">{{ topic.title }}</h3>
                            <p class="text-xs text-slate-500 mt-1">
                                Urgency: <strong>{{ topic.urgency }}</strong> | Target: <strong>{{ topic.word_count }} words</strong> | Status: <strong>{{ topic.status }}</strong>
                                {% if topic.assigned_to %} (Assigned to: <strong>{{ topic.assigned_to }}</strong>){% endif %}
                            </p>
                        </div>

                        <div class="text-right bg-slate-50 border border-slate-200 rounded px-3 py-2">
                            <div class="text-xs text-slate-500">Client Quote: <span class="font-semibold text-slate-800">KES {{ "{:,.2f}".format(topic.client_quote) }}</span></div>
                            <div class="text-xs text-emerald-700 font-bold mt-0.5">Associate Payout: KES {{ "{:,.2f}".format(topic.associate_payout) }}</div>
                        </div>
                    </div>

                    {% if topic.status == "Open" %}
                    <form action="/topics/{{ topic.id }}/claim" method="post" class="mt-3 pt-3 border-t border-slate-100 flex items-center gap-2">
                        <input type="text" name="associate_name" required placeholder="Enter Associate / Researcher Name"
                               class="border rounded px-2.5 py-1 text-xs flex-1">
                        <button type="submit" class="bg-blue-600 hover:bg-blue-700 text-white px-3 py-1 rounded text-xs font-medium">
                            Claim Lead
                        </button>
                    </form>
                    {% endif %}

                    <div class="mt-3 space-y-1.5">
                        {% for draft in drafts if draft.topic_id == topic.id %}
                        <div class="bg-slate-50 border border-slate-200 rounded px-3 py-2 text-xs flex flex-wrap justify-between items-center gap-2">
                            <div>
                                <span class="font-semibold text-slate-700">v{{ draft.version }}</span>:
                                <span class="text-slate-600">{{ draft.file_path }}</span>
                                {% if draft.notes %}<span class="text-slate-400">({{ draft.notes }})</span>{% endif %}
                            </div>
                            <div class="flex gap-2">
                                {% if draft.detected_word_count is not none %}
                                <span class="bg-indigo-50 text-indigo-700 font-medium px-2 py-0.5 rounded">
                                    {{ draft.detected_word_count }} / {{ topic.word_count }} words
                                </span>
                                {% endif %}
                                {% if draft.sample_size is not none %}
                                <span class="bg-amber-50 text-amber-700 font-medium px-2 py-0.5 rounded">
                                    Sample: n = {{ draft.sample_size }} rows
                                </span>
                                {% endif %}
                            </div>
                        </div>
                        {% endfor %}
                    </div>

                    <form action="/topics/{{ topic.id }}/upload" method="post" enctype="multipart/form-data"
                          class="mt-3 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-2">
                        <input type="file" name="file" required class="text-xs text-slate-600">
                        <input type="text" name="notes" placeholder="Draft note (e.g., Ch. 1-3 or Raw Dataset)" class="border rounded px-2 py-1 text-xs flex-1">
                        <button type="submit" class="bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1 rounded text-xs font-medium">
                            Upload & Analyze
                        </button>
                    </form>
                </div>
                {% endfor %}
            {% else %}
                <div class="bg-white p-8 rounded-lg border border-dashed border-slate-300 text-center text-slate-500 text-sm">
                    No research topics posted yet. Use the form on the left to create your first lead.
                </div>
            {% endif %}
        </section>
    </main>
</body>
</html>
"""

if os.path.exists("fahamu.db"):
    os.remove("fahamu.db")

files = {
    "models.py": models_code,
    "pricing.py": pricing_code,
    "analyzer.py": analyzer_code,
    "main.py": main_code,
    "templates/index.html": html_code,
}

for path, content in files.items():
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

print("SYNC COMPLETE: All files updated and old database cleared!")