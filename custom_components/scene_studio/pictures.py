# Added by andrejem (2026): opening pictures with a limit on their size in pixels (blocking, Pillow).
"""Pictures from outside (album covers, uploaded photos) are small as files but can be huge in memory."""

import io

# A picture needs about 4 bytes per pixel in memory, whatever the size of the file: 24 megapixels are
# about 100 MB. Album covers have 1-9 megapixels.
MAX_PIXELS = 24_000_000


class PictureTooLarge(ValueError):
    """The picture has more pixels than MAX_PIXELS."""


def open_rgb(source, side: int):
    """Picture as RGB, ``source`` is a path or the bytes of a picture.

    Only its size is read before it is decoded. A JPEG above the limit (a photo of a modern camera) is
    decoded smaller, at least ``side`` pixels; any other picture above it raises PictureTooLarge.
    """
    from PIL import Image  # Pillow ships with Home Assistant

    image = Image.open(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source)
    if image.width * image.height > MAX_PIXELS:
        image.draft("RGB", (side, side))
    if image.width * image.height > MAX_PIXELS:
        raise PictureTooLarge(f"picture with {image.width} x {image.height} pixels is too large")
    return image.convert("RGB")
