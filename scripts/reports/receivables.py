"""Fallback for the existing five-chip DSO chart using full consolidated 10-Q/10-Ks."""
import datetime as dt
import math

from .archive import archived_facts, public_index
from .common import require, serial
from .edgar import INDEX, issuer_index
from .xbrl import REVENUE, inline


def day_after(value):
    return (dt.date.fromisoformat(value) + dt.timedelta(days=1)).isoformat()


def receivable_row(facts, end, filing, history):
    """Use the actual quarter and last verified closing AR. Do not infer an issuer KPI."""
    require(filing["form"] in ("10-Q", "10-K") and history, "missing opening balance or amended report")
    prev = history[-1]
    opening = prev["closingAR"]
    start = day_after(prev["asOf"])
    days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1
    require(70 <= days <= 105 and serial(end) - serial(prev["asOf"]) == 3, "quarter gap")
    closing = facts.get("AccountsReceivableNetCurrent", end=end)
    revenue = facts.get(*REVENUE, start=start, end=end, optional=True)
    sources = [prev]
    derived = revenue is None
    if derived:
        require(filing["form"] == "10-K" and len(history) >= 3, "quarterly revenue unavailable")
        sources = history[-3:]
        require(all(day_after(a["asOf"]) == b["start"] for a, b in zip(sources, sources[1:])),
                "discontinuous revenue history")
        year_start = sources[0]["start"]
        year_days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(year_start)).days + 1
        require(350 <= year_days <= 380, "unexpected fiscal year")
        annual = facts.get(*REVENUE, start=year_start, end=end)
        revenue = round(annual - sum(q["revenue"] for q in sources), 3)
    require(all(math.isfinite(v) for v in (opening, closing, revenue)) and
            min(opening, closing) >= 0 and revenue > 0, "invalid AR or revenue")
    urls = [filing["url"]]
    if filing.get("via"):
        urls.append(filing["via"])
    urls.extend(r["sourceUrls"][0] for r in sources)
    return dict(asOf=end, start=start, days=days, revenue=revenue,
                openingAR=opening, closingAR=closing,
                dso=(opening + closing) / 2 / revenue * days, endDso=closing / revenue * days,
                publishedAt=max([filing["filed"], *[r["publishedAt"] for r in sources]]),
                derivedRevenue=derived, sourceUrls=list(dict.fromkeys(urls)), sourceType="sec_ixbrl")


def check_filings(client, ticker, prior, through, expected=None):
    """Recheck the latest filed period or append consecutive new rows as one batch."""
    direct = ticker in INDEX
    latest = max(prior)
    if direct:
        links = issuer_index(client, ticker)
    else:
        links, index_url = public_index(client, ticker, max(latest, expected or latest))
    periods = sorted(end for end, f in links.items() if latest <= end <= f["filed"] <= through)
    require(periods and periods[-1] >= (expected or latest), "no current full filing")
    updated = dict(prior)
    for end in periods:
        filing = links[end]
        require(filing["form"] in ("10-Q", "10-K"), "amendment needs review")
        if end == latest and len(periods) > 1:
            continue
        if direct:
            facts = inline(client.read(filing["url"]), ticker, end, filing["form"])
        else:
            facts = archived_facts(client, ticker, end, filing)
        history = [updated[d] for d in sorted(updated) if d < end]
        row = receivable_row(facts, end, filing, history)
        if end == latest:
            require(all(row[k] == prior[end][k] for k in ("days", "revenue", "openingAR", "closingAR")),
                    "reported values differ from saved data")
        else:
            updated[end] = row
    provenance = {"sourceUrl": filing["url"], "sourceType": "issuer_ixbrl" if direct else "archived_ixbrl"}
    if not direct:
        provenance["indexUrl"] = index_url
    if filing.get("via"):
        provenance["filingCopy"] = filing["via"]
    return updated, provenance
