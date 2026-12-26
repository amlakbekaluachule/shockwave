"""Wordings that once fooled the reader. Each is adapted from a real 10-K."""
import pytest

from shockwave.extract import extract


def shares(html, period="2021-06-30", revenue=None):
    got = extract(f"<html><body>{html}</body></html>", period, "SELF", revenue)["best"]
    return {f.customer: round(f.share, 3) for f in got}


@pytest.mark.parametrize("text, want", [
    ("In 2021, Huawei accounted for 13%, 8% and 11% of our revenue for 2021, 2020 and 2019.", {"HUAWEI": .13}),
    # Grouped by year, not by name: the second figure is Promate's.
    ("Sales to WPG and Promate accounted for 35.4% and 28.7% of our revenue, respectively, for the fiscal year ended June 30, 2021, "
     "35.5% and 29.3% of our revenue, respectively, for the fiscal year ended June 30, 2020.", {"WPG": .354, "PROMATE": .287}),
    # A group's total belongs to nobody in particular.
    ("Five customers, including Hewlett-Packard, accounted for approximately 55% of our net revenue in 2021.", {}),
    ("Sales to Microsoft and Meta Platforms in fiscal 2021 and 2020 collectively represented 39% and 42% of our total revenue, respectively.", {}),
    ("Sales to Meta Platforms represented less than 10% of our revenue in 2021.", {}),
    # An older year's customer is not this year's.
    ("In 2021, Samsung accounted for 28.1% of our revenue; In 2020, SMIC accounted for 12.1% of our revenue.", {"SAMSUNG": .281}),
    # Money owed is not sales.
    ("Apple accounted for 40% of accounts receivable and revenue was flat in 2021.", {}),
])
def test_sentences(text, want):
    assert shares(f"<p>{text}</p>") == want


def test_table_row():
    html = """<p>Customers above 10% of net revenue were:</p><table><tr><td></td><td>2021</td><td>2020</td></tr>
              <tr><td>Applied Materials, Inc.</td><td>17.8%</td><td>19.1%</td></tr></table>"""
    assert shares(html) == {"AMAT": .178}


def test_unmasked_customers_score():
    import json
    from pathlib import Path
    r = json.loads((Path(__file__).parents[1] / "data/unmask_check.json").read_text())
    assert r["right"] / r["checked"] > .9
