"""Tests for the one thing in image_bank that failed silently in production.

`reindex()` drops the vectors before re-embedding, so when it reports success
after indexing nothing, the image bank is left empty and image queries answer
"no matching reference image was found" forever. That is exactly what happened:
526 rows flagged indexed=True, zero vectors, and a green success message.

No CLIP here — add_image is stubbed. The logic under test is the counting.
"""
from unittest.mock import patch

from django.test import SimpleTestCase

from .services import image_vector_store as vs


class Fake:
    """Stands in for a KnowledgeImage; reindex() only reads .pk."""

    def __init__(self, pk):
        self.pk = pk


class ReindexCountingTests(SimpleTestCase):
    def test_every_failure_is_returned_not_swallowed(self):
        with patch.object(vs, "add_image", side_effect=RuntimeError("no file")):
            indexed, failures = vs.reindex([Fake(1), Fake(2), Fake(3)])
        self.assertEqual(indexed, 0)
        self.assertEqual([pk for pk, _ in failures], [1, 2, 3])
        self.assertIn("no file", failures[0][1])

    def test_one_bad_image_does_not_stop_the_run(self):
        def flaky(ki):
            if ki.pk == 2:
                raise RuntimeError("corrupt jpeg")

        with patch.object(vs, "add_image", side_effect=flaky):
            indexed, failures = vs.reindex([Fake(1), Fake(2), Fake(3)])
        self.assertEqual(indexed, 2)
        self.assertEqual([pk for pk, _ in failures], [2])

    def test_a_clean_run_reports_no_failures(self):
        with patch.object(vs, "add_image", return_value=1):
            indexed, failures = vs.reindex([Fake(1), Fake(2)])
        self.assertEqual((indexed, failures), (2, []))
