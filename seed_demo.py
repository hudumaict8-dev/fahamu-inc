import json
from sqlmodel import select
from models import create_db_and_tables, get_session, ResearchTopic, Associate, DraftSubmission
from pricing import calculate_project_quote
from main import hash_password

create_db_and_tables()

for session in get_session():
    if not session.exec(select(Associate).where(Associate.username == "demo")).first():
        session.add(Associate(
            full_name="Dr. Faith Wanjiku",
            username="demo",
            password_hash=hash_password("fahamu123"),
            role="Statistical Analyst",
            specialty="Statistical Data Analysis",
            contact="0712345678",
        ))
        session.commit()

    if not session.exec(select(ResearchTopic)).first():
        samples = [
            dict(
                title="Impact of Digital Credit on SME Liquidity in Nairobi County",
                client_name="Amina Ochieng",
                client_contact="0722112233",
                discipline="Business & Finance",
                citation_style="APA 7th",
                urgency="Standard (7+ Days)",
                deadline="2026-12-30",
                word_count=12000,
                instructions="Include panel regression tables and SPSS output summary.",
                is_funded=True,
                status="Completed",
                assigned_to="Dr. Faith Wanjiku",
                paid_ratio=1.0,
                mpesa_code="SLK89H2M4P",
                payment_status="Paid",
            ),
            dict(
                title="Maternal Healthcare Access & Clinic Utilization Survey Analysis",
                client_name="Kenya Health Policy Initiative",
                client_contact="0733445566",
                discipline="Health & Medicine",
                citation_style="Harvard",
                urgency="Express (3-5 Days)",
                deadline="2026-12-26",
                word_count=8000,
                instructions="Chi-square and logistic regression across 420 respondents.",
                is_funded=True,
                status="Under Review",
                assigned_to="Dr. Faith Wanjiku",
                paid_ratio=0.5,
                mpesa_code="SLJ42K9T1Q",
                payment_status="Deposit Paid",
            ),
            dict(
                title="Supply Chain Resilience in East African Agribusiness Exports",
                client_name="David Kamau",
                client_contact="0701998877",
                discipline="Business & Finance",
                citation_style="APA 7th",
                urgency="Standard (7+ Days)",
                deadline="2027-01-10",
                word_count=6000,
                instructions="Focus on cold-chain logistics and export compliance.",
                is_funded=False,
                status="Open",
                assigned_to=None,
                paid_ratio=0.0,
                mpesa_code=None,
                payment_status="Unpaid",
            ),
        ]

        for item in samples:
            q = calculate_project_quote(
                word_count=item["word_count"],
                discipline=item["discipline"],
                urgency=item["urgency"],
                is_funded=item["is_funded"],
            )
            topic = ResearchTopic(
                title=item["title"],
                client_name=item["client_name"],
                client_contact=item["client_contact"],
                discipline=item["discipline"],
                citation_style=item["citation_style"],
                urgency=item["urgency"],
                deadline=item["deadline"],
                word_count=item["word_count"],
                instructions=item["instructions"],
                is_funded=item["is_funded"],
                client_quote=q["client_quote"],
                associate_payout=q["associate_payout"],
                status=item["status"],
                assigned_to=item["assigned_to"],
                amount_paid=round(q["client_quote"] * item["paid_ratio"], 2),
                mpesa_code=item["mpesa_code"],
                payment_status=item["payment_status"],
            )
            session.add(topic)
            session.commit()
            session.refresh(topic)
            topic.tracking_code = f"FHM-{1000 + topic.id}"
            session.add(topic)
            session.commit()

            if item["status"] in ("Completed", "Under Review"):
                session.add(DraftSubmission(
                    topic_id=topic.id,
                    file_path="uploads/.gitkeep",
                    version=1,
                    notes="Statistical analysis & formatted chapters",
                    detected_word_count=int(item["word_count"] * 0.98),
                    sample_size=420,
                    analysis_summary=json.dumps({
                        "file_type": "DOCX Manuscript",
                        "word_count_status": "On Target (98%)",
                        "readability": "Executive / Academic",
                        "sample_size_rows": 420,
                    }),
                    uploaded_by="Dr. Faith Wanjiku",
                ))
                session.commit()

print("Demo data ready.")
