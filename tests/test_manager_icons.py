from PIL import Image

from k3ee.manager_cia import rgb565_tiled
from k3ee.manager_icons import SMDH_LARGE, icon_texture, smdh_image


def test_smdh_pixels_are_kept_in_the_icon_view_texture():
    image = Image.new("RGB", (48, 48), "#ff0000")
    image.paste("#0000ff", (0, 31, 48, 48))
    raw = bytearray(SMDH_LARGE.stop)
    raw[:4] = b"SMDH"
    raw[SMDH_LARGE] = rgb565_tiled(image)

    decoded = smdh_image(raw)
    texture = icon_texture(decoded, "RGB565")
    view = Image.new("RGB", (64, 64))
    view.paste(image, (0, 16))

    assert decoded.convert("RGB").tobytes() == image.tobytes()
    assert texture == rgb565_tiled(view)
