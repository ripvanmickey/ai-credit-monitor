"""First-party earnings releases: SoftBank Group (JPY/IFRS), Nebius (USD)."""
import datetime as dt
import json
import re
from urllib.parse import quote

from .common import amount, iso, make_balance, month_end, pdf_text, report, require

SOFTBANK = "https://group.softbank/en/ir/financials/financial_reports"
NEBIUS = "https://nebius.com/investor-hub"
NUM = r"(?:\([\d,.]+\)|[\d,]+(?:\.\d+)?|—)"


def row(text, label, n=2, tail="", occurrence=-1):
    matches = list(re.finditer(label + (r" (" + NUM + ")") * n + r"(?= |$)" + tail, text, re.I))
    require(matches, "missing statement row: " + label)
    return [amount(x) for x in matches[occurrence].groups()]


def softbank_index(html):
    links = {}
    for m in re.finditer(
        r'href="(/media/Project/sbg/sbg/pdf/ir/financials/financial_reports/'
        r'financial-report_q([1-4])fy(20\d\d)_\d+_en\.pdf)"', html, re.I
    ):
        q, year = int(m[2]), int(m[3])
        end = month_end(year + (q == 4), (q * 3) % 12 + 3)
        links.setdefault(end, "https://group.softbank" + m[1])
    require(links, "no Group IFRS reports")
    return links


def softbank(text, end, url):
    period = dt.date.fromisoformat(end)
    label = period.strftime("%B %d, %Y")
    require("SoftBank Group Corp." in text and "Millions of yen" in text and
            "IFRS" in text and label in text[:2100], "wrong SBG document")
    date = re.search(r"Tokyo, ([A-Z][a-z]+ \d{1,2}, \d{4})", text)
    require(date, "SBG release date")
    # The interim income statement is followed by a single-quarter table.
    prefix = {6: "Three-month period", 9: "Six-month period",
              12: "Nine-month period", 3: "Fiscal year"}[period.month]
    sales = row(text, prefix + " ended " + label + " Net sales", tail=" Cost of sales")[-1]
    op = row(text, r"Net cash (?:used in|provided by(?: \(used in\))?) operating activities")[-1]
    capex = row(text, r"Purchase of property, plant and equipment,? and intangible assets")[-1]
    start = re.search(r"Assets Current assets Cash and cash equivalents [\d,]+ [\d,]+", text, re.I)
    require(start, "SBG statement of financial position")
    bs = text[start.start():].split("Total liabilities and equity")[0]
    def b(key):
        return row(bs, key, occurrence=0)[-1]
    balance = make_balance(end, b("Cash and cash equivalents"), b("Total current assets"),
                           b("Total current liabilities"), b("Total assets"), [b("Total liabilities")],
                           b("Total equity"), row(text, "Cash and cash equivalents at the end of the (?:period|year)")[-1])
    return report(end, iso(date[1]), url, "IFRS", sales, op, -capex, balance)


def nebius_index(html):
    data, _ = json.JSONDecoder().raw_decode(html.split('"__APOLLO_STATE__":', 1)[1].lstrip())
    links = {}
    for entry in data.values():
        if not isinstance(entry, dict) or entry.get("__typename") != "ir_financials":
            continue
        match = re.match(r"Q([1-4])\b", entry.get("title", ""))
        if not match:
            continue
        end = month_end(int(entry["year"]), int(match[1]) * 3)
        attachments = next((v for k, v in entry.items() if k.startswith("attachments")), [])
        for ref in attachments:
            attachment = data[ref["__ref"]]
            if (attachment.get("title") or "").lower() not in ("earnings release", "financial results"):
                continue
            file = data[attachment["file"]["__ref"]]
            require(re.fullmatch("[0-9a-f-]{36}", file["id"]), "invalid IR attachment")
            url = "https://assets.nebius.com/assets/" + file["id"] + "/" + quote(file["filename_download"], safe="")
            links[end] = (url, entry["date"])
    require(links, "no Nebius earnings releases")
    return links


def nebius(text, end, filed, url):
    period = dt.date.fromisoformat(end)
    q = period.month // 3
    columns = 2 if q == 1 else 4
    require("Nebius Group N.V." in text and "millions" in text and
            re.search(rf"(?:{period:%B}|{period:%b}) {period.day}\b", text, re.I), "wrong NBIS document")
    stamp = re.search(r"Amsterdam,? ([A-Za-z]+ \d+, \d{4})", text)
    require(stamp and iso(stamp[1]) == filed, "NBIS release date")
    # Use the consolidated continuing-operations columns, including the
    # restated comparatives when the issuer separated discontinued businesses.
    sales = row(text, str(period.year) + " Revenues", columns, " Operating")
    ocf = row(text, r"Net cash (?:provided by / \(used in\)|used in|provided by) operating activities (?:[–—-] )?continuing operations", columns)
    capex = row(text, "Purchases of property and equipment and intangible assets", columns)
    def b(key):
        return row(text, key, occurrence=0)[-1]
    balance = make_balance(end, b("Cash and cash equivalents"), b("Total current assets"),
                           b("Total current liabilities"), b("Total assets"), [b("Total liabilities")],
                           b("Total shareholders[’']? equity"),
                           row(text, "restricted cash and cash equivalents of continuing operations, end of period", columns)[-1],
                           [row(text, r"(?<!and )Restricted cash and cash equivalents, end of period (?:[–—-] )?continuing operations", columns)[-1]])
    prior = dict(end=month_end(period.year - 1, period.month), ref=end,
                 revenue=sales[-2], ocf=ocf[-2], capex=-capex[-2])
    return report(end, filed, url, "IR", sales[-1], ocf[-1], -capex[-1], balance, prior=prior)


def international(client, company):
    soft = company["ticker"] == "SFTBY"
    html = client.read(SOFTBANK if soft else NEBIUS).decode()
    links = softbank_index(html) if soft else nebius_index(html)
    last = company["ytd"][-1]["end"]
    require(max(links) >= last, "old disclosure list")
    for end, link in sorted(links.items()):
        if end < last:
            continue
        url = link if soft else link[0]
        if end == last and company["reports"][last]["url"] == url:
            continue
        text = pdf_text(client.read(url))
        yield softbank(text, end, url) if soft else nebius(text, end, link[1], url)
