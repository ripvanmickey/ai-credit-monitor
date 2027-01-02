"""EDGAR and issuer-hosted filing indexes. Keep legal issuer and period explicit."""
import datetime as dt
import json
import re
from urllib.parse import urljoin

from lxml import html

from .common import CIKS, TODAY, require, safe_url
from .xbrl import company_facts, from_issuer_docs, inline

INDEX = {
    "INTC": "https://www.intc.com/filings-reports/",
    "AMD": "https://ir.amd.com/financial-information/sec-filings?form_type=",
    "EQIX": "https://investor.equinix.com/sec-filings/",
    "IREN": "https://iren.com/investors/sec-filings",
    "MRVL": "https://investor.marvell.com/sec-filings/",
}


def submissions(ticker, data):
    cik = CIKS[ticker]
    require(int(data["cik"]) == cik, "SEC submissions identity")
    filings = data["filings"]["recent"]
    links = {}
    for i, form in enumerate(filings["form"]):
        if form not in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
            continue
        filed, end, accession, name = (filings[key][i] for key in (
            "filingDate", "reportDate", "accessionNumber", "primaryDocument"))
        if not end or filed > TODAY:
            continue
        require(re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) and
                re.fullmatch(r"[\w.-]+\.html?", name), "invalid accession")
        url = f'https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace("-", "")}/{name}'
        if end not in links or links[end]["filed"] < filed:
            links[end] = dict(form=form, filed=filed, url=url, accession=accession)
    return links


def sec(client, company):
    ticker = company["ticker"]
    cik = f"CIK{CIKS[ticker]:010}.json"
    links = submissions(ticker, client.json("https://data.sec.gov/submissions/" + cik))
    facts_data = None

    def fetch(end, filing):
        nonlocal facts_data
        try:
            return inline(client.read(filing["url"]), ticker, end, filing["form"])
        except OSError:
            if facts_data is None:
                facts_data = client.json("https://data.sec.gov/api/xbrl/companyfacts/" + cik)
            return company_facts(facts_data, ticker, filing["accession"], filing["filed"], filing["form"])
    yield from from_issuer_docs(links, company, fetch)


def table_index(ticker, raw):
    base = INDEX[ticker]
    doc = html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8", no_network=True))
    links = {}
    for tr in doc.xpath("//tr"):
        label = " ".join(tr.text_content().split())
        stamp = re.match(r"(\d{2}/\d{2}/\d{2}) (10-[QK](?:/A)?)\b", label)
        if not stamp:
            continue
        filed = dt.datetime.strptime(stamp[1], "%m/%d/%y").date().isoformat()
        for href in tr.xpath(".//a/@href"):
            m = re.search(r"/content/(\d{10}-\d\d-\d{6})/" + ticker.lower() + r"-(\d{8})\.html?$", href)
            if not m:
                continue
            end = dt.datetime.strptime(m[2], "%Y%m%d").date().isoformat()
            url = safe_url(urljoin(base, href))
            links.setdefault(end, dict(filed=filed, form=stamp[2], url=url))
    require(links, "empty issuer filing index")
    return links


def iren_index(raw):
    # Next.js emits a public list of the issuer's SEC forms and their GCS attachments.
    text = "".join(json.loads(match[1])[1] for match in re.finditer(
        r'<script[^>]*>self\.__next_f\.push\((\[1,".*?"\])\)</script>', raw.decode(), re.S))
    links = {}
    for match in re.finditer(r'\{"id":\d+,"externalId":"\d{10}-\d{2}-\d{6}","accessionNo":', text):
        item, _ = json.JSONDecoder().raw_decode(text[match.start():])
        if item["formType"] not in ("10-K", "10-Q", "10-K/A", "10-Q/A"):
            continue
        require(any(int(c["cik"]) == CIKS["IREN"] for c in item["ciks"]), "IREN CIK")
        url = item["formats"]["html"]["url"]
        require(re.fullmatch(r"https://clientapi.gcs-web.com/data/[\da-f-]+/filings/\d+/html", url),
                "invalid issuer filing URL")
        end = item["documentDate"]["date"][:10]
        links.setdefault(end, dict(form=item["formType"], filed=item["dateFiled"]["date"][:10],
                                   url=item["link"]["hostedUrl"], attachment=url))
    require(links, "no IREN filings on latest page")
    return links


def issuer_index(client, ticker):
    base = INDEX[ticker]
    if ticker == "IREN":
        links = iren_index(client.read(base))
    else:
        links = {}
        for suffix in (("10-Q", "10-K") if ticker == "AMD" else ("quarterly-reports", "annual-reports")):
            links.update(table_index(ticker, client.read(base + suffix)))
    return links


def issuer(client, company):
    ticker = company["ticker"]
    links = issuer_index(client, ticker)

    def fetch(end, filing):
        if ticker == "IREN":
            raw = client.json(filing["attachment"])["data"].encode()
            # Link to the canonical SEC filing, independently of investor-site redirects.
            match = re.search(r"/(\d{10}-\d{2}-\d{6})$", filing["url"])
            require(match, "missing accession")
            filing["url"] = ("https://www.sec.gov/Archives/edgar/data/1878848/" +
                             match[1].replace("-", "") + "/iren-" + end.replace("-", "") + ".htm")
        else:
            raw = client.read(filing["url"])
        return inline(raw, ticker, end, filing["form"])
    yield from from_issuer_docs(links, company, fetch)
