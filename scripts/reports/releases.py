"""Official IR distributions for companies with investor-hosted earnings tables."""
import datetime as dt
import re
from urllib.parse import urljoin

from lxml import html

from .common import (amount, fiscal, iso, make_balance, month_end, pdf_text,
                     report, require, safe_url, serial)
from .international import row

FEEDS = {
    "META": ("investor.atmeta.com", r"^Meta Reports .*Quarter.*Results", 18),
    "AMZN": ("ir.aboutamazon.com", r"^Amazon.com Announces .*Quarter Results", 10),
    "ORCL": ("investor.oracle.com", r"^Oracle Announces .*(?:Quarter|Q[1-4]).*Results", 25),
    "CRWV": ("investors.coreweave.com", r"^CoreWeave Reports .*Quarter.*Results", 30),
    "NVDA": ("investor.nvidia.com", r"^NVIDIA Announces Financial Results for .*Quarter", 45),
    "SPCX": ("ir.spacex.com", r"^SpaceX Reports .*Quarter.*Results", 12),
}
GOOGLE = ("https://abc.xyz/feed/FinancialReport.svc/GetFinancialReportList?"
          "LanguageId=1&financialReportDateFilter=3&pageSize=8&pageNumber=0")
AVGO = "https://www.prnewswire.com/news/broadcom-inc./"
MSFT = "https://aka.ms/latestearnings"
DATE = r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.? \d{1,2}, 20\d\d\b"


def feed_url(ticker):
    host, _, limit = FEEDS[ticker]
    return (f"https://{host}/feed/PressRelease.svc/GetPressReleaseList?LanguageId=1"
            f"&bodyType=2&pressReleaseDateFilter=3&pageSize={limit}&pageNumber=0")


def parse_html(raw):
    if isinstance(raw, str):
        raw = raw.encode()
    return html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8", no_network=True))


