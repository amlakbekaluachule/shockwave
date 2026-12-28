"""Network centrality on the supply graph.

The vulnerability score (``vulnerability.py``) reads each firm's own
row of the share matrix ``W`` -- how concentrated *its* sales are.
Centrality reads the whole graph at once: where a firm *sits* in the
web, which no row-wise statistic can see.  Three standard measures,
each computed from the same filings matrix the engine uses, each in
[0, 1] as reported by :func:`centrality_table`:

* **PageRank** (damping 0.85).  Follow the money: from a customer,
  walk to one of its suppliers with probability proportional to the
  share of that supplier's revenue the customer represents, then keep
  walking.  A firm scores highly when firms that themselves attract a
  large share of the network's spending buy from it -- it is a
  supplier to the well-connected.  Columns of ``W`` are normalised to
  make the walk a proper transition matrix; a firm that buys from no
  named supplier (a dangling node) redistributes its rank uniformly,
  the standard fix.  Computed by power iteration and checked against
  the direct linear solve in the tests.

* **Eigenvector centrality.**  The principal eigenvector of the
  symmetrised graph ``W + W^T`` (an edge between two firms weighted
  by the named share in whichever direction it runs), scaled so the
  largest value is 1.  Where PageRank follows the direction of
  spending, this one is deliberately direction-blind: it measures
  embeddedness in the dense core of the web, whichever way the money
  flows.

* **Betweenness centrality.**  Brandes' algorithm on the unweighted
  directed graph of named links, edges pointing the way shocks travel
  (customer -> supplier).  A firm's score is the share of shortest
  shock paths between other firms that pass through it, normalised by
  ``(n - 1)(n - 2)``.  High-betweenness firms are conduits: not
  necessarily fragile themselves, but the route by which one
  customer's decision reaches firms it never names.

These are *additional signals*, reported alongside the vulnerability
score by :func:`attach_centrality`.  They do not enter the composite:
the published ranking's methodology -- four documented components,
weights in the open -- is unchanged, and the tests hold the composite
and the ranks to exactly what ``vulnerability.rank`` produces alone.
Centrality answers "who is connected", the composite answers "who is
fragile"; a firm that is both is the one to look at first, which is a
judgement for the reader, not a number this module invents.
"""
from __future__ import annotations

from collections import deque

import numpy as np

from .engine import Network

PAGERANK_DAMPING = 0.85


def _transition(net: Network) -> np.ndarray:
    """Column-stochastic walk matrix over firms, money-flow direction.

    ``P[s, c]`` is the probability that a walk at customer ``c`` steps
    to supplier ``s``: proportional to ``W[s, c]``.  A column that sums
    to zero (the firm buys from no named supplier) becomes uniform.
    """
    W = net.W
    n = len(net.ids)
    col = W.sum(axis=0)
    P = np.where(col > 0, W / np.where(col > 0, col, 1.0), 0.0)
    P[:, col == 0] = 1.0 / n
    return P


def pagerank(net: Network, damping: float = PAGERANK_DAMPING,
             tol: float = 1e-13, max_iter: int = 10_000) -> dict[str, float]:
    """PageRank of every firm on the spending-flow graph, summing to 1."""
    if not 0.0 <= damping < 1.0:
        raise ValueError("damping must lie in [0, 1)")
    n = len(net.ids)
    P = _transition(net)
    r = np.full(n, 1.0 / n)
    teleport = (1.0 - damping) / n
    for _ in range(max_iter):
        new = teleport + damping * (P @ r)
        if np.abs(new - r).max() < tol:
            r = new
            break
        r = new
    else:
        raise RuntimeError("PageRank power iteration did not converge")
    return {k: float(r[i]) for i, k in enumerate(net.ids)}


def eigenvector(net: Network, tol: float = 1e-13,
                max_iter: int = 10_000) -> dict[str, float]:
    """Eigenvector centrality on ``W + W^T``, largest value scaled to 1.

    A firm in a component of the graph that carries no links at all
    scores 0.  If the graph has no links whatsoever every score is 0.
    """
    A = net.W + net.W.T
    n = len(net.ids)
    if not A.any():
        return {k: 0.0 for k in net.ids}
    v = np.full(n, 1.0 / np.sqrt(n))
    for _ in range(max_iter):
        new = A @ v
        norm = np.linalg.norm(new)
        if norm == 0.0:
            return {k: 0.0 for k in net.ids}
        new = new / norm
        if np.abs(new - v).max() < tol:
            v = new
            break
        v = new
    else:
        raise RuntimeError("eigenvector power iteration did not converge")
    v = np.abs(v)
    top = v.max()
    return {k: float(v[i] / top) if top else 0.0 for i, k in enumerate(net.ids)}


def betweenness(net: Network) -> dict[str, float]:
    """Brandes betweenness on the directed named-link graph.

    Edges point customer -> supplier (the direction a shock travels).
    Unweighted: a named link either exists or it does not -- the
    filings do not support shortest paths in share-weighted distance,
    and pretending otherwise would invent precision.  Normalised by
    ``(n - 1)(n - 2)``, the directed-graph convention, so scores lie
    in [0, 1].
    """
    n = len(net.ids)
    # Adjacency in shock direction: customer c -> supplier s iff W[s, c] > 0.
    adj: list[list[int]] = [[] for _ in range(n)]
    for c in range(n):
        adj[c] = [s for s in range(n) if net.W[s, c] > 0]
    cb = np.zeros(n)
    for src in range(n):
        # Brandes: BFS from src, then accumulate dependencies back.
        stack: list[int] = []
        pred: list[list[int]] = [[] for _ in range(n)]
        sigma = np.zeros(n)
        sigma[src] = 1.0
        dist = np.full(n, -1)
        dist[src] = 0
        queue = deque([src])
        while queue:
            v = queue.popleft()
            stack.append(v)
            for w in adj[v]:
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)
        delta = np.zeros(n)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                delta[v] += (sigma[v] / sigma[w]) * (1.0 + delta[w])
            if w != src:
                cb[w] += delta[w]
    if n > 2:
        cb = cb / ((n - 1) * (n - 2))
    return {k: float(cb[i]) for i, k in enumerate(net.ids)}


def centrality_table(net: Network) -> list[dict]:
    """All three measures for every firm, sorted by PageRank."""
    pr, ev, bw = pagerank(net), eigenvector(net), betweenness(net)
    rows = [{"ticker": k, "pagerank": pr[k], "eigenvector": ev[k],
             "betweenness": bw[k]} for k in net.ids]
    rows.sort(key=lambda r: (-r["pagerank"], r["ticker"]))
    return rows


def attach_centrality(net: Network, rows: list[dict]) -> list[dict]:
    """Copy vulnerability ``rows`` with centrality added as extra signals.

    The composite ``score`` and ``rank`` are copied through untouched:
    centrality is reported, never blended in.  The tests pin that.
    """
    table = {r["ticker"]: r for r in centrality_table(net)}
    out = []
    for r in rows:
        c = table.get(r["ticker"])
        out.append({**r,
                    "pagerank": c["pagerank"] if c else 0.0,
                    "eigenvector_centrality": c["eigenvector"] if c else 0.0,
                    "betweenness": c["betweenness"] if c else 0.0})
    return out
