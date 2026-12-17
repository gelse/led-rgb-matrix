"""Frame compositing and shared paint utilities.

Widgets render into segment-sized sub-frames; the compositor blits those
onto one full-matrix RGB24 frame. Also home to the colour helpers shared by
all widget types (ported unchanged from the milestone 1 renderer so the
output stays byte-identical).
"""

from __future__ import annotations

from .segments import MATRIX_HEIGHT, MATRIX_WIDTH

# ---------------------------------------------------------------------------
# Paint utilities
# ---------------------------------------------------------------------------


def interpolate_colour(colours: list[list[int]], position: float) -> list[int]:
    """Interpolate between RGB colours at a normalised position (0.0-1.0)."""
    if not colours:
        return [0, 0, 0]
    if len(colours) == 1 or position <= 0.0:
        return list(colours[0])
    if position >= 1.0:
        return list(colours[-1])

    segment = position * (len(colours) - 1)
    idx = int(segment)
    if idx >= len(colours) - 1:
        return list(colours[-1])
    frac = segment - idx
    c0 = colours[idx]
    c1 = colours[idx + 1]
    return [int(c0[i] + (c1[i] - c0[i]) * frac) for i in range(3)]


def scale_colour(colour: list[int], brightness: int) -> tuple[int, int, int]:
    """Scale an RGB colour by a 0-255 brightness factor."""
    factor = brightness / 255.0
    return (int(colour[0] * factor), int(colour[1] * factor),
            int(colour[2] * factor))


def blit_mono(frame: bytearray, frame_w: int, frame_h: int, rows: tuple[int, ...],
              bitmap_w: int, x: int, y: int, colour: tuple[int, int, int]) -> None:
    """Draw a mono bitmap (one int bit-mask per row, bit dx = pixel dx).

    Pixels outside the frame are clipped. The whole bitmap is one colour.
    """
    r, g, b = colour
    for dy, mask in enumerate(rows):
        yy = y + dy
        if yy < 0 or yy >= frame_h:
            continue
        base = yy * frame_w
        for dx in range(bitmap_w):
            if (mask >> dx) & 1:
                xx = x + dx
                if 0 <= xx < frame_w:
                    i = (base + xx) * 3
                    frame[i] = r
                    frame[i + 1] = g
                    frame[i + 2] = b


def draw_line(frame: bytearray, frame_w: int, frame_h: int,
              x0: int, y0: int, x1: int, y1: int,
              colour: tuple[int, int, int]) -> None:
    """Draw a 1 px straight line (Bresenham), clipped to the frame."""
    r, g, b = colour
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        if 0 <= x < frame_w and 0 <= y < frame_h:
            i = (y * frame_w + x) * 3
            frame[i] = r
            frame[i + 1] = g
            frame[i + 2] = b
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def save_ppm(raw: bytes, path: str, width: int = MATRIX_WIDTH,
             height: int = MATRIX_HEIGHT) -> None:
    """Wrap a raw RGB24 frame in a PPM header and save it (for debugging)."""
    header = f"P6\n{width} {height}\n255\n".encode("ascii")
    with open(path, "wb") as f:
        f.write(header + raw)


# ---------------------------------------------------------------------------
# Compositor
# ---------------------------------------------------------------------------


class Compositor:
    """Blits widget sub-frames onto one full-matrix RGB24 frame.

    Also draws segment outlines (rings inside the segment rectangles),
    including on segments that have no widget.
    """

    def __init__(self, width: int = MATRIX_WIDTH, height: int = MATRIX_HEIGHT,
                 segments=()) -> None:
        self.width = width
        self.height = height
        self._frame = bytearray(width * height * 3)
        self.segments = list(segments)

    def compose(self, widgets: list, t: float) -> bytes:
        """Compose all widget sub-frames into a raw RGB24 frame.

        t is the animation clock in seconds (monotonic); widgets that are
        not animating ignore it and return their cached sub-frame.
        """
        frame = self._frame
        frame[:] = b"\x00" * len(frame)
        for widget in widgets:
            seg = widget.segment
            sub = widget.render(t)
            sub_w = seg.width
            row_bytes = sub_w * 3
            for row in range(seg.height):
                src = row * row_bytes
                dst = ((seg.y0 + row) * self.width + seg.x0) * 3
                frame[dst:dst + row_bytes] = sub[src:src + row_bytes]
        for seg in self.segments:
            if seg.has_outline:
                self._draw_outline(frame, seg)
        return bytes(frame)

    def _draw_outline(self, frame: bytearray, seg) -> None:
        """Draw the segment's outline ring inside its rectangle."""
        r, g, b = scale_colour(list(seg.outline_colour), seg.outline_brightness)
        s = seg.outline_size
        for y in range(seg.y0, seg.y1 + 1):
            edge_row = y < seg.y0 + s or y > seg.y1 - s
            base = y * self.width
            for x in range(seg.x0, seg.x1 + 1):
                if edge_row or x < seg.x0 + s or x > seg.x1 - s:
                    i = (base + x) * 3
                    frame[i] = r
                    frame[i + 1] = g
                    frame[i + 2] = b
