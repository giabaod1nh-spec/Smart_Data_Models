"""Simulation-time arrival clock. Rates are veh/h; residual hazard survives boundaries."""
import math
import random


class ArrivalClock:
    def __init__(self, seed, model="uniform"):
        if model not in ("uniform", "poisson"):
            raise ValueError("arrival model must be uniform or poisson")
        self.random = random.Random(seed)
        self.model = model
        self.time = 0.0
        self.remaining = self._draw()

    def _draw(self):
        return self.random.expovariate(1.0) if self.model == "poisson" else 1.0

    def advance(self, end, rate):
        rate = float(rate)
        if not math.isfinite(rate) or rate < 0 or not math.isfinite(end) or end < self.time:
            raise ValueError("invalid arrival time or rate")
        result = []
        cursor = self.time
        intensity = rate / 3600.0
        while intensity and (end - cursor) * intensity >= self.remaining:
            cursor += self.remaining / intensity
            result.append(cursor)
            self.remaining = self._draw()
        self.remaining -= (end - cursor) * intensity
        self.time = end
        return result

    def advance_profile(self, end, segments):
        """Segments are (start_seconds, rate), sorted and beginning at zero."""
        if not segments or segments[0][0] != 0:
            raise ValueError("profile must start at zero")
        for i, (start, rate) in enumerate(segments):
            if not math.isfinite(start) or start < 0 or not math.isfinite(rate) or rate < 0:
                raise ValueError("invalid profile")
            if i and start <= segments[i - 1][0]:
                raise ValueError("profile boundaries must increase")
        result = []
        for i, (start, rate) in enumerate(segments):
            stop = min(end, segments[i + 1][0]) if i + 1 < len(segments) else end
            if stop > self.time:
                result.extend(self.advance(stop, rate))
        return result
