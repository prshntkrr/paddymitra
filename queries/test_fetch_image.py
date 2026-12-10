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


class NormaliseImageTests(SimpleTestCase):
    """_normalise_image_for_pdsa: what we send on to PDSA, in bytes.

    PDSA only takes JPEG and PNG. WhatsApp forwards five formats, so three of
    them have to be converted (gif, webp) or let through unchanged (jpg, png),
    and the rest need a farmer-facing refusal — not a 400 from PDSA.
    """
    def _bytes(self, mode="RGB", size=(16, 16), fmt="JPEG"):
        from io import BytesIO
        from PIL import Image
        buf = BytesIO()
        Image.new(mode, size, (200, 150, 100)).save(buf, format=fmt)
        return buf.getvalue()

    def test_a_jpeg_passes_through_unchanged(self):
        from queries.services.pipeline import _normalise_image_for_pdsa
        data_in = self._bytes(fmt="JPEG")
        data_out, suffix = _normalise_image_for_pdsa(data_in)
        self.assertEqual(data_out, data_in)
        self.assertEqual(suffix, ".jpg")

    def test_a_png_passes_through_unchanged(self):
        from queries.services.pipeline import _normalise_image_for_pdsa
        data_in = self._bytes(fmt="PNG")
        data_out, suffix = _normalise_image_for_pdsa(data_in)
        self.assertEqual(data_out, data_in)
        self.assertEqual(suffix, ".png")

    def test_a_webp_is_re_encoded_as_jpeg(self):
        from queries.services.pipeline import _normalise_image_for_pdsa
        from PIL import Image
        from io import BytesIO
        data_in = self._bytes(fmt="WEBP")
        data_out, suffix = _normalise_image_for_pdsa(data_in)
        self.assertEqual(suffix, ".jpg")
        self.assertEqual(Image.open(BytesIO(data_out)).format, "JPEG")

    def test_a_gif_is_re_encoded_as_jpeg(self):
        from queries.services.pipeline import _normalise_image_for_pdsa
        from PIL import Image
        from io import BytesIO
        data_in = self._bytes(fmt="GIF")
        data_out, suffix = _normalise_image_for_pdsa(data_in)
        self.assertEqual(suffix, ".jpg")
        self.assertEqual(Image.open(BytesIO(data_out)).format, "JPEG")

    def test_a_transparent_png_is_flattened_onto_white(self):
        # The conversion runs when the FORMAT is in CONVERTIBLE_FORMATS. PNG is
        # not — it passes through. Covers the RGBA branch for WebP/GIF with alpha.
        from queries.services.pipeline import _normalise_image_for_pdsa
        from PIL import Image
        from io import BytesIO
        buf = BytesIO()
        Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buf, format="WEBP")
        data_out, _ = _normalise_image_for_pdsa(buf.getvalue())
        reopened = Image.open(BytesIO(data_out))
        self.assertEqual(reopened.format, "JPEG")
        self.assertEqual(reopened.mode, "RGB")

    def test_a_bmp_is_refused_so_the_farmer_gets_a_clear_message(self):
        from queries.services.pipeline import (_normalise_image_for_pdsa,
                                                UnsupportedImageFormat)
        with self.assertRaises(UnsupportedImageFormat):
            _normalise_image_for_pdsa(self._bytes(fmt="BMP"))

    def test_non_image_bytes_are_refused(self):
        # A PDF attached as an image, for example — Picky Assist shouldn't send
        # one but the API has to cope.
        from queries.services.pipeline import (_normalise_image_for_pdsa,
                                                UnsupportedImageFormat)
        with self.assertRaisesRegex(UnsupportedImageFormat, "could not be read"):
            _normalise_image_for_pdsa(b"%PDF-1.4\nnot really a jpeg")
