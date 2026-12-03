"""Input-layer repairs for the wrong answers reported in the client QA batch.

Every case here is a question whose ENGLISH was already wrong before retrieval
ran, so no amount of RAG tuning could have saved it. The fixes are all
deterministic and all upstream of the translator.

Reported question -> what the farmer actually got:

  Q3164  ଆମ ପିପିଲି ପାଇଁ ଭଲ ଧାନ     -> "which rice is good for our BABIES"
  Q3185  ରବି ଭାଇ, 120 ଦିନ କିସମ...  -> "Rabi Bhai, what is 120 days variety rice"
  Q3192  ଧାନ ପାଚିଗଲା ପରେ...ଗୁଣ୍ଡି  -> "after the rice is COOKED, the SOIL gundhi"
  Q3177  ଫଲ୍ସ ମୋଟ୍ସ                -> "false POSITIVES"
  Q3172  ଖତ ... ଏକର ପ୍ରତି          -> FYM not recognised at all
  Q3188  ହଜାରେ ସତରର ଅବଧି          -> "the duration for 1000 satara"

The near-misses matter as much as the fixes, so each one is asserted too: a
repair that over-fires costs a different answer than the one it saved.
"""
from django.test import SimpleTestCase

from queries.services.odia_numbers import convert_odia_numbers
from queries.services.pipeline import _strip_vocative
from queries.services.technical_terms import protect_input_terms


class PlaceNameTests(SimpleTestCase):
    def test_pipili_survives_as_a_place(self):
        # ପିପିଲି was translated as "babies" (ପିଲା = child).
        out, found = protect_input_terms("ଆମ ପିପିଲି ପାଇଁ ଭଲ ଧାନ କେଉଁଟା?")
        self.assertIn("Pipili", out)
        self.assertIn("Pipili", found)

    def test_unlisted_text_is_untouched(self):
        out, found = protect_input_terms("ଭଲ ଧାନ କେଉଁଟା?")
        self.assertNotIn("Pipili", found)


class VocativeTests(SimpleTestCase):
    def test_leading_address_is_dropped(self):
        out = _strip_vocative("ରବି ଭାଇ, 120 ଦିନ କିସମ ଧାନ କ'ଣ?")
        self.assertNotIn("ଭାଇ", out)
        self.assertTrue(out.startswith("120"))

    def test_bare_greeting_is_dropped(self):
        self.assertEqual(_strip_vocative("ନମସ୍କାର, ଧାନ କିସମ କ'ଣ?"), "ଧାନ କିସମ କ'ଣ?")

    def test_bhai_mid_sentence_is_kept(self):
        # Only a LEADING address is an address. ଭାଇ elsewhere is a real word.
        q = "ମୋ ଭାଇ ଧାନ ଚାଷ କରୁଛି, ସାର କେତେ ଦେବି?"
        self.assertEqual(_strip_vocative(q), q)

    def test_address_without_comma_is_kept(self):
        # No pause means it is probably not an address; leave it to the model.
        q = "ରବି ଭାଇ ଧାନ ଚାଷ କରନ୍ତି"
        self.assertEqual(_strip_vocative(q), q)

    def test_address_alone_is_not_emptied(self):
        self.assertEqual(_strip_vocative("ନମସ୍କାର,"), "ନମସ୍କାର,")


class PestAndDiseaseTests(SimpleTestCase):
    def test_gundhi_bug_is_pinned(self):
        out, found = protect_input_terms("ଧାନରେ ଗୁଣ୍ଡି ପୋକ ଲାଗୁଛି")
        self.assertIn("gundhi bug", out)
        self.assertIn("gundhi", found)

    def test_false_smut_survives_stt_mangling(self):
        # The STT spelling, not the dictionary one — that is what arrives.
        out, _ = protect_input_terms("ପୂଜା ଧାନରେ ଫଲ୍ସ ମୋଟ୍ସ ହଉଛି")
        self.assertIn("false smut", out)

    def test_a_two_word_name_is_pinned_whole(self):
        # Pinning only the first word pinned 'false', which tells retrieval
        # nothing and was appended on its own as a bare "(false)" when Google
        # rendered the term as "fake smut".
        _, found = protect_input_terms("ପୂଜା ଧାନରେ ଫଲ୍ସ ମୋଟ୍ସ ହଉଛି")
        self.assertIn("false smut", found)
        self.assertNotIn("false", found)

    def test_the_acronym_form_still_pins_the_acronym(self):
        # The other phrase shape: 'BGA (blue-green algae)' must still pin BGA.
        _, found = protect_input_terms("ନୀଳ ହରିତ ଶୈବାଳ କେତେ?")
        self.assertIn("BGA", found)

    def test_the_colour_word_does_not_become_a_different_pest(self):
        # ମାଟିଆ is the bug's colour; translated literally it became the
        # "soil gundhi bug", which the documents have never heard of.
        out, _ = protect_input_terms("ଧାନରେ ମାଟିଆ ଗୁଣ୍ଡି ପୋକ ଲାଗୁଛନ୍ତି")
        self.assertIn("gundhi bug", out)
        self.assertNotIn("ମାଟିଆ", out)


