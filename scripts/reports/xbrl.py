"""Single-filing iXBRL and SEC Company Facts, at consolidated USD scale only."""
from collections import defaultdict
import datetime as dt
import re
from decimal import Decimal

from lxml import html

from .common import CIKS, PendingReport, ReviewRequired, amount, fiscal, iso, make_balance, report, require, serial

# Marvell is a peer in the existing chip DSO chart only, outside the 16-name watchlist.
INLINE_CIKS = {**CIKS, "MRVL": 1835632}
PPE = "PaymentsToAcquirePropertyPlantAndEquipment"
CAPEX = {
    # Explicitly disjoint cash rows. Do not add real estate acquisitions to DLR improvements.
    "IREN": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsRelatedToComputerHardware"),
    "EQIX": ("PaymentsToAcquireRealEstate", "PaymentsToAcquireOtherPropertyPlantAndEquipment"),
    "DLR": ("PaymentsToDevelopRealEstateAssets",),
}
COMBINED_CASH = "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"
REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")


class Facts:
    def __init__(self):
        self.values = defaultdict(set)

    def add(self, name, start, end, usd, decimals="INF"):
        precision = Decimal(0) if decimals == "INF" else Decimal(1).scaleb(-int(decimals)) / 2
        self.values[(name, start, end)].add((precision, Decimal(str(usd))))

    def get(self, *names, end, start=None, optional=False):
        for name in names:
            matches = self.values.get((name, start, end))
            if not matches:
                continue
            # Narrative notes often round a more precise primary statement.
            # Reject disagreement at equal precision or outside rounding bounds.
            precision, exact = min(matches)
            require(all(value == exact or (tol > precision and abs(value - exact) <= tol)
                        for tol, value in matches), "conflicting values for " + name)
            v = exact / 1_000_000
            require(v.is_finite(), "non-finite XBRL value")
            return int(v) if v == int(v) else round(float(v), 3)
        if not optional:
            raise ValueError("missing XBRL tag " + names[0])

    def flows(self, ticker, end, year_end):
        q = fiscal(end, year_end)
        starts = {s for name, s, e in self.values if e == end and s and
                  name == "NetCashProvidedByUsedInOperatingActivities" and
                  abs((dt.date.fromisoformat(e) - dt.date.fromisoformat(s)).days + 1 - q * 91.25) < 13}
        require(len(starts) == 1, "missing or ambiguous fiscal YTD")
        start = next(iter(starts))
        def flow(*names):
            return self.get(*names, start=start, end=end)
        revenue = flow(*REVENUE)
        ocf = flow("NetCashProvidedByUsedInOperatingActivities")
        if ticker in ("NVDA", "AMZN"):
            capex = flow("PaymentsToAcquireProductiveAssets", PPE)
        elif ticker == "CRWV":
            capex = flow(PPE, "PaymentsToAcquirePropertyPlantAndEquipmentAndCapitalizedInternalUseSoftware")
        else:
            capex = sum(flow(k) for k in CAPEX.get(ticker, (PPE,)))
        return dict(end=end, ref=end, revenue=revenue, ocf=ocf, capex=round(capex, 3))

    def maturity(self, ticker, end, year_end):
        """Only accept complete principal schedules with an independent total."""
        prefix = "LongTermDebtMaturitiesRepaymentsOfPrincipal"
        annual = fiscal(end, year_end) == 4
        keys = [prefix + suffix for suffix in ("InNextTwelveMonths", "InYearTwo", "InYearThree", "InYearFour")]
        if annual:
            keys += [prefix + "InYearFive", prefix + "AfterYearFive"]
        else:
            keys = [prefix + "RemainderOfFiscalYear", *keys, "LongTermDebtMaturityAfterYearFour"]
        try:
            amounts = [self.get(key, end=end, optional=True) for key in keys]
            if any(v is None or v < 0 for v in amounts):
                return None
            for tag in ("DebtInstrumentCarryingAmount", "LongTermDebt", "LongTermDebtAndCapitalLeaseObligations"):
                total = self.get(tag, end=end, optional=True)
                if total and abs(total - sum(amounts)) < .0001:
                    year = (serial(end) - year_end) // 12 + 1
                    scope = "longDebt" if ticker in {"MSFT", "GOOGL", "AMD"} else "totalDebt"
                    return dict(asOf=end, year=year, scope=scope, amounts=amounts, total=total)
        except ValueError:
            # Conflicting tags leave the independently dated schedule unchanged.
            return None
        return None

    def balance(self, ticker, end):
        def b(*names, optional=False):
            return self.get(*names, end=end, optional=optional)
        def opt(*names):
            return b(*names, optional=True)

        cash = b("CashAndCashEquivalentsAtCarryingValue")
        assets = b("Assets")
        equity = b("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity")
        total = opt("Liabilities")
        current = opt("LiabilitiesCurrent")
        if total is not None:
            debts = [total]
        elif opt("LiabilitiesNoncurrent") is not None:
            debts = [current, b("LiabilitiesNoncurrent")]
        else:
            # Reconcile all separately disclosed liability lines. Never compute
            # a balancing plug as assets minus equity.
            extra = {"AMD": ["OperatingLeaseLiabilityNoncurrent", "DeferredIncomeTaxLiabilitiesNet"],
                     "INTC": [], "AMZN": ["LeaseLiabilityNoncurrent"]}.get(ticker)
            require(extra is not None, "no liability subtotal")
            debts = [current, b("LongTermDebtNoncurrent"), b("OtherLiabilitiesNoncurrent"), *map(b, extra)]
        redeemable = opt("TemporaryEquityCarryingAmountIncludingPortionAttributableToNoncontrollingInterests",
                         "RedeemableNoncontrollingInterestEquityRedemptionValue",
                         "RedeemableNoncontrollingInterestEquityCarryingAmount")
        if redeemable and abs(sum(debts) + equity - assets) > .0001:
            debts.append(redeemable)
        ending = opt(COMBINED_CASH, COMBINED_CASH + "IncludingDisposalGroupAndDiscontinuedOperations")
        restricted = []
        tolerance = 0
        if ending is not None and ending != cash:
            restricted = [v for v in (
                opt("RestrictedCashCurrent", "RestrictedCashAndCashEquivalentsAtCarryingValue"),
                opt("RestrictedCashNoncurrent", "RestrictedCashAndCashEquivalentsNoncurrent"),
            ) if v is not None]
            total_restricted = opt("RestrictedCash", "RestrictedCashAndCashEquivalents")
            if total_restricted is not None and abs(cash + sum(restricted) - ending) > .0001:
                restricted = [total_restricted]
            if ticker == "ORCL" and restricted and restricted[0] % 100 == 0:
                tolerance = 50
            if not restricted:
                # A combined cash line alone is insufficient to infer restrictions.
                ending = None
        return make_balance(end, cash, opt("AssetsCurrent"), current, assets, debts,
                            equity, ending, restricted, tolerance)


