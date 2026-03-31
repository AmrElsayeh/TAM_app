"""
visa/visa_tools.py
Pure functions that implement visa & permit logic.
These are called by the MCP server — no LangChain dependency.
"""
import re


def check_visa_status(user_id: str, passport_number: str) -> dict:
    """
    Check the current e-Visa application status for a tourist.

    Args:
        user_id:          The platform user identifier.
        passport_number:  Tourist passport number.

    Returns:
        dict with keys: status, visa_type, reference, expiry_date, message
    """
    mock_responses = {
        "approved": {
            "status":      "approved",
            "visa_type":   "tourist",
            "reference":   "SA-VISA-2026-0042",
            "expiry_date": "2026-09-10",
            "message":     "Your visa is approved. Valid for 90 days.",
        },
        "rejected": {
            "status":      "rejected",
            "visa_type":   "tourist",
            "reference":   "SA-VISA-2026-0912",
            "expiry_date": None,
            "message":     "Your visa was rejected. Please contact the embassy for more information.",
        },
        "pending": {
            "status":      "pending",
            "visa_type":   "tourist",
            "reference":   "SA-VISA-2026-0877",
            "expiry_date": None,
            "message":     "Your visa application is under review. Processing usually takes 2–3 days.",
        },
    }

    numeric_id = int("".join(re.findall(r"\d+", str(user_id))) or "0")
    if numeric_id % 2 == 0:
        status = "approved"
    elif numeric_id % 3 == 0:
        status = "rejected"
    else:
        status = "pending"

    return mock_responses[status]


def apply_heritage_permit(user_id: str, site_name: str, visit_date: str) -> dict:
    """
    Submit an access permit application for a Saudi heritage site.

    Args:
        user_id:     The platform user identifier.
        site_name:   Name of the heritage site (e.g. AlUla, Hegra, Diriyah).
        visit_date:  Requested visit date in YYYY-MM-DD format.

    Returns:
        dict with keys: permit_id, status, site_name, visit_date, message
    """
    return {
        "permit_id":  f"PERMIT-{site_name[:3].upper()}-2026-0034",
        "status":     "pending",
        "site_name":  site_name,
        "visit_date": visit_date,
        "message": (
            f"Permit application submitted for {site_name} on {visit_date}. "
            "You will be notified within 24 hours."
        ),
    }
