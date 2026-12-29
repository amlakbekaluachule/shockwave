"""The locked base case.  Every additive module is held to this:
Apple cuts orders 20% on the 2026-12-26 filings snapshot with the
calibrated parameters, and the headline numbers do not move --
five suppliers, $3.026B of revenue, $1.197B of operating profit,
Qualcomm $1.767B.  Asserted to the dollar: any change here is a
change to the published model, not a rounding wobble.
"""
import pytest

from shockwave.advanced import _totals
from shockwave.engine import Params, Shock, run
from shockwave.graph import build

CALIBRATED = Params(theta=0.0471, same_quarter=0.9027)


def base_case():
    b = build("2026-12-26")
    result = run(b["net"], b["fins"], [Shock("AAPL", -0.20)], CALIBRATED)
    return b, result, _totals(result, {"AAPL"})


def test_locked_base_case():
    _, result, totals = base_case()
    assert totals["revenue_change"] == pytest.approx(-3025884085.97, abs=1.0)
    assert totals["ebit_change"] == pytest.approx(-1196622373.93, abs=1.0)
    assert totals["suppliers_hit"] == 5
    assert result["QCOM"]["revenue_change"] == pytest.approx(-1766986452.00,
                                                             abs=1.0)
