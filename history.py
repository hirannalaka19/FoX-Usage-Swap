"""Usage history for the 7-day graphs.

cswap keeps no history, so the app records one sample per account at most
every SAMPLE_GAP_S, to history.jsonl in the app's APPDATA folder. Samples older
than KEEP_DAYS are dropped when the file is loaded.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cswap_data import Snapshot

SAMPLE_GAP_S = 600
KEEP_DAYS = 35
GRAPH_DAYS = 7
MAX_FILE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Sample:
    t: int                              # unix seconds
    email: str
    values: tuple[tuple[str, float], ...]   # (window label, percent)

    def value(self, label: str) -> float | None:
        return next((v for k, v in self.values if k == label), None)


def history_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXUsageSwap" / "history.jsonl"


def _encode(sample: Sample) -> str:
    return json.dumps({"t": sample.t, "e": sample.email, "w": dict(sample.values)}, separators=(",", ":"))


def _decode(line: str) -> Sample | None:
    try:
        raw = json.loads(line)
        values = tuple((str(k), float(v)) for k, v in raw["w"].items())
        return Sample(int(raw["t"]), str(raw["e"]).lower(), values)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def samples_from(snapshot: Snapshot) -> list[Sample]:
    """One sample per account whose usage reading is real (not stale)."""
    out: list[Sample] = []
    for acct in snapshot.accounts:
        if acct.stale or acct.status != "ok" or not acct.windows or acct.fetched_at is None:
            continue
        values = tuple((w.label, round(w.pct, 1)) for w in acct.windows)
        out.append(Sample(int(acct.fetched_at.timestamp()), acct.email.lower(), values))
    return out


def peak_points(points: tuple[tuple[float, float], ...], buckets: int) -> tuple[tuple[float, float], ...]:
    """Highest value per bucket of the 0..1 time axis, placed at the middle of its bucket."""
    if buckets <= 0:
        return points
    best: dict[int, float] = {}
    for x, value in points:
        index = min(buckets - 1, max(0, int(x * buckets)))
        best[index] = max(value, best.get(index, value))
    return tuple((round((index + 0.5) / buckets, 4), best[index]) for index in sorted(best))


class History:
    """In-memory samples per account, mirrored to an append-only file."""

    def __init__(self, path: Path | None = None, now: datetime | None = None) -> None:
        self.path = path or history_path()
        self._by_email: dict[str, list[Sample]] = {}
        self._load(now or datetime.now())

    def _load(self, now: datetime) -> None:
        cutoff = int((now - timedelta(days=KEEP_DAYS)).timestamp())
        try:
            if self.path.stat().st_size > MAX_FILE_BYTES:
                self.path.unlink()
                return
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        kept = [s for s in (_decode(line) for line in lines) if s is not None and s.t >= cutoff]
        kept.sort(key=lambda s: s.t)
        for sample in kept:
            self._by_email.setdefault(sample.email, []).append(sample)
        if len(kept) < len(lines):
            self._rewrite(kept)

    def _rewrite(self, samples: list[Sample]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text("".join(_encode(s) + "\n" for s in samples), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def add(self, snapshot: Snapshot) -> int:
        """Record new samples (respecting the gap). Returns how many were stored."""
        fresh: list[Sample] = []
        for sample in samples_from(snapshot):
            series = self._by_email.setdefault(sample.email, [])
            if series and sample.t - series[-1].t < SAMPLE_GAP_S:
                continue
            series.append(sample)
            fresh.append(sample)
        if fresh:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.writelines(_encode(s) + "\n" for s in fresh)
            except OSError:
                pass
        return len(fresh)

    def series(self, email: str, label: str, now: datetime,
               days: int = GRAPH_DAYS) -> tuple[tuple[float, float], ...]:
        """((x, pct), ...) with x from 0 (days ago) to 1 (now), for one window label."""
        start = (now - timedelta(days=days)).timestamp()
        span = max(1.0, now.timestamp() - start)
        points = []
        for sample in self._by_email.get(email.lower(), []):
            value = sample.value(label)
            if value is not None and sample.t >= start:
                points.append((round((sample.t - start) / span, 4), value))
        return tuple(points)

    def peaks(self, email: str, label: str, now: datetime, days: int, buckets: int) -> tuple[tuple[float, float], ...]:
        """Like series(), but one point per time bucket holding the highest reading in it.

        A 5-hour limit fills and resets several times a day; its peaks are what is worth seeing.
        """
        return peak_points(self.series(email, label, now, days), buckets)

    def export_csv(self, path: Path) -> int:
        """Write every stored sample as rows of time, account, limit, percent. Returns the row count."""
        rows = 0
        with path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["time_utc", "account", "limit", "percent_used"])
            samples = sorted((s for series in self._by_email.values() for s in series), key=lambda s: (s.t, s.email))
            for sample in samples:
                stamp = datetime.fromtimestamp(sample.t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                for label, value in sample.values:
                    writer.writerow([stamp, sample.email, label, f"{value:g}"])
                    rows += 1
        return rows
