"""A made-up circuit for the simulator: outline, lap-fraction lookup, speed profile."""
from __future__ import annotations

import bisect
import math


class Track:
    def __init__(self, name: str = "Demo Circuit", length_m: float = 5400.0, n: int = 480):
        self.name = name
        raw = []
        for i in range(n):
            t = 2 * math.pi * i / n
            r = 1 + 0.22 * math.cos(2 * t + 0.6) + 0.14 * math.cos(3 * t + 1.9) + 0.07 * math.cos(5 * t + 0.4)
            raw.append((1.55 * r * math.cos(t), r * math.sin(t)))
        raw_len = sum(math.dist(raw[i], raw[(i + 1) % n]) for i in range(n))
        k = length_m / raw_len
        self.points = [(x * k, y * k) for x, y in raw]
        self.n = n
        self.seg = [math.dist(self.points[i], self.points[(i + 1) % n]) for i in range(n)]
        self.cum = [0.0]
        for s in self.seg:
            self.cum.append(self.cum[-1] + s)
        self.length = self.cum[-1]
        self.profile = self._speed_profile()
        # Seconds for one lap if a car drove at exactly `profile` m/s.
        self.t0 = sum(s / p for s, p in zip(self.seg, self.profile))
        self.hot_spots = self._hot_spots()

    def _curvature(self) -> list[float]:
        out = []
        for i in range(self.n):
            a, b, c = self.points[i - 1], self.points[i], self.points[(i + 1) % self.n]
            h1 = math.atan2(b[1] - a[1], b[0] - a[0])
            h2 = math.atan2(c[1] - b[1], c[0] - b[0])
            d = (h2 - h1 + math.pi) % (2 * math.pi) - math.pi
            out.append(abs(d) / self.seg[i])
        return out

    def _speed_profile(self) -> list[float]:
        curv = self._curvature()
        kmax = max(curv)
        raw = [1.0 / (1.0 + 2.2 * c / kmax) for c in curv]
        w = 6
        return [sum(raw[(i + j) % self.n] for j in range(-w, w + 1)) / (2 * w + 1) for i in range(self.n)]

    def _hot_spots(self) -> list[float]:
        """Lap fractions of the three slowest corners, where incidents cluster."""
        mins = [i for i in range(self.n)
                if self.profile[i] <= self.profile[i - 1] and self.profile[i] < self.profile[(i + 1) % self.n]]
        mins.sort(key=lambda i: self.profile[i])
        return sorted(self.cum[i] / self.length for i in mins[:3])

    def _index(self, frac: float) -> tuple[int, float]:
        d = (frac % 1.0) * self.length
        i = min(bisect.bisect_right(self.cum, d) - 1, self.n - 1)
        return i, (d - self.cum[i]) / self.seg[i]

    def xy(self, frac: float) -> tuple[float, float]:
        i, u = self._index(frac)
        a, b = self.points[i], self.points[(i + 1) % self.n]
        return a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u

    def speed_factor(self, frac: float) -> float:
        i, _ = self._index(frac)
        return self.profile[i]

    def outline(self) -> list[list[float]]:
        """[x, y, lap_frac] rows for drawing the map."""
        return [[round(x, 1), round(y, 1), round(self.cum[i] / self.length, 4)]
                for i, (x, y) in enumerate(self.points)]
