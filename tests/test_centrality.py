"""Network centrality: hand-computed graphs, an independent linear
solve for PageRank, and the guarantee that attaching centrality to
the vulnerability ranking changes nothing about the ranking."""
import numpy as np
import pytest

from shockwave.centrality import (attach_centrality, betweenness,
                                  centrality_table, eigenvector, pagerank)
from shockwave.engine import Network
from shockwave.vulnerability import rank

FIN = dict(revenue=1000e6, cogs=600e6, opex=200e6, da=50e6, interest=40e6,
           cash=100e6, debt=500e6, receivables=120e6, inventory=150e6,
           payables=80e6, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def chain():
    # CUST buys from MID (50% of MID's sales), MID from SMALL (40%).
    W = np.zeros((3, 3)); W[1, 0], W[2, 1] = .5, .4
    return Network(["CUST", "MID", "SMALL"], W, [1.0] * 3)


def test_pagerank_matches_the_direct_linear_solve():
    # Independent check: solve (I - dP) r = (1-d)/n outright and
    # compare with the power iteration, on the chain and on a random
    # substochastic graph.
    rng = np.random.default_rng(6)
    graphs = [chain()]
    W = rng.random((7, 7)) * 0.4
    W = W / np.maximum(W.sum(axis=1, keepdims=True), 1.1)
    graphs.append(Network([f"F{i}" for i in range(7)], W, [1.0] * 7))
    for net in graphs:
        col = net.W.sum(axis=0)
        P = np.where(col > 0, net.W / np.where(col > 0, col, 1.0), 0.0)
        P[:, col == 0] = 1.0 / len(net.ids)
        d, n = 0.85, len(net.ids)
        want = np.linalg.solve(np.eye(n) - d * P, np.full(n, (1 - d) / n))
        got = pagerank(net)
        assert sum(got.values()) == pytest.approx(1.0)
        for i, k in enumerate(net.ids):
            assert got[k] == pytest.approx(want[i], abs=1e-9)


def test_pagerank_flows_down_the_chain():
    pr = pagerank(chain())
    # Rank accumulates downstream: the deepest supplier, bought from by
    # the firm the big customer buys from, ends up with the most.
    assert pr["SMALL"] > pr["MID"] > pr["CUST"]
    with pytest.raises(ValueError):
        pagerank(chain(), damping=1.0)


def test_eigenvector_by_hand():
    # A and B linked only to each other; C isolated.
    W = np.zeros((3, 3)); W[0, 1] = .7
    net = Network(["A", "B", "C"], W, [1.0] * 3)
    ev = eigenvector(net)
    assert ev["A"] == pytest.approx(1.0)
    assert ev["B"] == pytest.approx(1.0)
    assert ev["C"] == 0.0
    empty = Network(["A", "B"], np.zeros((2, 2)), [1.0] * 2)
    assert eigenvector(empty) == {"A": 0.0, "B": 0.0}


def test_betweenness_by_hand():
    bw = betweenness(chain())
    # The only two-hop path, CUST -> MID -> SMALL, passes through MID:
    # 1 of (n-1)(n-2) = 2 ordered pairs.
    assert bw["MID"] == pytest.approx(0.5)
    assert bw["CUST"] == 0.0 and bw["SMALL"] == 0.0
    # Diamond: A -> B, A -> C, B -> D, C -> D.  B and C each sit on
    # half of the A -> D shortest paths: (1/2) / (3 * 2).
    W = np.zeros((4, 4))
    W[1, 0], W[2, 0], W[3, 1], W[3, 2] = .3, .3, .3, .3
    dia = Network(["A", "B", "C", "D"], W, [1.0] * 4)
    bw = betweenness(dia)
    assert bw["B"] == pytest.approx(0.5 / 6)
    assert bw["C"] == pytest.approx(0.5 / 6)
    assert bw["A"] == 0.0 and bw["D"] == 0.0


def test_betweenness_matches_brute_force_on_random_graphs():
    # Independent implementation: enumerate every ordered pair, count
    # shortest paths and the share of them through each firm.
    import itertools
    from collections import defaultdict, deque

    def brute(net):
        n = len(net.ids)
        adj = [[s for s in range(n) if net.W[s, c] > 0] for c in range(n)]
        cb = np.zeros(n)
        for s, t in itertools.permutations(range(n), 2):
            cnt, d, q = defaultdict(int), {s: 0}, deque([s])
            cnt[s] = 1
            while q:
                v = q.popleft()
                for w in adj[v]:
                    if w not in d:
                        d[w] = d[v] + 1
                        q.append(w)
                    if d.get(w) == d[v] + 1:
                        cnt[w] += cnt[v]
            if t not in d:
                continue
            ct = defaultdict(int)
            ct[t] = 1
            for v in sorted(d, key=lambda x: -d[x]):
                for w in adj[v]:
                    if d.get(w) == d[v] + 1:
                        ct[v] += ct[w]
            for v in range(n):
                if v not in (s, t) and v in d and d[v] < d[t]:
                    cb[v] += cnt[v] * ct[v] / cnt[t]
        return cb / ((n - 1) * (n - 2))

    rng = np.random.default_rng(2)
    for _ in range(4):
        W = (rng.random((7, 7)) < 0.35) * rng.random((7, 7)) * 0.3
        np.fill_diagonal(W, 0)
        net = Network([f"F{i}" for i in range(7)], W, [1.0] * 7)
        got = np.array([betweenness(net)[k] for k in net.ids])
        assert got == pytest.approx(brute(net), abs=1e-10)


def test_centrality_table_bounds_on_the_real_network():
    from shockwave.graph import build
    b = build("2026-12-26")
    rows = centrality_table(b["net"])
    assert {r["ticker"] for r in rows} == set(b["net"].ids)
    assert sum(r["pagerank"] for r in rows) == pytest.approx(1.0)
    assert max(r["eigenvector"] for r in rows) == pytest.approx(1.0)
    for r in rows:
        assert 0.0 <= r["pagerank"] <= 1.0
        assert 0.0 <= r["eigenvector"] <= 1.0
        assert 0.0 <= r["betweenness"] <= 1.0


def test_attach_centrality_never_moves_the_ranking():
    from shockwave.graph import build
    b = build("2026-12-26")
    plain = rank(b["net"], b["fins"])
    rich = attach_centrality(b["net"], plain)
    assert len(rich) == len(plain)
    for a, c in zip(plain, rich):
        assert c["ticker"] == a["ticker"]
        assert c["score"] == a["score"]          # composite untouched
        assert c["rank"] == a["rank"]            # order untouched
        assert 0.0 <= c["pagerank"] <= 1.0
        assert 0.0 <= c["betweenness"] <= 1.0
