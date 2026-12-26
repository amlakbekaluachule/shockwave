"""Download and cache SEC data.

www.sec.gov asks automated tools to say who they are. Set SHOCKWAVE_CONTACT to
your own email address; without it only the data.sec.gov APIs respond.
"""
from __future__ import annotations

import gzip
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

CACHE = Path(os.environ.get("SHOCKWAVE_CACHE", Path(__file__).parent.parent / "cache"))
_last = 0.0


def fetch(url: str, name: str) -> bytes:
    """Return the body of `url`, from cache when we already have it."""
    global _last
    path = CACHE / (name + ".gz")
    if path.exists():
        return gzip.decompress(path.read_bytes())
    contact = os.environ.get("SHOCKWAVE_CONTACT", "")
    headers = {"User-Agent": f"Shockwave research project {contact}".strip(),
               "Accept-Encoding": "gzip"}
    for attempt in range(4):
        time.sleep(max(0.0, 0.2 - (time.time() - _last)))  # 5 a second; the SEC limit is 10
        _last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            break
        except urllib.error.HTTPError as e:
            if e.code in (403, 404) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
        time.sleep(2 ** attempt)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(body))
    tmp.replace(path)
    return body


def submissions(cik: int) -> dict:
    return json.loads(fetch(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", f"sub/{cik}"))


def company_facts(cik: int) -> dict:
    return json.loads(fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", f"facts/{cik}"))


def annual_filings(cik: int) -> list[dict]:
    """Every original 10-K, oldest first, including those on older index pages."""
    sub = submissions(cik)
    pages = [sub["filings"]["recent"]]
    for f in sub["filings"].get("files", []):
        pages.append(json.loads(fetch(f"https://data.sec.gov/submissions/{f['name']}", f"sub/{f['name']}")))
    out = []
    for pg in pages:
        for form, acc, filed, period, doc in zip(pg["form"], pg["accessionNumber"], pg["filingDate"],
                                                 pg["reportDate"], pg["primaryDocument"]):
            if form in ("10-K", "10-K405", "10-KT") and doc:
                out.append(dict(accession=acc, filed=filed, period=period, doc=doc, cik=cik))
    return sorted(out, key=lambda r: r["filed"])


def filing_url(f: dict) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{f['cik']}/{f['accession'].replace('-', '')}/{f['doc']}"


def filing_html(f: dict) -> str:
    return fetch(filing_url(f), f"doc/{f['cik']}/{f['accession']}").decode("utf-8", "replace")
