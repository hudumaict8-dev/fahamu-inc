import os
from datetime import datetime, timezone
from typing import Optional
from sqlmodel import Field, SQLModel, create_engine, Session


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ResearchTopic(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    tracking_code: str = Field(default="", index=True)
    title: str
    client_name: str
    client_contact: Optional[str] = None
    discipline: str
    citation_style: str = Field(default="APA 7th")
    urgency: str
    deadline: Optional[str] = None
    word_count: int
    instructions: Optional[str] = None
    is_funded: bool = Field(default=False)
    status: str = Field(default="Open")  # Open, In Progress, Under Review, Completed
    assigned_to: Optional[str] = None
    client_quote: float = Field(default=0.0)
    associate_payout: float = Field(default=0.0)
    payment_status: str = Field(default="Unpaid")  # Unpaid, Deposit Paid, Paid
    amount_paid: float = Field(default=0.0)
    mpesa_code: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)


class DraftSubmission(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    topic_id: int = Field(foreign_key="researchtopic.id")
    file_path: str
    version: int = Field(default=1)
    notes: Optional[str] = None
    detected_word_count: Optional[int] = None
    sample_size: Optional[int] = None
    analysis_summary: Optional[str] = None
    uploaded_by: Optional[str] = None
    uploaded_at: datetime = Field(default_factory=utc_now)


class Associate(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    full_name: str = Field(index=True)
    username: str = Field(unique=True, index=True)
    password_hash: str
    role: str = Field(default="Research Associate")  # Research Associate, Statistical Analyst, Research Assistant
    specialty: str = Field(default="Business & Finance")
    contact: Optional[str] = None
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=utc_now)


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///fahamu.db")

# Render/Railway sometimes provide 'postgres://', which SQLAlchemy requires as 'postgresql://'
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)


def create_db_and_tables():
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
        