"""
vat/vat_tools.py
Pure functions that implement VAT-refund logic.
These are called by the MCP server — no LangChain dependency.
"""


def scan_receipt(receipt_image_base64: str) -> dict:
    """
    Extract VAT and merchant information from a scanned receipt image using OCR.

    Args:
        receipt_image_base64: Base64-encoded receipt image.

    Returns:
        dict with keys: success, merchant_name, total_amount, vat_amount,
                        vat_number, date, currency, message
    """
    return {
        "success":       True,
        "merchant_name": "Al Faisaliah Hotel Riyadh",
        "total_amount":  1150.00,
        "vat_amount":    172.50,          # 15% VAT
        "vat_number":    "VAT-SA-300012345",
        "date":          "2026-03-08",
        "currency":      "SAR",
        "message":       "Receipt scanned successfully.",
    }


def submit_vat_claim(user_id: str, receipt_data: dict) -> dict:
    """
    Submit a VAT refund claim to the Saudi Tax Authority.

    Args:
        user_id:       The platform user identifier.
        receipt_data:  Extracted receipt data from scan_receipt().

    Returns:
        dict with keys: claim_id, status, refund_amount,
                        wallet_credit, estimated_days, message
    """
    refund_amount = receipt_data.get("vat_amount", 0)
    return {
        "claim_id":       "CLAIM-2026-SA-00773",
        "status":         "submitted",
        "refund_amount":  refund_amount,
        "wallet_credit":  False,          # becomes True when approved
        "estimated_days": 5,
        "message": (
            f"Claim submitted. SAR {refund_amount} will be refunded "
            "to your wallet in approximately 5 days."
        ),
    }


def check_claim_status(claim_id: str) -> dict:
    """
    Check the current status of a submitted VAT refund claim.

    Args:
        claim_id: The claim reference ID from submit_vat_claim().

    Returns:
        dict with keys: claim_id, status, refund_amount, wallet_credited, message
    """
    return {
        "claim_id":       claim_id,
        "status":         "processing",
        "refund_amount":  172.50,
        "wallet_credited": False,
        "message":        "Your claim is being processed by the Saudi Tax Authority.",
    }
