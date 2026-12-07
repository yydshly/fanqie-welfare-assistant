from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


# Samples from the same coin-detail font used by the row templates.
AMOUNT_SAMPLES = {
    "return_ledger_amount": "23400",
    "return_day2_ledger_amount": "46800",
    "browse_ledger_360": "360",
    "browse_amount": "100",
    "timed_ledger_189": "189",
    "float_ledger_75": "75",
    "rain_ledger_53": "53",
    "reading_challenge_ledger_98": "98",
    "float_ledger_90": "90",
    "water_ledger_94": "94",
    "float_ledger_68": "68",
    "daily_signin_ledger_amount": "2828",
    "meal_79_amount": "79",
}


def _glyphs(pixels: np.ndarray) -> list[tuple[float, np.ndarray]]:
    ink = pixels < 215
    rows = np.flatnonzero(ink.any(axis=1))
    if not rows.size or not 8 <= rows[-1] - rows[0] + 1 <= 17:
        return []
    edges = np.flatnonzero(np.diff(np.r_[False, ink.any(axis=0), False])).reshape(-1, 2)
    symbols = []
    for left, right in edges:
        ys = np.flatnonzero(ink[:, left:right].any(axis=1))
        glyph = pixels[ys[0]:ys[-1] + 1, left:right]
        ratio = glyph.shape[1] / glyph.shape[0]
        strength = np.maximum(0, 245 - glyph.astype(np.float32))
        vector = cv2.resize(strength, (11, 17), interpolation=cv2.INTER_LINEAR).ravel()
        symbols.append((ratio, vector / np.linalg.norm(vector)))
    return symbols


class LedgerAmounts:
    def __init__(self, folder: Path):
        self.samples: dict[str, list[tuple[float, np.ndarray]]] = {}
        for file, digits in AMOUNT_SAMPLES.items():
            encoded = np.frombuffer((folder / f"{file}.png").read_bytes(), dtype=np.uint8)
            pixels = cv2.imdecode(encoded, cv2.IMREAD_GRAYSCALE)
            symbols = _glyphs(pixels)
            if len(symbols) != len(digits) + 1:
                raise ValueError(f"金币明细的数字样本无法读取：{file}")
            for label, glyph in zip(f"+{digits}", symbols):
                self.samples.setdefault(label, []).append(glyph)

    def read(self, pixels: np.ndarray) -> str | None:
        symbols = _glyphs(pixels)
        if len(symbols) < 2:
            return None
        digits = []
        for ratio, vector in symbols:
            scores = {
                label: max(float(vector @ reference) - 0.45 * abs(ratio - shape) for shape, reference in samples)
                for label, samples in self.samples.items()
            }
            best, next_best = sorted(scores, key=scores.get, reverse=True)[:2]
            if scores[best] < 0.76 or scores[best] - scores[next_best] < 0.07:
                return None
            digits.append(best)
        amount = "".join(digits)
        return amount if amount.startswith("+") and amount[1:].isdecimal() else None
