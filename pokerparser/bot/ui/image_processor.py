"""Image processing utilities for Botzilla UI assets."""

import io
from PIL import Image
from ...utils.logger import log


def squarify_image_bytes(content: bytes, padding_ratio: float = 0.05) -> bytes:
    """Pad rectangular image bytes to a 1:1 transparent square PNG so Discord thumbnails do not crop."""
    try:
        with Image.open(io.BytesIO(content)) as img:
            img = img.convert("RGBA")
            w, h = img.size
            if w == h and padding_ratio == 0:
                return content

            max_side = max(w, h)
            canvas_size = int(max_side * (1.0 + 2 * padding_ratio))
            square_img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))

            offset_x = (canvas_size - w) // 2
            offset_y = (canvas_size - h) // 2
            square_img.paste(img, (offset_x, offset_y), img)

            out = io.BytesIO()
            square_img.save(out, format="PNG")
            return out.getvalue()
    except Exception as e:
        log.debug(f"Could not squarify image: {e}")
        return content


def squarify_image_file(path: str, padding_ratio: float = 0.05) -> None:
    """Ensure a local image file on disk is padded to a 1:1 square with transparent background."""
    try:
        with Image.open(path) as img:
            w, h = img.size
            if w == h:
                return
        with open(path, "rb") as f:
            content = f.read()
        processed = squarify_image_bytes(content, padding_ratio=padding_ratio)
        with open(path, "wb") as f:
            f.write(processed)
    except Exception as e:
        log.debug(f"Failed to squarify existing logo file {path}: {e}")

