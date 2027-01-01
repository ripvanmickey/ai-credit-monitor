"""DLR fallback. Public, rounded XBRL cells, matched to dated DLR Inc. filings."""
import re

from .common import ReviewRequired, amount, fiscal, iso, make_balance, report, require
from .releases import parse_html

DLR = "https://fundamentalfinance.com/companies/DLR"
TEMPORARY = "TemporaryEquityCarryingAmountIncludingPortionAttributableToNoncontrollingInterests"
EQUITY = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"


def tables(raw):
    doc = parse_html(raw)
    require("$ millions" in doc.text_content() and "Digital Realty Trust" in doc.findtext(".//title"),
            "DLR scale or identity")
    links, cells = {}, {}
    for tr in doc.xpath('//tr[@data-periodic="1"]'):
        cols = tr.xpath("./td")
        form = cols[0].text_content().strip()
        if form not in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
            continue
        url = cols[3].xpath(".//a/@href")[0]
        if not re.fullmatch(r"https://www.sec.gov/Archives/edgar/data/1297996/\d{18}/[\w.-]+\.html?", url):
            continue
        end = iso(cols[2].text_content().strip())
        links.setdefault(end, dict(form=form, filed=iso(cols[1].text_content().strip()), url=url))
    for table in doc.xpath("//table"):
        headers = table.xpath('.//th[@scope="col"]/span[@class="pe"]')
        if not headers:
            continue
        annual = "Fiscal year" in table.xpath(".//tr")[0].text_content()
        for tr in table.xpath(".//tr[td]"):
            cols = tr.xpath("./td")
            if len(cols) != len(headers):
                continue
            for header, td in zip(headers, cols):
                tag = re.match(r"XBRL: (\w+)", td.get("title", ""))
                if tag and td.text and td.text.strip() not in ("", "—", "–", "-"):
                    key = (iso(header.text_content()), annual, tag[1])
                    cells[key] = td.text.strip()
    return links, cells


def realty(client, company):
    links, cells = tables(client.read(DLR))
    last = company["ytd"][-1]
    require(links and max(links) >= last["end"], "stale DLR index")
    for end, filing in sorted(links.items()):
        if end < last["end"]:
            continue
        q = fiscal(end, 12)
        if filing["form"] != ("10-K" if q == 4 else "10-Q"):
            raise ReviewRequired("DLR amendment or form mismatch")
        def cell(tag):
            return amount(cells[(end, q == 4, tag)])
        def flow(tag, metric, sign=1):
            # Prefer full-year totals at FY. Other columns are standalone
            # quarters. The incremental row must not overwrite exact history.
            base = last[metric] if q in (2, 3) else 0
            return round(base + sign * cell(tag), 3)
        if end == last["end"]:
            continue
        bal = make_balance(end, cell("CashAndCashEquivalentsAtCarryingValue"), None, None,
                           cell("Assets"), [cell("Liabilities"), cell(TEMPORARY)], cell(EQUITY),
                           sheet_rounding=2)
        result = report(end, filing["filed"], filing["url"], filing["form"],
                        flow("Revenues", "revenue"), flow("NetCashProvidedByUsedInOperatingActivities", "ocf"),
                        flow("PaymentsToDevelopRealEstateAssets", "capex", -1), bal)
        result["filing"]["via"] = DLR
        last = result["flow"]
        yield result
