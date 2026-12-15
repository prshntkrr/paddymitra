"""pdsa.py: what matters is which of the three non-answer shapes we got back.

A rejection and an abstention end the flow with different farmer-facing text;
a prediction with no advisory is a THIRD non-answer that the document calls
out separately. Getting any of these wrong tells a farmer to apply a chemical
for a disease the model didn't identify.
"""
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from queries.services import pdsa


def fake_response(status=200, payload=None):
    class R:
        status_code = status
        text = ""
        def json(self):
            return payload or {}
    return R()


@override_settings(PDSA_API_KEY="k", PDSA_API_URL="https://pdsa/predict",
                   PDSA_TIMEOUT_SECONDS=5)
class IdentifyTests(SimpleTestCase):
    def test_a_missing_key_fails_before_any_request(self):
        with override_settings(PDSA_API_KEY=""):
            with patch("queries.services.pdsa.requests.post") as post:
                with self.assertRaisesRegex(pdsa.PDSAError, "API_KEY"):
                    pdsa.identify(b"jpeg", ".jpg", 45)
            post.assert_not_called()

    def test_a_200_envelope_with_non_200_status_is_an_error(self):
        # PDSA's own status field, not HTTP.
        resp = fake_response(payload={"status": 400, "message": "Invalid Crop Input",
                                      "data": None})
        with patch("queries.services.pdsa.requests.post", return_value=resp):
            with self.assertRaisesRegex(pdsa.PDSAError, "Invalid Crop Input"):
                pdsa.identify(b"jpeg", ".jpg", 45)

    def test_the_multipart_body_matches_the_document(self):
        resp = fake_response(payload={"status": 200, "data": {}})
        with patch("queries.services.pdsa.requests.post", return_value=resp) as post:
            pdsa.identify(b"jpeg", ".jpg", 45)
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["data"],
                         {"vendor": "irri", "crop": "rice_pest_disease",
                          "crop_age": "45"})
        self.assertEqual(kwargs["headers"], {"x-api-key": "k"})
        self.assertEqual(kwargs["files"]["model_input"][1], b"jpeg")
        self.assertEqual(kwargs["files"]["model_input"][2], "image/jpeg")


class RenderTests(SimpleTestCase):
    """Each of the four reading paths from the document's flow."""

    def test_a_rejected_image_asks_for_a_new_photo(self):
        data = {"prediction_status": {
            "input_validation": {"is_rejected": True,
                                  "rejection_reason": "Input rejected as image is non-crop"},
            "model": {"is_abstained": False, "abstain_reason": None}}}
        answer, label = pdsa.render_answer(data, "Odia")
        self.assertEqual(label, "rejected")
        self.assertIn("non-crop", answer)
        self.assertIn("clear", answer.lower())

    def test_an_abstained_model_does_not_name_a_pest(self):
        # The one thing that MUST NOT happen: a confident-sounding diagnosis
        # after the model refused to commit.
        data = {"prediction_status": {
            "input_validation": {"is_rejected": False, "rejection_reason": None},
            "model": {"is_abstained": True, "abstain_reason": "low confidence"}}}
        answer, label = pdsa.render_answer(data, "Odia")
        self.assertEqual(label, "abstained")
        self.assertNotIn("Hispa", answer)
        self.assertNotIn("Chlorantraniliprole", answer)

    def test_no_advisory_still_names_the_detection(self):
        data = {
            "prediction_status": {
                "input_validation": {"is_rejected": False, "rejection_reason": None},
                "model": {"is_abstained": False, "abstain_reason": None},
            },
            "prediction_data": {"pests": ["hispa"], "diseases": [],
                                "top_prediction": "hispa"},
            "crop_management_guidelines": {},
        }
        answer, label = pdsa.render_answer(data, "Odia")
        self.assertEqual(label, "empty")
        self.assertIn("hispa", answer.lower())

    def test_a_full_response_renders_the_english_block_for_translation(self):
        # The English block feeds translate() for the Odia chain. English is
        # always present in a PDSA response so the chemical dose has to arrive
        # exactly, which is where most agronomic errors creep in.
        data = {
            "prediction_status": {
                "input_validation": {"is_rejected": False, "rejection_reason": None},
                "model": {"is_abstained": False, "abstain_reason": None},
            },
            "prediction_data": {"pests": ["hispa"], "diseases": [],
                                "top_prediction": "hispa"},
            "crop_management_guidelines": {
                "pest_disease": {"en": "Hispa", "or": "ଧାନ ପତ୍ରକୀଟ"},
                "age_specific_advisories": [{
                    "crop_age": 45, "crop_age_range": "41-60",
                    "advisory": None,
                    "biological": {"en": "Conserve spiders.", "or": ""},
                    "mechanical": {"en": "Continue monitoring.", "or": ""},
                    "chemical": {"en": "Chlorantraniliprole 18.5 SC @ 150 ml/ha.",
                                 "or": ""},
                    "sources": ["OUAT publication"],
                }],
            },
        }
        answer, label = pdsa.render_answer(data, "Odia")
        self.assertEqual(label, "identified")
        self.assertIn("Hispa", answer)
        self.assertIn("pest", answer)
        self.assertIn("41-60 days", answer)
        self.assertIn("Conserve spiders.", answer)
        self.assertIn("Chlorantraniliprole 18.5 SC @ 150 ml/ha.", answer)
        self.assertIn("OUAT publication", answer)


class RenderNativeTests(SimpleTestCase):
    """PDSA's own Odia goes out untouched; nothing is translated."""

    DATA = {
        "prediction_data": {"pests": ["hispa"], "diseases": []},
        "crop_management_guidelines": {
            "pest_disease": {"en": "Hispa", "or": "ଧାନ ପତ୍ରକୀଟ"},
            "age_specific_advisories": [{
                "crop_age_range": "41-60",
                "advisory": None,
                "biological": {"en": "Conserve spiders.", "or": "ବୁଢ଼ିଆଣୀ ସଂରକ୍ଷଣ କରନ୍ତୁ।"},
                "mechanical": {"en": "Continue monitoring.", "or": ""},
                "chemical": {"en": "Chlorantraniliprole 18.5 SC @ 150 ml/ha.", "or": ""},
                "sources": ["OUAT publication"],
            }],
        },
    }

    def test_native_odia_is_raw_and_empty_fields_are_left_out(self):
        out = pdsa.render_native(self.DATA, "Odia")
        self.assertIn("ଧାନ ପତ୍ରକୀଟ", out)
        self.assertIn("ବୁଢ଼ିଆଣୀ ସଂରକ୍ଷଣ କରନ୍ତୁ।", out)
        self.assertNotIn("Continue monitoring.", out)   # English block has it
        self.assertNotIn("Chlorantraniliprole", out)
        self.assertIn("41-60", out)
        self.assertIn("OUAT publication", out)

    def test_an_empty_odia_pest_name_falls_back_to_pdsa_english(self):
        data = {**self.DATA, "crop_management_guidelines": {
            **self.DATA["crop_management_guidelines"],
            "pest_disease": {"en": "Hispa", "or": ""}}}
        self.assertIn("Hispa", pdsa.render_native(data, "Odia"))

    def test_no_native_rendering_for_languages_without_headings(self):
        self.assertIsNone(pdsa.render_native(self.DATA, "Hindi"))
