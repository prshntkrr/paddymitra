"""fetch_image(): the size cap, and the suffix a gateway does not give us.

The cap is the point. fetch_audio has none and does not need one — a voice note
is bounded by WhatsApp. `image_url` is whatever the caller points at, and this
downloads it on a worker thread inside the web process, so without a limit one
request can take the service's memory with it.
"""
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from queries.services.pipeline import IMAGE_MAX_BYTES, fetch_image


def response(body: bytes, headers=None):
    fake = Mock()
    fake.headers = headers or {}
    fake.raise_for_status = Mock()
    fake.iter_content = Mock(return_value=[body])
    fake.close = Mock()
    return fake


class FetchImageTests(SimpleTestCase):
    def test_a_normal_photo_comes_back_whole(self):
        with patch("queries.services.pipeline.requests.get",
                   return_value=response(b"\xff\xd8jpeg-bytes")):
            data, suffix = fetch_image("https://e.co/leaf.jpg")
        self.assertEqual(data, b"\xff\xd8jpeg-bytes")
        self.assertEqual(suffix, ".jpg")

    def test_an_oversized_body_is_refused_while_streaming(self):
        # No Content-Length at all, which is exactly how an oversized body
        # arrives when the server would rather not say.
        oversized = b"x" * (IMAGE_MAX_BYTES + 1)
        with patch("queries.services.pipeline.requests.get",
                   return_value=response(oversized)):
            with self.assertRaisesRegex(ValueError, "exceeds"):
                fetch_image("https://e.co/huge.jpg")

    def test_a_declared_oversize_is_refused_before_downloading(self):
        fake = response(b"", {"Content-Length": str(IMAGE_MAX_BYTES + 1)})
        with patch("queries.services.pipeline.requests.get", return_value=fake):
            with self.assertRaisesRegex(ValueError, "limit is"):
                fetch_image("https://e.co/huge.jpg")
        fake.iter_content.assert_not_called()

    def test_an_extensionless_gateway_link_is_treated_as_jpeg(self):
        # Gateway media links are usually an opaque id. PIL sniffs the real
        # format; the suffix only has to be one it will open.
        with patch("queries.services.pipeline.requests.get",
                   return_value=response(b"jpeg")):
            _, suffix = fetch_image("https://e.co/media/abc123?token=x")
        self.assertEqual(suffix, ".jpg")

    def test_an_empty_url_fails_before_any_request(self):
        with patch("queries.services.pipeline.requests.get") as get:
            with self.assertRaisesRegex(ValueError, "image_url missing"):
                fetch_image("")
        get.assert_not_called()
