"""Read a complete public copy of a named SEC filing, never a rounded summary."""
import re

from .common import CIKS, REGISTRY, iso, require
from .releases import parse_html
from .xbrl import from_issuer_docs, inline


def filing_index(ticker, raw):
    doc = parse_html(raw)
    require(f"({ticker})" in (doc.findtext(".//title") or ""), "index ticker mismatch")
    links = {}
    for tr in doc.xpath('//tr[@data-periodic="1"]'):
        cols = tr.xpath("./td")
        form = cols[0].text_content().strip()
        if form not in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
            continue
        url = cols[3].xpath(".//a/@href")[0]
        match = re.fullmatch(r"https://www.sec.gov/Archives/edgar/data/" + str(CIKS[ticker]) +
                             r"/(\d{10})(\d{2})(\d{6})/[\w.-]+\.html?", url)
        if not match:
            continue
        filed, end = (iso(col.text_content().strip()) for col in cols[1:3])
        if end not in links or links[end]["filed"] < filed:
            links[end] = dict(form=form, filed=filed, url=url, accession="-".join(match.groups()))
    require(links, "no filings for the registered CIK")
    return links


def archived_facts(client, ticker, end, filing):
    slug = REGISTRY[ticker]["archive"]
    kind = filing["form"].replace("-", "").lower()
    url = f"https://companiesmarketcap.com/{slug}/sec-reports-{kind}/{filing['accession']}/"
    raw, final = client.get(url)
    require(final == url, "unexpected archive URL")
    filing["via"] = url
    return inline(raw, ticker, end, filing["form"], archive_url=url, filed=filing["filed"])


def archive(client, company):
    ticker = company["ticker"]
    links = filing_index(ticker, client.read("https://fundamentalfinance.com/companies/" + ticker))

    def fetch(end, filing):
        return archived_facts(client, ticker, end, filing)
    yield from from_issuer_docs(links, company, fetch)
