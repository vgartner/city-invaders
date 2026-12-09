"""City-wide ground heights in the map pipeline's east/north metre frame.

A geographic grid is sampled in its own frame, even when a map uses a
separate origin. Crops retain the original lattice and vertical reference.
This is build-time data: the game loads the resulting meshes and collision.
"""
import json
import math
from pathlib import Path

import numpy as np

SCHEMA = "city-invaders.elevation/1"


class CoverageError(ValueError):
    """The requested area has no ground data in this city grid."""


def metres_east(lat):
    return 111320.0 * math.cos(math.radians(lat))


def grid_path(path):
    path = Path(path)
    data = json.loads(path.read_text())
    if data.get("schema") == "city-invaders.elevation-link/1":
        return (path.parent / data["source"]).resolve()
    return path


class ElevationGrid:
    def __init__(self, path, lat=None, lon=None, bounds=None, margin=700.0):
        path = grid_path(path)
        data = json.loads(path.read_text())
        schema = data.get("schema")
        if schema not in (None, SCHEMA):
            raise ValueError(f"Unsupported elevation schema: {schema}")
        self.shared = schema == SCHEMA
        self.x0, self.y0, self.step = (float(data[k]) for k in ("x0", "y0", "step"))
        self.nx, self.ny = (int(data[k]) for k in ("nx", "ny"))
        if self.step <= 0 or min(self.nx, self.ny) < 2:
            raise ValueError("Elevation grid needs positive spacing and at least two rows/columns")
        self.h = np.asarray(data["h"], dtype=float).reshape(self.ny, self.nx)
        if not np.isfinite(self.h).all():
            raise ValueError("Elevation grid contains missing/non-finite heights")
        self.sx = 1.0
        self.dx = self.dy = 0.0
        self.water_m = None
        if self.shared:
            if lat is None or lon is None:
                raise ValueError("A city-wide elevation grid requires the map latitude and longitude")
            frame = data["frame"]
            if frame["axes"] != "east_north" or frame["units"] != "metres":
                raise ValueError("Elevation frame must use east/north metres")
            self.sx = metres_east(frame["lat"]) / metres_east(lat)
            self.dx = (lon - frame["lon"]) * metres_east(frame["lat"])
            self.dy = (lat - frame["lat"]) * 110540.0
            vertical = data["vertical"]
            self.h += float(vertical["offset_m"])
            self.water_m = float(vertical["water_m"]) + float(vertical["offset_m"])
            if not math.isfinite(self.water_m):
                raise ValueError("Non-finite water height")
            if bounds is not None:
                self._crop(bounds, margin)

    def _crop(self, bounds, margin):
        """Keep source cells intact; two overlapping crops interpolate identically."""
        ax, ay, bx, by = bounds
        x0, y0 = self.source_xy(ax - margin, ay - margin)
        x1, y1 = self.source_xy(bx + margin, by + margin)
        if x0 < self.x0 or y0 < self.y0 or x1 > self.x0 + (self.nx - 1) * self.step or y1 > self.y0 + (self.ny - 1) * self.step:
            raise CoverageError("Map and horizon exceed the city elevation coverage")
        i = max(0, math.floor((x0 - self.x0) / self.step))
        j = max(0, math.floor((y0 - self.y0) / self.step))
        end_i = min(self.nx, math.ceil((x1 - self.x0) / self.step) + 1)
        end_j = min(self.ny, math.ceil((y1 - self.y0) / self.step) + 1)
        self.h = self.h[j:end_j, i:end_i].copy()
        self.x0 += i * self.step
        self.y0 += j * self.step
        self.ny, self.nx = self.h.shape

    @property
    def coverage(self):
        if not self.shared:
            return None
        return ((self.x0 - self.dx) / self.sx, self.y0 - self.dy,
                (self.x0 + (self.nx - 1) * self.step - self.dx) / self.sx,
                self.y0 + (self.ny - 1) * self.step - self.dy)

    def source_xy(self, x, y):
        return x * self.sx + self.dx, y + self.dy

    def sample(self, x, y):
        x, y = self.source_xy(x, y)
        fx, fy = (x - self.x0) / self.step, (y - self.y0) / self.step
        if self.shared and not (-1e-7 <= fx <= self.nx - 1 + 1e-7 and -1e-7 <= fy <= self.ny - 1 + 1e-7):
            raise CoverageError(f"Ground query outside city elevation coverage: {x:.2f}, {y:.2f}")
        fx = min(max(fx, 0.0), self.nx - 1)
        fy = min(max(fy, 0.0), self.ny - 1)
        i, j = min(int(fx), self.nx - 2), min(int(fy), self.ny - 2)
        a, b = fx - i, fy - j
        return float((self.h[j, i] * (1 - a) + self.h[j, i + 1] * a) * (1 - b)
                     + (self.h[j + 1, i] * (1 - a) + self.h[j + 1, i + 1] * a) * b)


def shared_grid_for(root, lat, lon, bounds, margin=700.0):
    """Reuse a registered city's grid only when the entire map/horizon fits."""
    for path in sorted((Path(root) / 'maps/terrain').glob('*.json')):
        data = json.loads(path.read_text())
        if data.get('schema') != SCHEMA:
            continue
        try:
            ElevationGrid(path, lat, lon, bounds, margin)
        except CoverageError:
            continue
        return path.relative_to(root).as_posix()
    return None
