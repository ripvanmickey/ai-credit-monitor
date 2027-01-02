"""Read a complete public copy of a named SEC filing, never a rounded summary."""
import re
from collections.abc import Iterable
from dataclasses import dataclass

from lxml.etree import ParserError

from .common import CIKS, REGISTRY, TODAY, iso, require
from .releases import parse_html
from .xbrl import from_issuer_docs, inline


def filing_index(ticker, raw, *, dataknobs=False):
    doc = parse_html(raw)
    require(f"({ticker})" in (doc.findtext(".//title") or ""), "index ticker mismatch")
    links = {}
    rows = doc.xpath('(//table)[1]//tr[td]') if dataknobs else doc.xpath('//tr[@data-periodic="1"]')
    for tr in rows:
        cols = tr.xpath("./td")
        form = cols[0].text_content().strip()
        if form not in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
            continue
        url = cols[4 if dataknobs else 3].xpath(".//a/@href")[0]
        match = re.fullmatch(r"https://www.sec.gov/Archives/edgar/data/" + str(CIKS[ticker]) +
                             r"/(\d{10})(\d{2})(\d{6})/[\w.-]+\.html?", url)
        require(match, "filing index CIK or document URL mismatch")
        accession = "-".join(match.groups())
        filed, end = (iso(col.text_content().strip()) for col in cols[1:3])
        require(end <= filed <= TODAY, "filing index dates")
        if dataknobs:
            require(cols[3].text_content().strip() == accession and
                    tr.xpath(".//time/@datetime") == [filed, end], "filing index metadata mismatch")
        if end not in links or links[end]["filed"] < filed:
            links[end] = dict(form=form, filed=filed, url=url, accession=accession)
    require(links, "no filings for the registered CIK")
    return links


def public_index(client, ticker, minimum):
    """Use an independent index when one is unavailable or lags the saved statements."""
    try:
        url = "https://stocks-agent.dataknobs.com/sec-filings/" + ticker
        raw = client.read(url)
        links = filing_index(ticker, raw, dataknobs=True)
        require(max(links) >= minimum, "stale filing index")
        return links, url
    except (OSError, ValueError, IndexError, ParserError) as error:
        print(f"{ticker} DataKnobs index: {str(error)[:120]}", flush=True)
    url = "https://fundamentalfinance.com/companies/" + ticker
    raw = client.read(url)
    links = filing_index(ticker, raw)
    require(max(links) >= minimum, "stale filing index")
    return links, url


def archived_facts(client, ticker, end, filing):
    slug = REGISTRY[ticker]["archive"]
    kind = filing["form"].replace("-", "").lower()
    url = f"https://companiesmarketcap.com/{slug}/sec-reports-{kind}/{filing['accession']}/"
    raw, final = client.get(url)
    require(final == url, "unexpected archive URL")
    filing["via"] = url
    return inline(raw, ticker, end, filing["form"], archive_url=url, filed=filing["filed"])


@dataclass
class ArchivedReports:
    """Retain the index consulted even when there is no new document to import."""
    index_url: str
    reports: Iterable

    def __iter__(self):
        return iter(self.reports)


def archive(client, company):
    ticker = company["ticker"]
    links, url = public_index(client, ticker, company["ytd"][-1]["end"])

    def fetch(end, filing):
        return archived_facts(client, ticker, end, filing)
    return ArchivedReports(url, from_issuer_docs(links, company, fetch))
