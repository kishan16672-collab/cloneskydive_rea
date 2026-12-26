"""In-memory image resizing and JPEG/WebP encoding for low token usage."""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image

from ..geometry import scaled_size
from .base import Frame


@dataclass(frozen=True)
class EncodedFrame:
    data: bytes
    mime: str
    width: int
    height: int
    approx_tokens: int

    def to_data_url(self) -> str:
        return f"data:{self.mime};base64,{(__import__('base64').b64encode(self.data)).decode('ascii')}"


def encode_frame(
    frame: Frame,
    *,
    scale: float = 0.5,
    max_width: int = 1280,
    image_format: str = "jpeg",
    quality: int = 75,
) -> EncodedFrame:
    """Downscale and compress a frame in memory; never writes to disk."""
    width, height = scaled_size(frame.width, frame.height, scale, max_width)
    img = frame.image.convert("RGB")
    if (width, height) != img.size:
        img = img.resize((width, height), Image.Resampling.LANCZOS)

    buffer = io.BytesIO()
    if image_format == "webp":
        img.save(buffer, format="WEBP", quality=quality, method=4)
        mime = "image/webp"
    elif image_format == "jpeg":
        img.save(buffer, format="JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
    else:
        raise ValueError(f"Unsupported image format: {image_format}")

    data = buffer.getvalue()
    # Rough vision-token estimate (~750 pixels per token for common vision encoders).
    return EncodedFrame(
        data=data,
        mime=mime,
        width=width,
        height=height,
        approx_tokens=max(1, (width * height) // 750),
    )