class RipeningTests(SimpleTestCase):
    """ପାଚିବା is ripening for a crop and cooking for food. The food sense won.

    The rule against it was written into the translation PROMPT, and Google
    Translate — the primary engine — never reads the prompt. Substituting the
    English before the text leaves the pipeline is what actually works.
    """

    def test_ripened_is_english_before_the_translator_sees_it(self):
        out, _ = protect_input_terms("ଧାନ ପାଚିଗଲା ପରେ ପୋକ ଲାଗୁଛି")
        self.assertIn("ripened", out)
        self.assertNotIn("ପାଚିଗଲା", out)

    def test_rotted_is_not_confused_with_ripened(self):
        # ପଚିଗଲା (rotted) and ପାଚିଗଲା (ripened) differ by one vowel sign.
        out, found = protect_input_terms("ଧାନ ପଚିଗଲା")
        self.assertNotIn("ripened", out)
        self.assertIn("rot", found)


class ManureTests(SimpleTestCase):
    def test_bare_khata_reaches_fym(self):
        out, _ = protect_input_terms("ଏକର ପ୍ରତି କେତେ ଖତ ଦେବି?")
        self.assertIn("FYM", out)

    def test_vermicompost_is_not_degraded_to_fym(self):
        # ଜିଆ ଖତ is a different product with a different rate. Longest-first
        # ordering is what keeps these apart.
        out, _ = protect_input_terms("ଜିଆ ଖତ ଏକର ପିଛା କେତେ ଦେବି?")
        self.assertIn("vermicompost", out)
        self.assertNotIn("FYM", out)

    def test_cow_dung_manure_is_fym(self):
        out, _ = protect_input_terms("ଗୋବର ଖତ କେତେ ପ୍ରୟୋଗ କରିବି?")
        self.assertIn("FYM", out)

    def test_case_ending_still_matches(self):
        # Odia glues the ending on; the bare form is rarely what is spoken.
        out, _ = protect_input_terms("ଖତରେ କଣ ଅଛି?")
        self.assertIn("FYM", out)
        self.assertIn("ରେ", out)          # the ending must survive

    def test_a_longer_word_starting_with_khata_is_untouched(self):
        # ଖତିଆନ is the land record, not manure. A phrase rule is a substring
        # match, so without a tail guard this became "manure (FYM)ିଆନ".
        q = "ଖତିଆନ ଦେଖାନ୍ତୁ"
        out, _ = protect_input_terms(q)
        self.assertNotIn("FYM", out)


class MediumLandTests(SimpleTestCase):
    """A land type must not be readable as a duration class.

    synonyms.py already maps these phrases to "medium land", but _load() merges
    synonyms.json OVER the built-in seed per canonical term, so a server-side
    entry filing one of them under "medium-maturing variety" compiles at the
    same length and the tie decides the answer. Pinning upstream of
    canonicalise() is what makes the land reading unconditional.
    """

    def test_medium_land_is_english_before_canonicalise_runs(self):
        for phrasing in ("ମଧ୍ୟମ ପ୍ରକାର ଜମି ପାଇଁ କେଉଁ ଧାନ ଭଲ?",
                         "ମଧ୍ୟମ କିସମ ଜମିରେ କେଉଁ ଧାନ?",
                         "ମଧ୍ୟମ ଜମି ପାଇଁ ଧାନ"):
            with self.subTest(phrasing=phrasing):
                out, found = protect_input_terms(phrasing)
                self.assertIn("medium land", out)
                self.assertIn("medium land", found)

    def test_the_duration_question_is_left_alone(self):
        # ମଧ୍ୟମ କିସମ without ଜମି IS the duration class, and canonicalise() must
        # still be the thing that handles it.
        out, found = protect_input_terms("ମଧ୍ୟମ କିସମ ଧାନ କେତେ ଦିନ?")
        self.assertNotIn("medium land", out)
        self.assertNotIn("medium land", found)

    def test_the_pinned_term_is_the_one_the_documents_use(self):
        # Load-bearing: the pin is only useful if the facet detector agrees.
        from queries.services import entity_intent
        self.assertEqual(
            "medium_land",
            entity_intent.detect_attributes(
                "which rice is good for medium land").land_type)


class CompositeNumberTests(SimpleTestCase):
    def test_case_suffix_does_not_hide_the_second_half(self):
        out, conv = convert_odia_numbers("ହଜାରେ ସତରର ଅବଧି କେତେ ଦିନ?")
        self.assertIn("1017", out)
        self.assertTrue(conv)

    def test_plain_composite_still_works(self):
        out, _ = convert_odia_numbers("ହଜାରେ ନଅ ଧାନ")
        self.assertIn("1009", out)

    def test_acre_is_never_split_into_one(self):
        # ଏକର is a unit, not ଏକ + ର. This is the regression the strict word
        # boundary was protecting, so it is asserted in both positions.
        out, _ = convert_odia_numbers("ଏକର ପ୍ରତି କେତେ ସାର?")
        self.assertNotIn("1", out)

    def test_acre_after_a_number_word_is_never_split(self):
        out, _ = convert_odia_numbers("ହଜାରେ ଏକର ଜମି")
        self.assertNotIn("1001", out)