def inline(raw, ticker, end, form, *, archive_url=None, filed=None):
    doc = html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8", no_network=True))
    # Filing copies on CompaniesMarketCap omit XML namespace prefixes.
    # Keep the normal filing, currency and context filters on this path.
    if archive_url:
        require(doc.xpath('//link[@rel="canonical"]/@href') == [archive_url], "wrong archived accession")
        dates = [s.removeprefix("Submitted on ") for s in doc.xpath('//li[@aria-current="page"]/text()')
                 if s.startswith("Submitted on ")]
        require(not dates or dates == [filed], "archived filing date mismatch")
    ix, x = ("", "") if archive_url else ("ix:", "xbrli:")
    labels = {e.get("name", "").split(":")[-1]: " ".join(e.text_content().split())
              for e in doc.iter(ix + "nonnumeric")}
    issuers = {int(e.text_content().strip()) for e in doc.iter(ix + "nonnumeric")
               if e.get("name") == "dei:EntityCentralIndexKey" and e.text_content().strip().isdigit()}
    require(INLINE_CIKS[ticker] in issuers and
            labels["DocumentType"] == form and iso(labels["DocumentPeriodEndDate"]) == end,
            "XBRL document identity")
    units = {e.get("id") for e in doc.iter(x + "unit")
             if e.text_content().strip().lower() == "iso4217:usd"}
    periods = {}
    for context in doc.iter(x + "context"):
        if next(context.iter(x + "segment", x + "scenario"), None) is not None:
            continue
        fields = {e.tag.split(":")[-1]: (e.text or "").strip() for e in context.iter()
                  if isinstance(e.tag, str)}
        if fields.get("identifier", "").lstrip("0") != str(INLINE_CIKS[ticker]):
            continue
        periods[context.get("id")] = (fields.get("startdate"), fields.get("enddate") or fields.get("instant"))
    facts = Facts()
    for item in doc.iter(ix + "nonfraction"):
        period = periods.get(item.get("contextref"))
        if not period or item.get("unitref") not in units or item.get("xsi:nil") == "true":
            continue
        name = item.get("name", "").split(":")[-1]
        value = item.text_content().strip()
        if not value:
            continue
        if item.get("format", "").split(":")[-1] in ("fixed-zero", "zerodash"):
            value = "0"
        if not re.fullmatch(r"[\d.,\s]+|—|–|-", value):
            continue
        scale = int(item.get("scale", 0))
        require(-12 <= scale <= 12, "invalid scaling")
        signed = Decimal(str(amount(value))) * (-1 if item.get("sign") == "-" else 1)
        facts.add(name, *period, signed.scaleb(scale), item.get("decimals", "INF"))
    return facts


def company_facts(data, ticker, accession, filed, form):
    require(int(data["cik"]) == CIKS[ticker], "SEC company facts identity")
    facts = Facts()
    for key, tag in data["facts"]["us-gaap"].items():
        for f in tag["units"].get("USD", []):
            if f["accn"] == accession and f["filed"] == filed and f["form"] == form:
                facts.add(key, f.get("start"), f["end"], f["val"])
    return facts


def statement(facts, company, end, filing):
    ticker = company["ticker"]
    row = facts.flows(ticker, end, company["yearEnd"])
    balance = facts.balance(ticker, end)
    require(filing["form"] == ("10-K" if fiscal(end, company["yearEnd"]) == 4 else "10-Q"), "unexpected SEC form")
    return report(end, filing["filed"], filing["url"], filing["form"], row["revenue"],
                  row["ocf"], row["capex"], balance,
                  maturity=facts.maturity(ticker, end, company["yearEnd"]))


def from_issuer_docs(links, company, fetch):
    """Apply only later, consecutive reports. An amendment needs human review."""
    require(links, "no periodic statements")
    last = company["ytd"][-1]["end"]
    require(serial(max(links)) >= serial(last), "stale filing index")
    latest = max(links)
    for end, filing in sorted(links.items()):
        if end < last:
            continue
        if filing["form"].endswith("/A"):
            raise ReviewRequired("amended filing requires review")
        if end == last and company["reports"][last]["form"] == filing["form"]:
            continue
        try:
            value = statement(fetch(end, filing), company, end, filing)
        except Exception as err:
            if latest > last:
                raise PendingReport(latest, err) from err
            raise
        if filing.get("via"):
            value["filing"]["via"] = filing["via"]
        yield value
