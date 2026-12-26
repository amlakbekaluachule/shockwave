"""Find "customer X was Y% of our revenue" in a 10-K.

Three readers, from most to least reliable:
  tagged    machine-readable tags inside the filing (roughly 2019 onward)
  table     a customer table row, e.g.  Apple | 32% | 36% | 34%
  sentence  prose, e.g.  "Huawei accounted for 13%, 8% and 11% of revenue"
Two weaker findings are kept but labelled:
  average   the filing names the 10% customers and lists the percentages, but
            not which belongs to whom, so each gets the average
  floor     the filing only says "more than 10%", so we use 10%
Every finding keeps the words it came from.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from lxml import etree, html

# id: (display name, regex). Ids that are tickers match universe.COMPANIES.
CUSTOMERS = {
    "AAPL": ("Apple", r"Apple(?:,? Inc\.?| Computer)?"),
    "SAMSUNG": ("Samsung", r"Samsung(?: Electronics?)?"),
    "HUAWEI": ("Huawei", r"Huawei|HiSilicon"),
    "HONHAI": ("Foxconn (Hon Hai)", r"Hon ?Hai|Foxconn"),
    "SKHYNIX": ("SK Hynix", r"SK ?[Hh]ynix|Hynix"),
    "MU": ("Micron", r"Micron(?! ?(?:s|line|ics))(?: Technology)?"),
    "INTC": ("Intel", r"Intel(?! ?(?:lectual|ligen))(?: Corporation| Corp)?"),
    "TSMC": ("TSMC", r"TSMC|Taiwan Semiconductor(?: Manufacturing)?"),
    "TOSHIBA": ("Toshiba / Kioxia", r"Toshiba|Kioxia"),
    "GF": ("GlobalFoundries", r"GLOBALFOUNDRIES|Global ?Foundries"),
    "UMC": ("UMC", r"United Microelectronics|UMC"),
    "SMIC": ("SMIC", r"Semiconductor Manufacturing International|SMIC"),
    "YMTC": ("YMTC", r"Yangtze Memory|YMTC"),
    "HUAHONG": ("Hua Hong", r"Hua ?[Hh]ong|Huali"),
    "LRCX": ("Lam Research", r"Lam(?: Research)?(?= |,|\.|\)|\||’|')"),
    "AMAT": ("Applied Materials", r"Applied Materials?"),
    "ASML": ("ASML", r"ASML"), "TEL": ("Tokyo Electron", r"Tokyo Electron"),
    "KLAC": ("KLA", r"KLA(?:-Tencor)?"), "TER": ("Teradyne", r"Teradyne"),
    "ZTE": ("ZTE", r"ZTE"), "ADVA": ("ADVA", r"ADVA"), "CORIANT": ("Coriant", r"Coriant"),
    "CSCO": ("Cisco", r"Cisco"), "CIEN": ("Ciena", r"Ciena"), "INFN": ("Infinera", r"Infinera"),
    "NOKIA": ("Nokia / Alcatel-Lucent", r"Nokia|Alcatel|ALU"), "ERIC": ("Ericsson", r"Ericsson"),
    "FUJITSU": ("Fujitsu", r"Fujitsu"), "GOOGL": ("Google", r"Google|Alphabet"),
    "MSFT": ("Microsoft", r"Microsoft"), "AMZN": ("Amazon", r"Amazon"),
    "META": ("Meta (Facebook)", r"Facebook|Meta Platforms"), "ORCL": ("Oracle", r"Oracle"),
    "HPE": ("Hewlett Packard Enterprise", r"Hewlett[ -]Packard Enterprise|HPE"),
    "HPQ": ("HP Inc.", r"Hewlett[ -]Packard(?! Enterprise)|HP ?Inc|HP"),
    "DELL": ("Dell", r"Dell"), "LENOVO": ("Lenovo", r"Lenovo"),
    "STX": ("Seagate", r"Seagate"), "WDC": ("Western Digital", r"Western Digital|SanDisk"),
    "LG": ("LG", r"LG (?:Electronics|Display|Innotek)|LGE?(?= |,)"), "SONY": ("Sony", r"Sony"),
    "MOT": ("Motorola", r"Motorola"), "RIMM": ("BlackBerry", r"Research [Ii]n Motion|BlackBerry|RIM(?=,|\))"),
    "QCOM": ("Qualcomm", r"Qualcomm|QUALCOMM"), "AVGO": ("Broadcom", r"Broadcom|Avago"),
    "NVDA": ("Nvidia", r"NVIDIA|Nvidia"), "AMD": ("AMD", r"Advanced Micro Devices|AMD"),
    "TXN": ("Texas Instruments", r"Texas Instruments"), "LITE": ("Lumentum", r"Lumentum"),
    "MRVL": ("Marvell", r"Marvell"), "NXPI": ("NXP", r"NXP|Freescale"),
    "STM": ("STMicroelectronics", r"STMicro\w*"), "ANET": ("Arista", r"Arista"),
    "COHR": ("Coherent (II-VI)", r"II-VI|Coherent Corp"), "FN": ("Fabrinet", r"Fabrinet"),
    "JBL": ("Jabil", r"Jabil"), "FLEX": ("Flex", r"Flextronics|Flex Ltd"), "SANM": ("Sanmina", r"Sanmina"),
    "BOSCH": ("Bosch", r"Bosch"), "NINTENDO": ("Nintendo", r"Nintendo"),
    "GOPRO": ("GoPro", r"GoPro"), "XIAOMI": ("Xiaomi", r"Xiaomi"), "OPPO": ("Oppo", r"OPPO|Oppo"),
    "VIVO": ("Vivo", r"\bVivo|\bvivo"), "ASE": ("ASE", r"ASE(?= |,)|Advanced Semiconductor Engineering"),
    "DIGITALOCEAN": ("Digicomm", r"Digicomm"), "KINGSTON": ("Kingston", r"Kingston"), "HTC": ("HTC", r"HTC"), "BBK": ("BBK", r"BBK"),
    "TECHNICOLOR": ("Technicolor / Vantiva", r"Technicolor|Vantiva"), "ARRIS": ("Arris / CommScope", r"ARRIS|Arris|CommScope"),
    "TESLA": ("Tesla", r"Tesla"), "QUANTA": ("Quanta", r"Quanta(?! )|Quanta Computer"), "WISTRON": ("Wistron", r"Wistron"),
    "COMCAST": ("Comcast", r"Comcast"), "CHICONY": ("Chicony", r"Chicony"), "ASMI": ("ASM International", r"ASM International"),
    "ATT": ("AT&T", r"AT&T"), "VZ": ("Verizon", r"Verizon"),
    # Distributors: they resell, so a cut here says little about end demand.
    "AVT": ("Avnet", r"Avnet"), "ARW": ("Arrow", r"Arrow(?: Electronics)?"),
    "WPG": ("WPG", r"WPG|World Peace"), "FUTURE": ("Future Electronics", r"Future Electronics"),
    "MACNICA": ("Macnica", r"Macnica"), "WTMEC": ("WT Micro (Wintech)", r"WT Micro\w*|Wintech|WT(?= )"),
    "CHANGNAM": ("Changnam I.N.T.", r"Changnam"), "PROMATE": ("Promate", r"Promate"),
    "EDOM": ("Edom", r"Edom|EDOM"), "INGRAM": ("Ingram Micro", r"Ingram"), "SYNNEX": ("TD Synnex", r"S[Yy][Nn]{2}[Ee][Xx]|Tech Data"),
    "NUHORIZ": ("Nu Horizons", r"Nu Horizons"),
}
CUSTOMERS["DIGICOMM"] = CUSTOMERS.pop("DIGITALOCEAN")
DISTRIBUTORS = {"AVT", "ARW", "WPG", "FUTURE", "MACNICA", "WTMEC", "CHANGNAM", "PROMATE", "EDOM",
                "INGRAM", "SYNNEX", "NUHORIZ", "DIGICOMM"}
NAME = re.compile("|".join(f"(?P<{k}>(?<![A-Za-z])(?:{rx})(?![A-Za-z]))" for k, (_, rx) in CUSTOMERS.items()))
PCT = r"(\d{1,2}(?:\.\d+)?)\s*(?:\|\s*)?%"
RANK = {"tagged": 0, "table": 1, "sentence": 2, "average": 3, "floor": 4}


@dataclass
class Finding:
    customer: str      # id from CUSTOMERS, or "anon:<label>"
    share: float
    low: float
    high: float
    method: str
    quote: str


def to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<ix:header>.*?</ix:header>", "", raw)
    raw = re.sub(r"^\s*<\?xml[^>]*>", "", raw)
    doc = html.fromstring(raw)
    for cell in doc.iter("td", "th"):
        inner = [d for d in cell.iterdescendants() if isinstance(d.tag, str)]
        if any(d.tag == "table" for d in inner):
            continue                       # a layout cell holding a real table
        cell.text = re.sub(r"\s+", " ", cell.text or "")
        for d in inner:
            d.text, d.tail = re.sub(r"\s+", " ", d.text or ""), re.sub(r"\s+", " ", d.tail or "")
            d.set("incell", "1")
    for e in doc.iter("p", "div", "tr", "br", "table", "li", "h1", "h2", "h3"):
        e.tail = (" " if e.get("incell") else "\n") + (e.tail or "")
    for e in doc.iter("td", "th"):
        e.tail = " | " + re.sub(r"\s+", " ", e.tail or "")
    text = re.sub(r"[ \t\xa0\u200b]+", " ", doc.text_content())
    text = re.sub(r"(?i)(?<=\d) percent\b", "%", re.sub(r"(?i)\bten percent\b", "10%", text))
    text = re.sub(r"(?:\| ?)+", "| ", text)
    text = re.sub(r"\s*\n[\s|]*", "\n", text)
    # Some filings break lines mid-sentence; rejoin those but leave tables alone.
    return re.sub(r"(?m)(?<=[a-z0-9,%)”’])\n(?=[a-z(\d][^|\n]*$)", " ", text)


BUCKET = re.compile(r"(?i)\btotal\b|products?$|^company$|distributors$|customers$|number$|group of|percent|^direct|^customer$|"
                    r"^(?:major|significant|largest|other) customers?$|and [A-Z]|\btop\b|^(?:two|three|four|five|six|ten)\b")


def _tagged(raw: str, period: str) -> tuple[list[Finding], dict]:
    """Read ConcentrationRiskPercentage tags dimensioned by customer and revenue."""
    if "ConcentrationRiskPercentage" not in raw or "<ix:header" not in raw.lower():
        return [], {}
    root = etree.fromstring(raw.encode(), etree.XMLParser(recover=True, huge_tree=True))
    if root is None:
        return [], {}
    ns = {"x": "http://www.xbrl.org/2003/instance", "d": "http://xbrl.org/2006/xbrldi"}
    ctx = {}
    for c in root.iterfind(".//x:context", ns):
        dims = {m.get("dimension").split(":")[1]: m.text.strip().split(":")[1]
                for m in c.iterfind(".//d:explicitMember", ns) if m.text and ":" in m.text}
        end, start = c.findtext(".//x:endDate", None, ns), c.findtext(".//x:startDate", None, ns)
        ctx[c.get("id")] = (dims, start, end)
    out = {}
    for e in root.iter("{*}nonFraction"):
        if not (e.get("name") or "").split(":")[-1].startswith("ConcentrationRiskPercentage"):
            continue
        dims, start, end = ctx.get(e.get("contextRef"), ({}, None, None))
        cust, bench = dims.get("MajorCustomersAxis"), dims.get("ConcentrationRiskByBenchmarkAxis", "")
        if not cust or not start or int(end[:4]) * 12 + int(end[5:7]) - int(start[:4]) * 12 - int(start[5:7]) < 10:
            continue
        if not re.search(r"Revenue|Sales", bench) or re.search("Segment", bench):
            continue
        try:
            v = float("".join(e.itertext()).replace(",", "")) * 10 ** int(e.get("scale") or 0)
        except ValueError:
            continue
        label = re.sub(r"Member$", "", cust)
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label)
        m = NAME.search(words) or NAME.search(label)
        if not m and BUCKET.search(words):
            continue
        if 0.01 <= v <= 1:
            who = m.lastgroup if m else "anon:" + words
            key = (who, end[:7])
            # Extra dimensions mean a slice (one segment, one region): keep the plainest.
            if key not in out or len(dims) < out[key][0]:
                out[key] = (len(dims), Finding(who, v, v, v, "tagged", f"XBRL tag {cust}: {v:.1%} of revenue"))
    now = [f for (_, e), (_, f) in out.items() if e == period[:7]]
    past = {}
    for (who, e), (_, f) in out.items():
        if who.startswith("anon:") and e < period[:7]:
            past.setdefault(who, {})[e] = f.share
    return now, past


def _names(s: str) -> list[tuple[str, int, int]]:
    seen, out = set(), []
    for m in NAME.finditer(s):
        if m.lastgroup not in seen:
            seen.add(m.lastgroup)
            out.append((m.lastgroup, m.start(), m.end()))
    return out


def _row_name(line: str):
    """The customer at the start of a table row; copes with ALL-CAPS names."""
    line = line.lstrip("“\" *")
    m = NAME.match(line)
    if not m:
        cell = line.split("|")[0]
        if cell.isupper():
            m = NAME.match(cell.title() + "|")
    return m


def _tables(text: str, year: int) -> list[Finding]:
    out, lines, pos = [], text.split("\n"), 0
    for i, ln in enumerate(lines):
        m = _row_name(ln)
        if not m or len(ln) > 160 or "|" not in ln:
            continue
        vals = re.findall(r"\|\s*([*^†‡#]+|\d{1,2}(?:\.\d+)?|[—–-])\s*(?=\||%|$)", ln.replace("%", "|").replace("||", "|"))
        if not vals:
            continue
        before = "\n".join(lines[max(0, i - 14):i])
        head = before[-900:]
        topic = [(t.start(), t.group().lower()) for t in re.finditer(r"(?i)receivable|revenue|net sales|total sales|purchases|of sales|% of sales|supplier|vendor", head)]
        if not topic or "%" not in head + ln + "\n".join(lines[i:i + 6]) and "percent" not in head.lower():
            continue
        if re.search("receivable|purchases|supplier|vendor", topic[-1][1]) or "customer" not in head.lower():
            continue
        if re.search(r"(?i)\$\s*\|?\s*\d", ln):
            continue
        yrs = [int(y) for y in re.findall(r"\b(20[012]\d)\b", " ".join(l for l in lines[max(0, i - 8):i] if len(l) < 200))]
        col = 0
        if len(yrs) >= 2 and len(vals) >= 2 and yrs[-1] > yrs[-2]:  # oldest year first
            col = min(len(vals), len(yrs)) - 1
        v = vals[col]
        if v.replace(".", "").isdigit() and 1 <= float(v) < 95:
            s = float(v) / 100
            out.append(Finding(m.lastgroup, s, s, s, "table", ln.strip(" |")[:200]))
    return out


REV = re.compile(r"(?i)revenue|net sales|total sales|of (?:our |the company[’']s )?sales|billings")
NOTREV = re.compile(r"(?i)receivable|purchases from|segment|backlog|supplied|suppliers? |vendor|manufactured by|wafers? from|outstanding shares|common stock")
FLOOR = r"(?i)(?:more than|greater than|over|at least|in excess of|exceed\w*|10% or (?:more|greater)|equal to or greater than|or more)"


def _sentences(text: str, year: int) -> list[Finding]:
    out = []
    flat = re.sub(r"\b(Inc|Corp|Co|Ltd|L\.P|U\.S|N\.V|No)\.(?=[,;)]| [a-z(“&])", r"\1", text)
    for s in re.split(r"(?<=\.)\s+(?=[A-Z])|(?<=;)\s+(?=In 20\d\d)|\n", flat):
        if len(s) > 1500 or not REV.search(s) or NOTREV.search(s):
            continue
        names = _names(s)
        if not names:
            continue
        verb = re.search(r"(?i)\b(account(?:ed|ing|s)? for|represent(?:ed|ing|s)?|comprised|constituted|contributed|(?:was|were)(?= (?:approximately )?\d))\b", s)
        if not verb:
            continue
        # A sentence about an earlier year only is not this year's number.
        yrs = [int(y) for y in re.findall(r"\b(20[012]\d)\b", s)]
        if yrs and max(yrs) < year:
            continue
        q = s.strip()[:500]
        pcts = [(float(p.group(1)) / 100, p.start()) for p in re.finditer(PCT, s)]
        # Clause form: "A accounted for 15%, 26% and 22% and B accounted for 30% ..."
        clauses = list(re.finditer(r"(?i)\b(?:account(?:ed|ing)? for|represent(?:ed|ing)?|comprised|constituted|contributed)\b", s))
        for ci, c in enumerate(clauses):
            lo = clauses[ci - 1].end() if ci else 0
            hi = clauses[ci + 1].start() if ci + 1 < len(clauses) else len(s)
            subj, obj = s[lo:c.start()], s[c.end():hi]
            who = _names(subj)
            if ci:  # drop names and numbers belonging to the previous clause
                last = max([m.end() for m in re.finditer(PCT, subj)] or [0])
                who = [w for w in who if w[1] >= last]
            if not who:
                continue
            if len(who) > 1 and re.search(r"(?i)(?:collectively|together|combined|in (?:the )?aggregate),?\s*$", subj):
                continue
            if re.search(r"(?i)customers,? including", subj) or re.match(r"(?i)[^%]{0,40}less than \d+%", obj):
                continue               # a group's share, or "too small to say"
            hits = list(re.finditer(PCT, obj))
            nums = [float(h.group(1)) / 100 for h in hits]
            # "A and B: 40% and 25% for 2022, 35% and 29% for 2021" groups by year;
            # "A and B: 40%, 35% and 25%, 29% for 2022 and 2021" groups by name.
            by_year = len(nums) > len(who) and re.search(r"\b20\d\d\b", obj[hits[len(who) - 1].end():hits[len(who)].start()])
            nyears = len(set(yrs)) or 1
            if not nums:
                continue
            if re.search(r"(?i)(?:together|collectively|combined|aggregate|total of|as a group|largest customers|top \w+ customers)", subj + obj[:60]) and len(who) > 1 \
                    and not (re.search("(?i)respectively", s) and len(nums) >= len(who)):
                continue
            isfloor = nums[0] == .10 and re.search(FLOOR, obj[:60]) is not None
            if isfloor:
                out += [Finding(w[0], .10, .10, .20, "floor", q) for w in who]
            elif len(who) == 1:
                out.append(Finding(who[0][0], nums[0], nums[0], nums[0], "sentence", q))
            elif by_year and re.search("(?i)respectively", s):
                out += [Finding(w[0], nums[j], nums[j], nums[j], "sentence", q) for j, w in enumerate(who)]
            elif len(nums) == len(who) * nyears and re.search("(?i)respectively", s):
                out += [Finding(w[0], nums[j * nyears], nums[j * nyears], nums[j * nyears], "sentence", q) for j, w in enumerate(who)]
            elif len(nums) >= len(who) and nyears == 1 and re.search("(?i)respectively", s):
                out += [Finding(w[0], nums[j], nums[j], nums[j], "sentence", q) for j, w in enumerate(who)]
        # "Sales to Kingston, as a percentage of net sales, were 10% for 2018 and 2017"
        for n, a, b in names:
            m = re.match(r"[^%]{0,120}?percentage of [^%]{0,40}(?:sales|revenues?),? (?:was|were) (?:approximately )?" + PCT + r"[^.;]{0,60}?\b(20\d\d)?", s[b:])
            if m and re.search(r"(?i)(?:sales|revenue) (?:to|from) (?:\w+ )?$", s[:a]) and (not m.group(2) or int(m.group(2)) == year):
                v = float(m.group(1)) / 100
                out.append(Finding(n, v, v, v, "sentence", q))
        # Parenthetical form: "Apple (32%), Huawei (13%)"
        for n, a, b in names:
            m = re.match(r"[^%()]{0,25}\((?:approximately |at )?" + PCT + r"\)?", s[b:])
            if m and .01 <= float(m.group(1)) / 100 < .95:
                v = float(m.group(1)) / 100
                out.append(Finding(n, v, v, v, "sentence", q))
        # "Customers accounting for more than 10% included A; B; and C"
        if re.search(r"(?i)10%|ten percent", s) and re.search(r"(?i)\b(?:includ|were|was|are)", s) and re.search(FLOOR, s) and re.search("(?i)customers?", s) \
                and not re.search(r"(?i)\bno (?:other |single |one )?(?:customer|end)", s) and all(p[0] == .10 for p in pcts):
            start = re.search(r"(?i)includ\w*|were|was|are\b", s)
            hits = [n for n in names if n[1] > start.end()] or names
            out += [Finding(n[0], .10, .10, .20, "floor", q) for n in hits]
    return [f for f in out if .01 <= f.share < .95]


WORDNUM = dict(one=1, two=2, three=3, four=4, five=5, six=6)
COUNT = r"(?i)\b(one|two|three|four|five|six) (?:[\w-]+ ){0,3}customers?\b"
GROUP = r"(?i)aggregate|collectively|combined|together|as a group|top \w+ customers|in total"


def _unassigned(text: str, year: int) -> tuple[list[float], tuple[int, float] | None]:
    """Percentages given without names.

    Returns ([.15, .14, .14, .14], None) for "four customers accounted for 15%,
    14%, 14% and 14%", or ([], (2, .82)) for "our top two customers, as a group,
    accounted for 82%".
    """
    total = None
    for s in re.split(r"(?<=\.)\s+(?=[A-Z])|\n", text):
        m = re.search(COUNT + r"[^%]{0,160}?(?:account(?:ed|ing) for|represent(?:ed|ing)|comprised)(.*)", s)
        if not m or not REV.search(s) or NOTREV.search(s) or "%" not in s:
            continue
        yrs = [int(y) for y in re.findall(r"\b(20[012]\d)\b", s)]
        nums = [float(x) / 100 for x in re.findall(PCT, m.group(2))]
        k = WORDNUM[m.group(1).lower()]
        if not nums or (yrs and max(yrs) < year):
            continue
        if re.search(GROUP, s):
            if k > 1 and total is None and nums[0] >= .1 * k:
                total = (k, nums[0])
        elif len(nums) >= k and min(nums[:k]) >= .05:
            return nums[:k], None
    return [], total


def _dollars(text: str, revenue: float | None) -> list[Finding]:
    """A customer table in dollars, e.g.  Lam Research | $ | 616,391 | ..."""
    if not revenue:
        return []
    out, lines = [], text.split("\n")
    for i, ln in enumerate(lines):
        m = _row_name(ln)
        if not m or len(ln) > 160 or "|" not in ln or re.search(r"[%*^†‡#]", ln):
            continue
        head = "\n".join(lines[max(0, i - 8):i])[-700:]
        if not re.search(r"(?i)customer", head) or not re.search(r"(?i)10(?:\.0)?%|(?:major|significant|largest) customers", head) or not REV.search(head) \
                or re.search(r"(?i)receivable|purchases", head[-350:]):
            continue
        v = re.search(r"\|\s*\$?\s*\|?\s*(\d{1,3}(?:,\d{3})+|\d+\.\d)\b", ln)
        if v:
            x = float(v.group(1).replace(",", ""))
            for unit in (1e3, 1e6, 1.0):
                sh = x * unit / revenue
                if .03 <= sh < .95:
                    out.append(Finding(m.lastgroup, sh, sh, sh, "table",
                                       ln.strip(" |")[:200] + f"  (divided by revenue of ${revenue / 1e6:,.0f}M)"))
                    break
    return out


def _drop_twins(best: dict[str, Finding]) -> dict[str, str]:
    """Filings often tag "Customer A" and name the same customer in the text.

    When one named and one unnamed customer share exactly the same percentage,
    they are the same company. Returns {anonymous label: customer id}.
    """
    same = {}
    for k in [k for k in best if k.startswith("anon:")]:
        hits = [n for n, f in best.items() if not n.startswith("anon:") and f.method in ("tagged", "table", "sentence")
                and abs(f.share - best[k].share) < 6e-4]
        if len(hits) == 1:
            same[k] = hits[0]
    for k in same:
        del best[k]
    return same


def extract(raw: str, period: str, own_id: str, revenue: float | None = None) -> dict:
    """Return the chosen findings, every finding, and clues for unmasking.

    `past` maps each unnamed customer to its share in earlier years, as printed
    in this filing. build.py matches those against earlier filings that did
    name the customer.
    """
    year = int(period[:4]) - (int(period[5:7]) <= 1)  # a January year-end belongs to the prior year
    text = to_text(raw)
    tagged, past = _tagged(raw, period)
    found = tagged + _tables(text, year) + _dollars(text, revenue) + _sentences(text, year)
    found = [f for f in found if f.customer != own_id]
    best: dict[str, Finding] = {}
    for f in found:
        if f.customer not in best or RANK[f.method] < RANK[best[f.customer].method]:
            best[f.customer] = f
    same = _drop_twins(best)
    floors = [f for f in best.values() if f.method == "floor"]
    firm = [f for k, f in best.items() if f.method != "floor" and not k.startswith("anon:")]
    if floors and not firm:
        loose, total = _unassigned(text, year)
        anon = [f.share for k, f in best.items() if k.startswith("anon:")]
        n = len(floors)
        nums = anon if len(anon) == n else loose if len(loose) == n else []
        if nums or (total and total[0] == n):
            avg = sum(nums) / n if nums else total[1] / n
            lo, hi = (min(nums), max(nums)) if nums else (.10, total[1] - .10 * (n - 1))
            for f in floors:
                best[f.customer] = Finding(f.customer, avg, lo, hi, "sentence" if n == 1 and nums and nums != [.10] else "floor" if nums == [.10] else "average", f.quote)
            for k in [k for k in best if k.startswith("anon:")]:
                del best[k]
    return {"best": list(best.values()), "all": found, "past": past, "same": same}


def as_dict(f: Finding) -> dict:
    return asdict(f)
