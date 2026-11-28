"""Where reviews and problem reports go: a Google Form owned by the CrashLens owner.

These values are not secrets: a Google Form's address is meant to be public (anyone
with it can fill the form in, nothing more). Answers land in the owner's private
Google Sheet; reading them needs the owner's Google login.
"""

from __future__ import annotations

# https://docs.google.com/forms/d/e/<id>/formResponse - empty until the form exists.
FORM_URL = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLSc4knrBOUDuG-BBmd3cy9-FANWj4A4y475GqQqXXBMvUsfGSg/formResponse"
)

# Google Form question ids ("entry.123456") for each field we send.
ENTRIES: dict[str, str] = {
    "kind": "entry.1787237699",  # Type
    "rating": "entry.605714204",  # Rating
    "message": "entry.823431717",  # Message
    "email": "entry.785006375",  # Email
    "version": "entry.1079629700",  # App version
    "details": "entry.361139881",  # Technical details
}

# The owner's answers sheet (opens in the browser, needs the owner's Google login).
SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/1JZCxUjhQGqXt8syNrTooczfiJtwzui49Vu-UmNPrhsA/edit"
)
