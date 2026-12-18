"""Display output for the RGB LED matrix.

Runs the `ledcat` binary from the rpi-rgb-led-matrix driver submodule as a
persistent subprocess and feeds it raw RGB24 frames on stdin.

ledcat specifics (from examples-api-use/ledcat.cc):
- it reads exactly width*height*3 raw bytes per frame (no PPM header)
- it blocks waiting for the next frame while stdin stays open
- it clears the matrix and exits when stdin reaches EOF

So the process must stay alive for the image to remain visible, which is
why this module keeps one ledcat process open and writes frames to it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .config import DRIVER_SUBMODULE_PATH

MATRIX_ROWS = 64
MATRIX_COLS = 64
FRAME_BYTES = MATRIX_ROWS * MATRIX_COLS * 3  # 12288


def ledcat_path_for_driver_root(
    driver_root: str | Path = DRIVER_SUBMODULE_PATH,
) -> Path:
    """ledcat binary path inside the driver submodule checkout.

    Defaults to the fixed relative submodule path
    ``third_party/rpi-rgb-led-matrix`` under the current working directory.
    """
    return Path(driver_root) / "examples-api-use" / "ledcat"


class MatrixDisplay:
    """Persistent connection to the matrix via a ledcat subprocess."""

    def __init__(self, rows: int = MATRIX_ROWS, cols: int = MATRIX_COLS,
                 ledcat_path: Path | str | None = None) -> None:
        self.rows = rows
        self.cols = cols
        self.frame_bytes = rows * cols * 3

        if ledcat_path is None:
            ledcat_path = ledcat_path_for_driver_root()
        ledcat_path = Path(ledcat_path)
        if not ledcat_path.exists():
            raise RuntimeError(
                f"ledcat binary not found at {ledcat_path}. The driver "
                f"submodule lives at {DRIVER_SUBMODULE_PATH} relative to the "
                "working directory; initialise and build it with: "
                "git submodule update --init --recursive && "
                f"make -C {DRIVER_SUBMODULE_PATH}"
            )

        try:
            self._proc = subprocess.Popen(
                [
                    str(ledcat_path),
                    f"--led-rows={rows}",
                    f"--led-cols={cols}",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=None,  # inherit: show ledcat errors in the terminal
            )
        except OSError as exc:
            raise RuntimeError(
                f"could not launch ledcat at {ledcat_path}: {exc} — "
                "ensure the file is executable and built for this system"
            ) from exc

    def show(self, frame: bytes) -> None:
        """Send one raw RGB24 frame to the matrix.

        Keeps stdin open so ledcat continues displaying the frame until
        the next one arrives or close() is called.
        """
        if len(frame) != self.frame_bytes:
            raise ValueError(
                f"frame must be {self.frame_bytes} bytes "
                f"({self.rows}x{self.cols} RGB24), got {len(frame)}"
            )
        if self._proc.poll() is not None:
            raise RuntimeError(
                "ledcat exited unexpectedly "
                f"(exit code {self._proc.returncode}). "
                "Is another program already using the matrix?"
            )
        try:
            self._proc.stdin.write(frame)
            self._proc.stdin.flush()
        except BrokenPipeError as exc:
            raise RuntimeError(
                "ledcat pipe broke — the matrix process died. "
                "Is another program already using the matrix?"
            ) from exc

    def close(self) -> None:
        """Close stdin so ledcat clears the matrix and exits."""
        if self._proc.poll() is None:
            try:
                self._proc.stdin.close()
            except OSError:
                pass
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()

    def __enter__(self) -> "MatrixDisplay":
        return self

    def __exit__(self, *exc) -> None:
        self.close()