"""Answerable questions that came back as "no information available".

The third group from the client QA batch. Unlike the input batch the English
was right, and unlike the intent batch the question shape was understood. What
failed was that the documents were never searched with their own vocabulary,
or that a partial answer was thrown away along with the missing figure.

  Q3175  "which rice is suitable for our shallow FIELD"
            Every lowland phrase required the word "land", so no land type was
            detected, no lowland variety was searched for, and the question
            was refused.

  Q3167  "how many GRAMS of tillering fertiliser per acre"
            The documents write that dose in kilograms. The answer repeated
            the document's unit and left the farmer to convert it.

  Q3173  "how much vermicompost per acre"
            Answered with a bare refusal, discarding what the documents do say
            about vermicompost.

The negative cases guard the two ways these fixes could do harm: widening
"shallow" until it swallows the specific lowland ecosystem, and loosening the
refusal until the model starts inventing figures.
"""
from django.test import SimpleTestCase

from queries.services import entity_intent, pipeline


class LowlandRecallTests(SimpleTestCase):
    def test_the_farmers_wording_reaches_lowland(self):
        for phrasing in ("which rice is suitable for our shallow field",
                         "which paddy for a low lying field",
                         "best variety for our low field"):
            with self.subTest(phrasing=phrasing):
                self.assertEqual(
                    "lowland",
                    entity_intent.detect_attributes(phrasing).land_type)

    def test_retrieval_is_given_the_documents_own_word(self):
        variants = pipeline._synonym_variants(
            "which rice is suitable for our shallow field")
        self.assertTrue(any("lowland" in v for v in variants), variants)

    def test_the_specific_ecosystem_still_wins(self):
        # Load-bearing: a variety released for shallow favourable lowland is
        # NOT thereby recommended for any low field, so the specific wording
        # must keep its own facet.
        self.assertEqual(
            "shallow_lowland",
            entity_intent.detect_attributes(
                "Which variety is suitable for shallow lowland?").land_type)

    def test_upland_is_untouched(self):
        self.assertEqual(
            "upland",
            entity_intent.detect_attributes("variety for high land").land_type)

    def test_irrigation_wording_is_not_a_land_type(self):
        # "water stands" is how a farmer describes a lowland field AND how
        # every irrigation instruction is written. It is deliberately not a
        # lowland phrase, or water-management questions would be rerouted.
        self.assertEqual(
            "",
            entity_intent.detect_attributes(
                "how long should water stand in the field?").land_type)


class RequestedUnitTests(SimpleTestCase):
    def test_the_unit_the_farmer_asked_in_is_detected(self):
        self.assertEqual(
            "grams",
            pipeline.requested_unit("How many grams of fertilizer per acre?"))

    def test_the_note_converts_beside_the_document_figure(self):
        note = pipeline._unit_note("How many grams per acre?")
        self.assertIn("converted to grams", note)
        self.assertIn("never change the quantity", note)

    def test_a_unit_mentioned_without_asking_a_quantity_is_ignored(self):
        # Naming a unit is not requesting one.
        self.assertEqual(
            "",
            pipeline.requested_unit("I applied 2 kg of urea last year, is my crop ok?"))

    def test_no_unit_asked_means_no_note(self):
        self.assertEqual("", pipeline._unit_note("How much urea per acre?"))


class ShortfallPolicyTests(SimpleTestCase):
    def test_the_rule_is_in_the_prompt_rules(self):
        rule = pipeline._PARTIAL_ANSWER_RULE
        self.assertIn("ONE short clause", rule)

    def test_the_substitute_must_stay_on_the_same_subject(self):
        self.assertIn("THE SAME input", pipeline._PARTIAL_ANSWER_RULE)

    def test_inventing_a_figure_is_still_forbidden(self):
        # The grounding rule is not loosened by this: the change is that real
        # material is kept, not that missing material may be guessed.
        self.assertIn("Never invent", pipeline._PARTIAL_ANSWER_RULE)

    def test_a_full_refusal_is_still_allowed(self):
        self.assertIn("nothing usable", pipeline._PARTIAL_ANSWER_RULE)
