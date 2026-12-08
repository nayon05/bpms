"""Review rules for anomaly flags (PURE)."""
OPEN = "OPEN"
REVIEW_OUTCOMES = ("DISMISSED", "CONFIRMED")


def can_review(current_status: str) -> bool:
    """Only an OPEN flag can be reviewed. A decision is final: change it by adding a new flag, not by
    rewriting the old one (the evidence and the decision are both part of the record)."""
    return current_status == OPEN
