"""Source-independent financial statement checks. All amounts are local millions."""
import calendar
import datetime as dt
import json
import math
import os
import re
import time
from pathlib import Path
import urllib.error
import urllib.request
from urllib.parse import urlsplit

TODAY = dt.datetime.now(dt.timezone.utc).date().isoformat()
CONTACT = os.environ.get("SEC_USER_AGENT") or (
    "AI Credit Monitor/1.0 (https://github.com/ripvanmickey/ai-credit-monitor; "
    "35163045+ripvanmickey@users.noreply.github.com)"
)
REGISTRY = json.loads((Path(__file__).resolve().parents[2] / "ui/financial-sources.json").read_text())
CIKS = {key: entry["cik"] for key, entry in REGISTRY.items() if entry["cik"]}
INDEX_HOSTS = {"stocks-agent.dataknobs.com", "fundamentalfinance.com"}
ALLOWED = {
    "www.sec.gov", "data.sec.gov", "www.intc.com", "ir.amd.com", "investor.marvell.com",
    "investor.equinix.com", "iren.com", "clientapi.gcs-web.com",
    "group.softbank", "nebius.com", "assets.nebius.com",
    "aka.ms", "www.microsoft.com", "nvidianews.nvidia.com",
    "investor.atmeta.com", "ir.aboutamazon.com", "investor.oracle.com",
    "investors.coreweave.com", "investor.nvidia.com", "ir.spacex.com",
    *INDEX_HOSTS, "companiesmarketcap.com", "www.prnewswire.com", "abc.xyz", "s205.q4cdn.com", "d18rn0p25nwr6d.cloudfront.net",
    "s206.q4cdn.com", "s21.q4cdn.com", "s2.q4cdn.com",
}


class ReviewRequired(ValueError):
    """Conflicting reports cannot be resolved by switching providers."""


class PendingReport(ValueError):
    """An index has a newer report than the one we could validate."""
    def __init__(self, end, error):
        self.end = end
        super().__init__(f"{end} unverified: {error}")


def require(test, reason):
    if not test:
        raise ValueError(reason)


def safe_url(url):
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc in ALLOWED, "unexpected source host")
    return url


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, safe_url(newurl))


class Client:
    """Serial requests, limited retries, circuit breaker on SEC access denials."""
    def __init__(self):
        self.opener = urllib.request.build_opener(Redirect)
        self.denied = set()
        self.last = 0

    def get(self, url):
        host = urlsplit(safe_url(url)).hostname
        if host in self.denied:
            raise ConnectionError(host + " unavailable this run")
        for attempt in range(2):
            time.sleep(max(0, self.last + .25 - time.monotonic()))
            self.last = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": CONTACT, "Accept": "*/*"})
                with self.opener.open(req, timeout=6 if host in INDEX_HOSTS else 20) as response:
                    limit = 48 * 1024 * 1024
                    raw = response.read(limit + 1)
                    require(0 < len(raw) <= limit, "empty or oversized response")
                    return raw, safe_url(response.geturl())
            except urllib.error.HTTPError as exc:
                if exc.code == 429 or (exc.code == 403 and host.endswith(".sec.gov")):
                    self.denied.add(host)
                if exc.code not in (502, 503, 504) or attempt:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if attempt:
                    if host in INDEX_HOSTS:
                        self.denied.add(host)
                    raise
            time.sleep(1)

    def read(self, url):
        return self.get(url)[0]

    def json(self, url):
        return json.loads(self.read(url))


def month_end(year, month):
    return dt.date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def serial(end):
    # Some 52/53-week issuers close a fiscal month in the next calendar month.
    day = dt.date.fromisoformat(end)
    require(day.day <= 10 or day.day >= 20, "unexpected period end")
    return day.year * 12 + day.month - int(day.day <= 10)


def fiscal(end, year_end):
    offset = (serial(end) - year_end - 1) % 12 + 1
    require(offset % 3 == 0, "misaligned fiscal quarter")
    return offset // 3


def next_end(end):
    n = serial(end) + 2
    return month_end(n // 12, n % 12 + 1)


def iso(s):
    s = " ".join(s.replace(".", "").split())
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("unreadable date")


def amount(value):
    s = re.sub(r"[\s$,¥]", "", value)
    if s in {"—", "–", "-"}:
        return 0
    require(re.fullmatch(r"\d+(?:\.\d+)?|\(\d+(?:\.\d+)?\)|-\d+(?:\.\d+)?", s), "invalid amount")
    value = float(s.replace("(", "-").replace(")", ""))
    require(math.isfinite(value), "non-finite amount")
    return int(value) if value.is_integer() else value


def pdf_text(raw):
    import pypdfium2
    require(raw.startswith(b"%PDF"), "missing PDF")
    pages = []
    with pypdfium2.PdfDocument(raw) as doc:
        require(1 <= len(doc) <= 350, "unexpected PDF length")
        for page in doc:
            pages.append(page.get_textpage().get_text_bounded())
            page.close()
    return " ".join(" ".join(pages).split())


def make_balance(end, cash, current_assets, current_liabilities, assets,
                 liabilities, equity, ending=None, restricted=None, rounding=0):
    require(assets > 0 and 0 <= cash <= assets and liabilities and
            abs(sum(liabilities) + equity - assets) <= .0001, "balance sheet mismatch")
    if current_assets is not None or current_liabilities is not None:
        require(cash <= current_assets <= assets and current_liabilities > 0, "current assets/liabilities")
    if ending is not None:
        require(abs(cash + sum(restricted or []) - ending) <= rounding + .00001, "cash mismatch")
    return dict(asOf=end, cash=cash, currentAssets=current_assets,
                currentLiabilities=current_liabilities, assets=assets,
                liabilities=liabilities, equity=equity, endingCash=ending,
                restricted=restricted or [], rounding=rounding)


def report(end, filed, url, form, revenue, ocf, capex, balance, **extra):
    require(iso(end) == end and iso(filed) == filed and end <= filed <= TODAY, "report dates")
    require(all(math.isfinite(v) for v in (revenue, ocf, capex)) and revenue > 0 and capex >= 0,
            "invalid year-to-date amounts")
    return dict(flow=dict(end=end, ref=end, revenue=revenue, ocf=ocf, capex=capex),
                filing=dict(form=form, filed=filed, url=safe_url(url)), balance=balance, **extra)