def period_for(filed, year_end):
    date = dt.date.fromisoformat(filed)
    for month in range(4):
        i = date.year * 12 + date.month - month - 1
        if (i + 1 - year_end) % 3 == 0:
            end = month_end(i // 12, i % 12 + 1)
            if end < filed:
                return end
    raise ValueError("reporting window not identified")


def period_label(end):
    d = dt.date.fromisoformat(end)
    return d.strftime("%B ") + str(d.day)


def dates(doc):
    return [iso(x) for x in re.findall(DATE, " ".join(doc.text_content().split()))]


def table_rows(doc):
    for tr in doc.iter("tr"):
        cells = [" ".join(c.text_content().split()) for c in tr.xpath("./td|./th")
                 if c.text_content().strip()]
        if cells:
            yield cells[0].lower().replace("’", "'"), " ".join(cells[1:])


def values(text):
    clean = re.sub(r"\s+\)", ")", text.replace("$", ""))
    return [amount(v) for v in clean.split()]


def table_statement(company, doc, filed, url):
    ticker = company["ticker"]
    end = period_for(filed, company["yearEnd"])
    if ticker in ("NVDA", "AVGO"):
        closing = dt.date.fromisoformat(end)
        actual = [d for d in dates(doc) if d < filed and abs((dt.date.fromisoformat(d) - closing).days) <= 9]
        require(actual, "52-week close missing")
        end = actual[0]
    q = fiscal(end, company["yearEnd"])
    rows = list(table_rows(doc))
    flat = " ".join(a + " " + b.lower() for a, b in rows)
    require("millions" in flat and period_label(end).lower() in flat and end[:4] in flat,
            "earnings table period or scale")
    expected = ("three", "six", "nine", "twelve")[q - 1]
    if q in (2, 3):
        title = ("two", "three")[q - 2] + " fiscal quarters ended" if ticker == "AVGO" else expected + " months ended"
        require(title in flat, "YTD header not found")

    def read(label, count, index=0, last=False, check_years=False):
        matches = []
        for i, (name, raw) in enumerate(rows):
            if not re.fullmatch(label, name) or "%" in raw or not raw:
                continue
            try:
                cells = values(raw)
            except ValueError:
                continue
            if len(cells) == count:
                if check_years:
                    headers = [" ".join(pair) for pair in rows[max(i-43, 0):i]]
                    years = [re.findall(r"\b20\d\d\b", value) for value in headers]
                    years = [v for v in years if len(v) == count]
                    require(not years or years[-1][index] == end[:4], "wrong YTD column")
                matches.append(cells[index])
        require(matches, "missing row: " + label)
        return matches[-1 if last else 0]

    # Column order varies by issuer. AMZN also publishes a trailing year
    # alongside YTD, and AVGO includes the preceding sequential quarter.
    n, col = ((2, 0) if q == 1 else (4, 2))
    sales_label = {"MSFT": "total revenue", "AMZN": "total net sales", "AVGO": "(?:net )?revenue"}.get(ticker, "revenue")
    if ticker == "ORCL":
        # GAAP sales appear once per duration alongside percent-of-sales columns.
        sales = [amount(raw.split()[0]) for name, raw in rows if name == "total revenues"
                 and re.match(r"^[\d,]+ 100 %", raw)]
        require(len(sales) == (1 if q == 1 else 2), "Oracle GAAP sales columns")
        revenue, n, col = sales[-1], 2, 0
    else:
        if ticker == "AVGO":
            n, col = (3, 0) if q == 1 else (5, 3)
        if ticker == "AMZN":
            col = n - 1
        revenue = read(sales_label, n, col, check_years=True)
    if ticker == "AMZN" and q < 4:
        n += 2
    op = r"net cash (?:from operations|(?:provided by|used in)(?: \(used in\))? operating activities)"
    if ticker == "CRWV":
        # Some IR releases split a cell at the line break; accept only the
        # subtotal directly preceding the investing section.
        for i, (label, raw) in enumerate(rows[:-1]):
            if label == "net cash provided by" and rows[i + 1][0] == "cash flows from investing":
                rows[i] = ("net cash provided by operating activities", raw)
    ocf = read(op, n, col, check_years=True)
    capex = -read(r"(?:additions to property and equipment|purchases? (?:related to|of) property(?:, plant)? and equipment(?: and intangible assets|, including capitalized internal-use software)?|capital expenditures)", n, col)
    idx = int(ticker == "AMZN")
    def b(key):
        return read(key, 2, idx)
    current = b("total current liabilities")
    if ticker == "AMZN":
        debts = [current, b("long-term lease liabilities"), b("long-term debt"), b("other long-term liabilities")]
    elif ticker == "ORCL":
        debts = [current, b("total non-current liabilities")]
    else:
        debts = [b("total liabilities")]
    restricted = []
    ending = None
    if ticker == "META":
        restricted = [read("restricted cash .*included in prepaid expenses.*", n, col),
                      read("restricted cash .*included in other assets", n, col)]
        ending = read("cash, cash equivalents,(?: restricted cash,)? and restricted cash equivalents at end of the period", n, col)
    elif ticker == "CRWV":
        restricted = [b("restricted cash and cash equivalents, current"),
                      b("restricted cash and cash equivalents, non-current")]
        ending = read("cash, cash equivalents, and(?: restricted cash.{1,3}end of period)?", n, col)
    elif ticker in ("NVDA", "MSFT", "AVGO"):
        ending = read(r"(?:cash and cash equivalents|cash, cash equivalents, and restricted cash)(?: at|,) end of period", n, col)
    # Amazon and Oracle releases do not always break out restricted balances.
    cash = b("cash and cash equivalents") if ticker != "NVDA" or any(
        a == "cash and cash equivalents" for a, _ in rows) else ending
    balance = make_balance(end, cash, b("total current assets"), current, b("total assets"),
                           debts, b("(?:total )?(?:share|stock)holders' equity"), ending, restricted)
    return report(end, filed, url, "IR", revenue, ocf, capex, balance)


def google(text, end, url):
    require("Alphabet" in text[:240] and "in millions" in text.lower() and
            period_label(end) in text, "Alphabet release mismatch")
    filed = iso(re.search(DATE, text)[0])
    require(period_for(filed, 12) == end, "Alphabet period mismatch")
    n = 2 if fiscal(end, 12) == 1 else 4
    text = text.replace("$ ", "")
    def b(key):
        return row(text, key, occurrence=0)[-1]
    balance = make_balance(end, b("Cash and cash equivalents"), b("Total current assets"),
                           b("Total current liabilities"), b("Total assets"), [b("Total liabilities")],
                           b("Total stockholders[’'] equity"),
                           row(text, "Cash and cash equivalents at end of period", n)[-1])
    revenue = row(text, "Revenues", n, " Costs and expenses")[-1]
    op = row(text, "Net cash provided by operating activities", n, " Investing activities")[-1]
    spend = -row(text, "Purchases of property and equipment", n, occurrence=0)[-1]
    return report(end, filed, url, "IR", revenue, op, spend, balance)


def spacex(text, filed, url):
    end = period_for(filed, 12)
    text = " ".join(re.sub(r"\.{2,}", " ", text).replace("$ ", "").split())
    require("SpaceX" in text and "in millions" in text.lower() and
            period_label(end) + ", " + end[:4] in text, "SpaceX document mismatch")
    def b(key):
        return row(text, key, occurrence=0)[0]
    n = 2 if fiscal(end, 12) == 1 else 4
    rev = row(text, "Revenue", n, " Costs and expenses", occurrence=0)[-2]
    op = b(r"Net cash provided by (?:\(used in\) )?operating activities")
    spend = -b(r"Purchases of property, plant, and equipment(?: \(related part[^)]{1,160}\))?")
    restricted = []
    ending = None
    if "Restricted cash included in prepaid expenses" in text:
        restricted = [b("Restricted cash included in prepaid expenses and other current assets"),
                      b("Restricted cash included in other assets")]
        ending = b("Cash and cash equivalents and restricted cash, end of the period")
    balance = make_balance(end, b("Cash and cash equivalents"), b("Total current assets"),
                           b("Total current liabilities"), b("Total assets"), [b("Total liabilities")],
                           b("Total shareholders[’'] equity"), ending, restricted)
    return report(end, filed, url, "IR", rev, op, spend, balance)



def releases(client, company):
    """Return reports in time order, including a re-check of the current period."""
    ticker = company["ticker"]
    last = company["ytd"][-1]["end"]
    if ticker == "MSFT":
        raw, url = client.get(MSFT)
        require(re.fullmatch(r"https://www.microsoft.com/en-us/investor/earnings/fy-\d{4}-q[1-4]/press-release-webcast/?",
                             url, re.I), "unexpected Microsoft IR link")
        doc = parse_html(raw)
        yield table_statement(company, doc, dates(doc)[0], url)
    elif ticker == "AVGO":
        doc = parse_html(client.read(AVGO))
        urls = list(dict.fromkeys(urljoin(AVGO, href) for href in doc.xpath("//a/@href")
                    if re.fullmatch(r"/news-releases/broadcom-inc-announces-[\w-]*quarter[\w-]*financial-results-[\w-]+\.html", href)))
        require(urls, "no Broadcom results releases")
        found = []
        for url in urls[:4]:
            page = parse_html(client.read(url))
            filed = page.xpath('//meta[@name="date"]/@content')[0][:10]
            result = table_statement(company, page, filed, url)
            found.append(result)
            if result["flow"]["end"] <= last:
                break
        yield from reversed(found)
    elif ticker == "GOOGL":
        found = {}
        periods = set()
        for item in client.json(GOOGLE)["GetFinancialReportListResult"]:
            name = re.match(r"^(First|Second|Third|Fourth) Quarter (20\d\d)", item["ReportTitle"])
            if not name:
                continue
            q = ["First", "Second", "Third", "Fourth"].index(name[1]) + 1
            end = month_end(int(name[2]), q * 3)
            news = [d["DocumentPath"] for d in item["Documents"] if d["DocumentCategory"] == "news"]
            periods.add(end)
            if not news:
                continue
            require(news[0].startswith("https://s206.q4cdn.com/479360582/"), "unknown Alphabet PDF")
            found[end] = news[0]
        require(found and max(found) >= last and max(found) == max(periods), "stale Alphabet index")
        for end, url in sorted(found.items()):
            if end >= last:
                yield google(pdf_text(client.read(url)), end, url)
    else:
        host, pattern, _ = FEEDS[ticker]
        candidates = []
        for item in client.json(feed_url(ticker))["GetPressReleaseListResult"]:
            if not re.search(pattern, item["Headline"], re.I):
                continue
            filed = dt.datetime.strptime(item["PressReleaseDate"].split()[0], "%m/%d/%Y").date().isoformat()
            if serial(period_for(filed, company["yearEnd"])) >= serial(last):
                candidates.append((filed, item))
        require(candidates, "no current earnings release in issuer feed")
        for filed, item in sorted(candidates, key=lambda pair: pair[0]):
            if ticker == "SPCX":
                if period_for(filed, 12) == last:
                    continue
                link = item["LinkToDetailPage"]
                require(link.startswith("/files/") and link.endswith(".pdf"), "SpaceX release PDF missing")
                url = "https://s21.q4cdn.com/184289198" + link
                try:
                    result = spacex(pdf_text(client.read(url)), filed, url)
                except (ValueError, OSError):
                    # Some press releases give only summary cash flows. Use
                    # the signed filing from the same issuer's quarterly list.
                    result = spacex_filing(client, filed)
                yield result
            else:
                url = urljoin("https://" + host, item["LinkToDetailPage"])
                require(url.startswith("https://" + host + "/"), "unexpected release URL")
                yield table_statement(company, parse_html(item["Body"]), filed, url)



def spacex_filing(client, released):
    end = period_for(released, 12)
    listing = GOOGLE.replace("abc.xyz", "ir.spacex.com")
    for item in client.json(listing)["GetFinancialReportListResult"]:
        if item["ReportDate"].split()[0] != dt.date.fromisoformat(released).strftime("%m/%d/%Y"):
            continue
        for doc in item["Documents"]:
            if doc["DocumentCategory"] not in ("filing", "tenq", "tenk"):
                continue
            url = doc["DocumentPath"]
            require(url.startswith(("https://s21.q4cdn.com/184289198/",
                                    "https://d18rn0p25nwr6d.cloudfront.net/CIK-0001181412/")),
                    "wrong SpaceX attachment")
            text = pdf_text(client.read(url))
            signature = re.search(r"Date: (" + DATE + r") By: /s/", text)
            require(signature and "SPACE EXPLORATION TECHNOLOGIES CORP" in text.upper() and
                    "FORM 10-" in text[:200] and period_label(end) + ", " + end[:4] in text[:500],
                    "unmatched SpaceX filing")
            result = spacex(text, iso(signature[1]), url)
            result["filing"]["form"] = "10-K" if end.endswith("12-31") else "10-Q"
            return result
    raise ValueError("signed SpaceX statement not available")
