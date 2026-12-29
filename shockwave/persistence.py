"""Named scenarios: save to JSON, load back, diff two runs.

A scenario is the full input to one engine run -- the shocks, the
engine parameters and the horizon -- under a name.  Saving it makes an
analysis reproducible and reviewable: the file is plain JSON, small
enough to read in a pull request, and loading it re-runs exactly the
scenario it describes (the round-trip tests hold save -> load -> run
to bit-for-bit the same result as running the spec directly).

:func:`diff_results` compares two runs firm by firm: for every firm
in either result, the change in revenue, operating profit and cash
between the two scenarios, sorted by the size of the revenue swing.
It is the answer to the question committees actually ask -- "we
already saw the 20% case; what does 30% add?" -- stated per firm
rather than as two totals to eyeball side by side.

What a scenario file is *not*: it carries no network and no financials.
Those come from the filings snapshot the engine is built from, so the
same file run against a newer snapshot can legitimately give a
different answer; the ``asof`` the file was written against is stored
in it for exactly that reason, as provenance, not as an input.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .engine import Network, Params, Shock, run

FORMAT = "shockwave-scenario/1"
_FIELDS = ("revenue_change", "ebit_change", "cash_change")


@dataclass
class Scenario:
    """One named, saveable engine scenario."""
    name: str
    shocks: list[Shock]
    params: Params = field(default_factory=Params)
    horizon: int = 4
    asof: str | None = None

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "name": self.name,
            "asof": self.asof,
            "horizon": self.horizon,
            "params": {"theta": self.params.theta,
                       "same_quarter": self.params.same_quarter,
                       "quarters": self.params.quarters,
                       "propagate": self.params.propagate},
            "shocks": [{"company": s.company, "size": s.size,
                        "kind": s.kind, "quarters": s.quarters}
                       for s in self.shocks],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Scenario":
        if not isinstance(d, dict) or "shocks" not in d or "name" not in d:
            raise ValueError("not a scenario file: needs 'name' and 'shocks'")
        if d.get("format", FORMAT) != FORMAT:
            raise ValueError(f"unknown scenario format {d.get('format')!r}")
        shocks = []
        for raw in d["shocks"]:
            size = float(raw["size"])
            if not -1.0 <= size <= 1.0:
                raise ValueError(
                    f"shock size {size} for {raw.get('company')!r} "
                    "lies outside [-1, 1]")
            kind = raw.get("kind", "orders")
            if kind not in ("orders", "demand"):
                raise ValueError(f"unknown shock kind {kind!r}")
            shocks.append(Shock(str(raw["company"]), size, kind,
                                int(raw.get("quarters", 4))))
        if not shocks:
            raise ValueError("a scenario needs at least one shock")
        p = d.get("params", {})
        params = Params(theta=float(p.get("theta", Params().theta)),
                        same_quarter=float(p.get("same_quarter",
                                                 Params().same_quarter)),
                        quarters=int(p.get("quarters", Params().quarters)),
                        propagate=bool(p.get("propagate", True)))
        horizon = int(d.get("horizon", 4))
        if horizon < 1:
            raise ValueError(
                f"scenario horizon must be at least 1 quarter, got {horizon}")
        return cls(name=str(d["name"]), shocks=shocks, params=params,
                   horizon=horizon, asof=d.get("asof"))


def save_scenario(scenario: Scenario, path: str | Path) -> Path:
    """Write ``scenario`` as JSON; returns the path written."""
    path = Path(path)
    path.write_text(json.dumps(scenario.to_dict(), indent=2) + "\n")
    return path


def load_scenario(path: str | Path) -> Scenario:
    """Read a scenario written by :func:`save_scenario`."""
    return Scenario.from_dict(json.loads(Path(path).read_text()))


def run_scenario(net: Network, fins: dict[str, dict],
                 scenario: Scenario) -> dict[str, dict]:
    """Run a scenario, naming the firm if a shock names an unknown one."""
    for s in scenario.shocks:
        if s.company not in net.index:
            raise ValueError(
                f"scenario {scenario.name!r} shocks {s.company!r}, "
                "which is not in this network snapshot")
    return run(net, fins, scenario.shocks, scenario.params, scenario.horizon)


def diff_results(a: dict[str, dict], b: dict[str, dict]) -> list[dict]:
    """Firm-by-firm deltas of run ``b`` relative to run ``a``.

    One row per firm in either result (a firm missing on one side
    counts as zeroes there), sorted by the absolute revenue delta.
    ``delta`` values are b - a: a more negative revenue delta means
    the second scenario hurts that firm more.
    """
    zero = dict.fromkeys(_FIELDS, 0.0)
    rows = []
    for k in sorted(set(a) | set(b)):
        ra, rb = {**zero, **a.get(k, {})}, {**zero, **b.get(k, {})}
        row = {"ticker": k}
        for f in _FIELDS:
            row[f] = rb[f]
            row[f"delta_{f}"] = rb[f] - ra[f]
        rows.append(row)
    rows.sort(key=lambda r: (-abs(r["delta_revenue_change"]), r["ticker"]))
    return rows


def diff_scenarios(net: Network, fins: dict[str, dict],
                   a: Scenario, b: Scenario) -> dict:
    """Run two scenarios and diff them, with totals."""
    rows = diff_results(run_scenario(net, fins, a), run_scenario(net, fins, b))
    totals = {f: sum(r[f"delta_{f}"] for r in rows) for f in _FIELDS}
    return {"a": a.name, "b": b.name, "firms": rows, "totals": totals}
