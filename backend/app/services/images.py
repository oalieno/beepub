"""Opening pictures that come from strangers.

A few bytes can say they are a picture of any size, and memory for all of it
is taken before the first pixel is looked at.
"""

from typing import IO

from PIL import Image

# Some 5,800 by 8,600: no cover comes near it. Decoding one takes a few
# hundred MB.
MAX_IMAGE_PIXELS = 50_000_000
# What books and websites show. Pillow reads some forty formats more, a few
# of them very slowly. (MPO, a JPEG with a second one in it, is read as one.)
IMAGE_FORMATS = ("JPEG", "PNG", "GIF", "WEBP", "AVIF", "BMP", "TIFF")


def open_image(file: IO[bytes]) -> Image.Image:
    """The picture, ready to be decoded. Raises when it is none, or has too
    many pixels."""
    image = Image.open(file, formats=IMAGE_FORMATS)
    if image.width * image.height > MAX_IMAGE_PIXELS:
        size = f"{image.width}x{image.height}"
        image.close()
        raise ValueError(f"Image too large: {size}")
    return image


def image_size(file: IO[bytes]) -> tuple[int, int]:
    """Its width and height, for which it is read but not decoded: of any
    number of pixels, then. (A page of a long strip can have very many.)"""
    with Image.open(file, formats=IMAGE_FORMATS) as image:
        return image.size
