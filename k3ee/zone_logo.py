"""닌텐도 존 HOME 배너와 앱 로고에서 함께 쓰는 한글 글자 모양."""
from PIL import Image, ImageDraw

from .badge_pics import font


LOGO_TEXT = "닌텐도 존"


def wordmark_mask(size: tuple[int, int], height: int, right: int, bottom: int) -> Image.Image:
    """같은 획과 자간으로 그려, 지정한 오른쪽 끝과 아래쪽 높이에 맞춘다."""
    typeface = font(160, weight=350)
    bounds = typeface.getbbox(LOGO_TEXT)
    mask = Image.new("L", (bounds[2] - bounds[0], bounds[3] - bounds[1]))
    ImageDraw.Draw(mask).text((-bounds[0], -bounds[1]), LOGO_TEXT, font=typeface, fill=255)
    glyphs = mask.crop(mask.getbbox())
    width = round(glyphs.width * height / glyphs.height)
    glyphs = glyphs.resize((width, height), Image.Resampling.LANCZOS)

    result = Image.new("L", size)
    result.paste(glyphs, (right - width, bottom - height))
    return result
