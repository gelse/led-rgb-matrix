"""Color radar test widget for the custom widget feature.

A rotating, concentric rainbow pattern (psychedelic radar scan) filling the
inscribed disc of the segment; pixels outside the disc stay black. It has
no Home Assistant entities and animates continuously.

Config example:
    {
      "type": "custom",
      "segment": "main",
      "source": "widgets/color_radar.py",
      "class": "ColorRadar",
      "params": { "speed": 1.0 }
    }

Params:
    speed (number, optional, default 1.0) — animation-rate multiplier;
        invalid or non-positive values fall back to 1.0.
"""

import colorsys
import math


class ColorRadar:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
        speed = params.get("speed", 1.0)
        if (isinstance(speed, bool)
                or not isinstance(speed, (int, float))
                or not math.isfinite(speed)
                or speed <= 0):
            speed = 1.0
        self.speed = float(speed)

        count = width * height
        self._phases = [0] * count
        self._brights = [0] * count
        cx = (width - 1) / 2.0
        cy = (height - 1) / 2.0
        radius = min(width, height) / 2.0
        for y in range(height):
            for x in range(width):
                index = y * width + x
                dx = x - cx
                dy = y - cy
                distance = math.hypot(dx, dy)
                if radius <= 0 or distance > radius:
                    continue
                angle = (math.atan2(dy, dx) / (2.0 * math.pi)) % 1.0
                rnorm = distance / radius
                # Angle term rotates the rainbow; radius term adds rings.
                phase = angle + 0.9 * rnorm
                self._phases[index] = int(phase * 256.0)
                self._brights[index] = int(
                    255.0 * (0.35 + 0.65 * (1.0 - rnorm))
                )
        self._hue_table = []
        for step in range(256):
            r, g, b = colorsys.hsv_to_rgb(step / 256.0, 1.0, 1.0)
            self._hue_table.append((int(r * 255), int(g * 255), int(b * 255)))

    def entities(self):
        return []

    def wants_animation(self):
        return True

    def render(self, values, t):
        frame = bytearray(self.width * self.height * 3)
        shift = int(-t * self.speed * 0.3 * 256.0)
        phases = self._phases
        brights = self._brights
        table = self._hue_table
        for index in range(len(phases)):
            bright = brights[index]
            if not bright:
                continue
            hue = (phases[index] + shift) & 255
            r, g, b = table[hue]
            offset = index * 3
            frame[offset] = r * bright // 255
            frame[offset + 1] = g * bright // 255
            frame[offset + 2] = b * bright // 255
        return bytes(frame)
