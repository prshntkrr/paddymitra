"""Answer-intent fixes for the client QA batch: right facts, wrong question.

Unlike the input-layer batch, the English here was CORRECT. Retrieval worked.
What failed was the shape of the answer:

  Q3197  "which fertiliser is best for rice?"
            -> "at panicle initiation, apply 30-35 kg urea and 15 kg MOP"
            A dose for one stage is not an answer to "which one".

  Q3157  "if we do not get urea, what can we use instead?"
            -> the full basal / tillering / panicle UREA schedule
            The one input the farmer ruled out is the one they were given.

  Q3159  "how much farmyard manure per acre?"
            -> "grow a green-manure crop (1 hectare is about 2.47 acres)"
            A different input, with a different rate.

The negative cases are load-bearing. "What fertiliser should I apply in DSR?"
must still earn the COMPLETE schedule — a farmer was once given the basal dose
alone, one seventh of the timetable — so a selection rule that swallowed it
would trade one wrong answer for another.
"""
from django.test import SimpleTestCase

from queries.services import pipeline


class SelectionScopeTests(SimpleTestCase):
    def test_which_fertiliser_is_a_selection_question(self):
        self.assertEqual(
            pipeline.SCOPE_SELECTION,
            pipeline.response_scope("Which fertiliser is best for rice crops?"))

    def test_which_variety_to_grow_is_a_selection_question(self):
        self.assertEqual(
            pipeline.SCOPE_SELECTION,
            pipeline.response_scope("Which variety should I grow this season?"))

    def test_suitability_question_is_a_selection_question(self):
        self.assertEqual(
            pipeline.SCOPE_SELECTION,
            pipeline.response_scope(
                "Which rice variety is suitable for our shallow field?"))

    def test_how_much_still_wins_over_selection(self):
        # "Which is best AND how much" is a quantity question: the figure is
        # what the farmer cannot get anywhere else.
        self.assertEqual(pipeline.SCOPE_QUANTITY,
                         pipeline.response_scope("How much urea is best per acre?"))

    def test_asking_what_to_apply_is_not_a_selection(self):
        # Load-bearing: this must keep its existing behaviour. "Apply" and
        # "use" ask what to DO, and that question earns the whole schedule.
        self.assertEqual(
            pipeline.SCOPE_DEFAULT,
            pipeline.response_scope("What fertiliser should I apply in DSR?"))

    def test_existing_default_question_is_unchanged(self):
        self.assertEqual(pipeline.SCOPE_DEFAULT,
                         pipeline.response_scope("Which varieties suit upland?"))

    def test_the_selection_note_forbids_a_single_stage_dose(self):
        note = pipeline._scope_note("Which fertiliser is best for rice crops?")
        self.assertIn("NAME the options", note)
        self.assertIn("single stage", note)


class NamedInputTests(SimpleTestCase):
    def test_farmyard_manure_family(self):
        for phrasing in ("how much farmyard manure per acre",
                         "how much cow dung per acre",
                         "how much FYM per acre"):
            with self.subTest(phrasing=phrasing):
                self.assertEqual(["farmyard manure (FYM)"],
                                 pipeline.named_inputs(phrasing))

    def test_vermicompost_is_not_reported_as_compost(self):
        # The bare word is a substring of the specific one, and the two have
        # different rates.
        self.assertEqual(["vermicompost"],
                         pipeline.named_inputs("how is vermicompost prepared?"))

    def test_green_manure_is_a_separate_family(self):
        self.assertEqual(["green manure"],
                         pipeline.named_inputs("how much dhaincha for green manuring"))


class DriftGuardTests(SimpleTestCase):
    def test_fym_question_is_pinned_to_fym(self):
        note = pipeline._named_input_note(
            "How much farmyard manure should be applied per acre?")
        self.assertIn("farmyard manure (FYM)", note)
        self.assertIn("green manure", note)      # named as a DIFFERENT input

    def test_no_note_when_no_input_is_named(self):
        self.assertEqual("", pipeline._named_input_note("When should I transplant?"))

    def test_no_note_when_two_inputs_are_compared(self):
        # "Urea or DAP?" is a real comparison; pinning it to one would break it.
        self.assertEqual("", pipeline._named_input_note("Should I use urea or DAP?"))


class SubstitutionTests(SimpleTestCase):
    QUESTION = "If we do not get urea, what fertiliser can we use instead?"

    def test_substitution_is_detected_and_names_the_input(self):
        note = pipeline._substitution_note(self.QUESTION)
        self.assertIn("SUBSTITUTION", note)
        self.assertIn("urea", note)

    def test_the_ruled_out_input_is_forbidden_as_the_answer(self):
        note = pipeline._substitution_note(self.QUESTION)
        self.assertIn("Do NOT answer with the", note)

    def test_an_ordinary_question_gets_no_substitution_note(self):
        self.assertEqual("", pipeline._substitution_note("How much urea per acre?"))

    def test_the_two_notes_never_both_fire(self):
        # A substitution question names an input it must NOT be pinned to.
        self.assertEqual("", pipeline._named_input_note(self.QUESTION))
        self.assertNotEqual("", pipeline._substitution_note(self.QUESTION))

    def test_retrieval_is_given_a_product_name_to_search_for(self):
        # The documents never say "alternative"; they say the product's name.
        variants = pipeline._synonym_variants(self.QUESTION)
        self.assertTrue(any("ammonium sulphate" in v for v in variants), variants)
