"""Rice pest/disease identification via the PDSA API (Wadhwani AI).

For a rice-leaf photo this is the right engine, not CLIP: a trained model with
an explicit abstain/rejection vocabulary and age-gated OUAT advisory text.
The caller sends bytes, we send a multipart POST, and this module returns an
already-rendered English block the pipeline can pass through its normal Odia
chain — so the answer is in spoken Odia with ...ନ୍ତୁ imperatives like every
other answer, not the formal written register PDSA returns.

Everything here is pure functions and plain dicts. No Django import, no
mutation of PDSA's response — the adapter builds a new structure.
"""
from __future__ import annotations

import logging
from typing import Optional

import requests
from django.conf import settings

log = logging.getLogger("irri")

VENDOR = "irri"
CROP = "rice_pest_disease"

# Our farmer language names -> PDSA's language codes. English is always present
# in a response, so anything we cannot map falls back to it below.
LANGUAGE_CODES = {
    "English": "en", "Odia": "or", "Hindi": "hi", "Bengali": "en",
    "Gujarati": "gu", "Marathi": "mr", "Punjabi": "pa",
    "Tamil": "ta", "Telugu": "te",
}


class PDSAError(RuntimeError):
    """Raised when PDSA itself refused, not when it returned a non-answer."""


# ── The call ──────────────────────────────────────────────────────────────

def identify(image_bytes: bytes, suffix: str, crop_age: int) -> dict:
    """Send one photo to PDSA, return its parsed `data` block.

    Never raises on PDSA returning abstain/rejection — those are legitimate
    non-answers and the caller has to know the difference. Only transport and
    HTTP errors raise.
    """
    if not settings.PDSA_API_KEY:
        raise PDSAError("PDSA_API_KEY is not set")

    # PDSA takes multipart; the filename extension matters because the server
    # looks at it before it sniffs the bytes.
    filename = f"query{suffix or '.jpg'}"
    mime = {".png": "image/png", ".jpeg": "image/jpeg", ".jpg": "image/jpeg"}.get(
        (suffix or "").lower(), "image/jpeg"
    )
    form = {"vendor": VENDOR, "crop": CROP, "crop_age": str(int(crop_age))}
    if getattr(settings, "PDSA_TEST_MODE", False):
        form["test"] = "True"
    if getattr(settings, "PDSA_META", False):
        form["meta"] = "True"
    response = requests.post(
        settings.PDSA_API_URL,
        headers={"x-api-key": settings.PDSA_API_KEY},
        data=form,
        files={"model_input": (filename, image_bytes, mime)},
        timeout=settings.PDSA_TIMEOUT_SECONDS,
    )
    # PDSA returns HTTP 200 for all three non-answer shapes (reject, abstain,
    # empty), so a non-200 is an actual API failure and the caller has nothing
    # to show. 400 responses carry the reason in `message`.
    if response.status_code != 200:
        body = (response.text or "")[:300]
        raise PDSAError(f"PDSA returned HTTP {response.status_code}: {body}")

    payload = response.json()
    data = payload.get("data") or {}
    if payload.get("status") != 200:
        raise PDSAError(payload.get("message") or "PDSA returned a non-200 status")
    return data


# ── Reading a response the document's way ─────────────────────────────────

def render_answer(data: dict, farmer_language: str) -> tuple[str, str]:
    """(english_answer, label) for an inbound farmer response.

    The label is "identified", "rejected", "abstained" or "empty" — the caller
    uses it for the pipeline trace. The English answer is what feeds the Odia
    chain; farmer_language is accepted for future use but the pipeline's own
    translate() does the rendering.
    """
    status = data.get("prediction_status") or {}
    validation = status.get("input_validation") or {}
    model = status.get("model") or {}

    # Step 2 of the document's flow: rejection ends the flow.
    if validation.get("is_rejected"):
        reason = validation.get("rejection_reason") or "image not usable"
        return (
            f"The photo could not be used for pest/disease identification "
            f"({reason}). Please send a clear, close-up photo of a single "
            "affected leaf or plant part, in daylight.",
            "rejected",
        )

    # Step 3: abstention ends it too, but we ask for a better photo rather than
    # say "the model was unsure", which is jargon.
    if model.get("is_abstained"):
        return (
            "The photo was not clear enough to identify a pest or disease "
            "confidently. Please send a clearer close-up of a single affected "
            "leaf in good light.",
            "abstained",
        )

    guidelines = data.get("crop_management_guidelines")
    prediction = data.get("prediction_data") or {}

    # Step 4+: a prediction may still have no advisory ({} or null).
    if not guidelines:
        top = prediction.get("top_prediction") or ""
        if top:
            return (
                f"A possible issue was detected ({top.replace('_', ' ')}) but no "
                "age-specific advisory is available. Please confirm the crop age "
                "or consult your local KVK.",
                "empty",
            )
        return (
            "No pest or disease was detected in the photo. If you are still "
            "seeing damage, send a closer photo of the affected part.",
            "empty",
        )

    # Step 5 & 6: build the English block the Odia chain will translate.
    # English is always present (the document says so), so no fallback is
    # needed here — the pipeline's own translate() does language rendering.
    pest_name = _best(guidelines.get("pest_disease"), "en") or (
        prediction.get("top_prediction", "").replace("_", " ").title()
    )
    is_pest = bool(prediction.get("pests"))
    category = "pest" if is_pest else "disease" if prediction.get("diseases") else "issue"

    lines = [f"The photo shows **{pest_name}** ({category})."]

    for entry in guidelines.get("age_specific_advisories") or []:
        advisory = _best(entry.get("advisory"), "en")
        biological = _best(entry.get("biological"), "en")
        mechanical = _best(entry.get("mechanical"), "en")
        chemical = _best(entry.get("chemical"), "en")
        band = entry.get("crop_age_range") or ""

        if band:
            lines.append(f"\nFor crop age {band} days:")
        if advisory:
            lines.append(advisory)
        if biological:
            lines.append(f"Biological: {biological}")
        if mechanical:
            lines.append(f"Mechanical: {mechanical}")
        if chemical:
            # Keep the exact chemical dose. _force_glossary_terms and the units
            # cleanup in to_spoken handle "150 ml/ha" correctly already.
            lines.append(f"Chemical: {chemical}")

        sources = entry.get("sources") or []
        if sources:
            lines.append(f"Source: {', '.join(sources)}")

    return "\n".join(lines), "identified"


def _best(localised: Optional[dict], prefer: str = "en") -> str:
    """Pick the best string from a PDSA localised-text object.

    Fall back to English when the preferred code is missing or empty; never
    return the key itself (`en`/`or`/…) as text.
    """
    if not isinstance(localised, dict):
        return ""
    val = (localised.get(prefer) or "").strip()
    if val:
        return val
    return (localised.get("en") or "").strip()
