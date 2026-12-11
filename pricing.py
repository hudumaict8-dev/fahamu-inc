# pricing.py
BASE_RATE_PER_1K_WORDS = 1500.0  # KES 1,500 per 1,000 words

DISCIPLINE_MULTIPLIERS = {
    "Business & Finance": 1.0,
    "Social Sciences": 1.0,
    "Statistical Data Analysis": 1.35,
    "Health & Medicine": 1.25,
    "ICT & Engineering": 1.30,
}

URGENCY_MULTIPLIERS = {
    "Standard": 1.0,
    "Urgent": 1.30,
    "Express": 1.60,
}

ASSOCIATE_SHARE_STANDARD = 0.65  # 65% to associate on regular leads
ASSOCIATE_SHARE_FUNDED = 0.75    # 75% to associate on funded research leads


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
    share = ASSOCIATE_SHARE_FUNDED if is_funded else ASSOCIATE_SHARE_STANDARD
    associate_payout = round(client_quote * share, 2)

    return {
        "client_quote": client_quote,
        "associate_payout": associate_payout,
    }