"""Central business contact, legal identity, and policy version settings for OddVault.

Fill in all [PLACEHOLDER: ...] values before taking live payments or operating publicly.
Never commit secrets, API keys, passwords, or private tax IDs to this file.
"""

from typing import Dict, List

APP_BRAND_NAME = "OddVault"
APP_TAGLINE = "Honest picks. Tested accuracy."
POLICY_VERSION = "2026-12-11-v1"
POLICY_LAST_UPDATED = "December 11, 2026"

# All required operator details stored in one place.
# Replace every [PLACEHOLDER: ...] string with your real legal details before live launch.
BUSINESS_DETAILS: Dict[str, str] = {
    "legal_name": "[PLACEHOLDER: Your Full Legal Name or Registered Company Name]",
    "trading_name": "OddVault",
    "registered_address": "[PLACEHOLDER: Your Physical Business / Registered Street Address, City, State, Nigeria]",
    "contact_email": "[PLACEHOLDER: support@yourdomain.com]",
    "support_phone": "[PLACEHOLDER: Optional Support Phone Number, e.g. +234 ...]",
    "registration_number": "[PLACEHOLDER: Optional CAC Registration / Business Name Number, if registered]",
    "data_protection_contact": "[PLACEHOLDER: Data Protection Contact Name & Email, e.g. privacy@yourdomain.com]",
    "operating_country": "Federal Republic of Nigeria",
    "governing_law": "Federal Republic of Nigeria (subject to mandatory consumer rights where you live)",
    "refund_processing_days": "[PLACEHOLDER: e.g. 5 to 10 business days via Paystack after approval]",
    "support_response_days": "[PLACEHOLDER: e.g. within 2 business days]",
    "ndpc_regulator_url": "https://ndpc.gov.ng/",
    "nlrc_help_url": "https://www.nlrc.gov.ng/",
    "github_issues_url": "https://github.com/m0dulus310-cmd/sports-predictor/issues/new",
}


def get_missing_business_placeholders() -> List[Dict[str, str]]:
    """Return every business field that still contains a [PLACEHOLDER: ...] value."""
    missing = []
    labels = {
        "legal_name": "Legal or trading entity name",
        "registered_address": "Registered or business address",
        "contact_email": "Public support / legal contact email",
        "support_phone": "Support phone number (optional — set to 'Not provided by phone' or real number)",
        "registration_number": "Business / CAC registration number (or 'Sole proprietor — not registered yet')",
        "data_protection_contact": "Data protection contact person & email",
        "refund_processing_days": "Approved refund processing timeframe",
        "support_response_days": "Support reply SLA timeframe",
    }
    for key, val in BUSINESS_DETAILS.items():
        if "[PLACEHOLDER" in str(val):
            missing.append({
                "field": key,
                "label": labels.get(key, key),
                "current_value": val,
            })
    return missing
