"""Deterministic coverage and accounting checks. No credentials or HTTP required."""
import contextlib
import copy
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from reports.archive import archive, filing_index, public_index
from reports.common import Client, TODAY, PendingReport, fiscal, make_balance, month_end, report, safe_url, serial
from reports.edgar import submissions
from reports.international import softbank_index, nebius_index
from reports.receivables import receivable_row, check_filings
from reports.refresh import DATA, SOURCES, apply_report, match_universe, refresh, refresh_one
from reports.releases import parse_html, quarterly_pdfs, spacex, table_statement
from reports.xbrl import Facts, company_facts, inline, from_issuer_docs

DATASET = json.loads(DATA.read_text())
ENTITIES = json.loads(Path("seed.json").read_text())["entities"]
COMPANIES = {c["ticker"]: c for c in DATASET["companies"]}


def candidate(c):
    return dict(flow=copy.deepcopy(c["ytd"][-1]), balance=copy.deepcopy(c["balance"]),
                filing=copy.deepcopy(c["reports"][c["balance"]["asOf"]]))


def missing_last(c):
    company = copy.deepcopy(c)
    company["ytd"].pop()
    del company["reports"][company["balance"]["asOf"]]
    company["balance"] = {"asOf": company["ytd"][-1]["end"]}
    if company.get("maturity", {}).get("asOf") == c["balance"]["asOf"]:
        del company["maturity"]
    return company


def blocked(*_):
    raise ConnectionError("HTTP 403")


class RefreshTest(unittest.TestCase):
    def test_universe(self):
        match_universe(DATASET, ENTITIES)
        self.assertEqual(len(SOURCES), 16)
        with self.assertRaises(ValueError):
            match_universe(DATASET, ENTITIES[:-1])
        with self.assertRaises(ValueError):
            safe_url("https://www.sec.gov.example.com/fake.htm")
        with self.assertRaises(ValueError):
            safe_url("http://127.0.0.1/report")

    def test_restore_every_ticker_then_repeat(self):
        for ticker, c in COMPANIES.items():
            with self.subTest(ticker=ticker):
                prev = missing_last(c)
                snap = copy.deepcopy(prev)
                restored = candidate(c)
                if c.get("maturity", {}).get("asOf") == c["balance"]["asOf"]:
                    restored["maturity"] = c["maturity"]
                providers = [("sec", blocked), ("issuer", lambda *_: [restored])]
                after, changed = refresh_one(prev, None, providers=providers)
                self.assertTrue(changed)
                self.assertEqual(prev, snap)
                for field in ("balance", "reports", "ytd", "maturity"):
                    self.assertEqual(after.get(field), c.get(field))
                again, changed = refresh_one(after, None, providers=providers)
                self.assertFalse(changed)
                self.assertEqual(after, again)

    def test_rollback_and_review(self):
        saved = COMPANIES["MSFT"]
        missing = missing_last(saved)
        original = copy.deepcopy(missing)
        def partial(*_):
            yield candidate(saved)
            raise ValueError("other malformed report")
        result, changed = refresh_one(missing, None, providers=[("issuer", partial)])
        self.assertFalse(changed)
        self.assertEqual(result["check"]["status"], "review")
        self.assertEqual(result["ytd"], original["ytd"])
        self.assertEqual(result["balance"], original["balance"])
        result, changed = refresh_one(saved, None, providers=[("issuer", blocked)])
        self.assertFalse(changed)
        self.assertEqual(result["check"]["status"], "unavailable")
        self.assertEqual(result["check"]["lastSuccess"], saved["check"]["lastSuccess"])
        self.assertEqual(result["reports"], saved["reports"])
        correction = candidate(saved)
        correction["flow"]["revenue"] += 1
        with self.assertRaises(ValueError):
            apply_report(copy.deepcopy(saved), correction)
        gap = copy.deepcopy(saved)
        gap["ytd"] = gap["ytd"][:-2]
        with self.assertRaises(ValueError):
            apply_report(gap, candidate(saved))

    def test_newer_unreadable_and_restatements(self):
        saved = COMPANIES["MSFT"]
        previous = missing_last(saved)
        def failed(*_):
            raise PendingReport(saved["balance"]["asOf"], ValueError("missing YTD"))
        after, changed = refresh_one(previous, None, providers=[("sec", failed), ("issuer", lambda *_: [])])
        self.assertFalse(changed)
        self.assertEqual(after["check"]["status"], "review")
        result, changed = refresh_one(previous, None, providers=[
            ("sec", failed), ("issuer", lambda *_: [candidate(saved)])])
        self.assertTrue(changed)
        self.assertEqual(result["check"]["source"], "issuer")
        revision = candidate(saved)
        revision["prior"] = dict(saved["ytd"][-5], ocf=-999)
        result, changed = refresh_one(previous, None, providers=[
            ("sec", lambda *_: [revision]), ("issuer", lambda *_: [candidate(saved)])])
        self.assertFalse(changed)
        self.assertEqual(result["check"]["status"], "review")
        self.assertEqual(result["ytd"], previous["ytd"])

    def test_bad_candidate_quarantined(self):
        # The exact same TS validator runs before publication and on each change.
        saved = copy.deepcopy(DATASET)
        broken, good = saved["companies"][:2]
        broken["check"].update(status="ok", source="mirror", lastSuccess=broken["check"]["date"],
                               indexUrl="https://stocks-agent.dataknobs.com/sec-filings/" + broken["ticker"])
        def fake(c, *_):
            out = copy.deepcopy(c)
            if c["ticker"] == broken["ticker"]:
                out["balance"]["cash"] = -1
                return out, True
            if c["ticker"] == good["ticker"]:
                out["check"].pop("indexUrl", None)
                out["check"].update(date=TODAY, status="ok", source="issuer", lastSuccess=TODAY, updated=TODAY)
                return out, True
            return out, False
        with patch("reports.refresh.refresh_one", side_effect=fake):
            updated = refresh(saved, ENTITIES, None)
        self.assertEqual(updated["companies"][0]["balance"], broken["balance"])
        self.assertEqual(updated["companies"][0]["check"]["status"], "review")
        self.assertNotIn("indexUrl", updated["companies"][0]["check"])
        self.assertEqual(updated["companies"][1]["check"]["updated"], TODAY)

    def test_calendar_and_reconciliations(self):
        self.assertEqual(fiscal("2026-11-01", 10), 4)
        self.assertEqual(serial("2026-11-01") - serial("2026-08-02"), 3)
        self.assertEqual(fiscal("2026-10-25", 1), 3)
        self.assertEqual(fiscal("2026-09-30", 3), 2)
        self.assertEqual(month_end(2024, 2), "2024-02-29")
        with self.assertRaises(ValueError):
            make_balance("2026-09-30", 100, 200, 140, 300, [140], 160, 102)
        with self.assertRaises(ValueError):
            make_balance("2026-09-30", 100, 200, 140, 300, [140], 161)
        with self.assertRaises(ValueError):
            report("2026-09-30", "2099-01-01", "https://www.sec.gov/", "10-Q", 1, 2, 3, {})

    def test_companyfacts_consolidated_ytd_and_amendment(self):
        end = "2026-09-30"
        accession = "0001652044-26-000001"
        item = {"start": "2026-01-01", "end": end, "filed": "2026-10-29",
                "accn": accession, "form": "10-Q"}
        tags = {}
        for key, v in (("Revenues", 150), ("NetCashProvidedByUsedInOperatingActivities", -10),
                       ("PaymentsToAcquirePropertyPlantAndEquipment", 31)):
            tags[key] = {"units": {"USD": [dict(item, val=v * 1_000_000),
                         dict(item, start="2026-07-01", val=999), dict(item, accn="other", val=1)]}}
        facts = company_facts({"cik": 1652044, "facts": {"us-gaap": tags}}, "GOOGL", accession,
                              item["filed"], "10-Q")
        flow = facts.flows("GOOGL", end, 12)
        self.assertEqual((flow["ocf"], flow["capex"], flow["revenue"]), (-10, 31, 150))
        index = dict(form=["10-Q/A", "10-Q"], filingDate=["2026-11-01", "2026-10-29"],
                     reportDate=[end, end], accessionNumber=["0001652044-26-000002", accession],
                     primaryDocument=["amended.htm", "original.htm"])
        links = submissions("GOOGL", {"cik": 1652044, "filings": {"recent": index}})
        self.assertEqual(links[end]["form"], "10-Q/A")
        with self.assertRaises(ValueError):
            list(from_issuer_docs(links, {"ytd": [{"end": end}], "reports": {}}, None))

    def test_inline_scale_scope_and_hardware(self):
        xml = """
          <ix:nonnumeric name="dei:EntityCentralIndexKey">0001878848</ix:nonnumeric>
          <ix:nonnumeric name="dei:DocumentType">10-Q</ix:nonnumeric>
          <ix:nonnumeric name="dei:DocumentPeriodEndDate">September 30, 2026</ix:nonnumeric>
          <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
        """
        for name in ("all", "oneSegment"):
            xml += f'<xbrli:context id="{name}"><xbrli:identifier>1878848</xbrli:identifier>'
            if name != "all":
                xml += "<xbrli:segment>one</xbrli:segment>"
            xml += """<xbrli:startdate>2026-07-01</xbrli:startdate>
                      <xbrli:enddate>2026-09-30</xbrli:enddate></xbrli:context>"""
        for tag, n, ref in [("Revenues", 228000, "all"), ("Revenues", 200000, "oneSegment"),
                            ("NetCashProvidedByUsedInOperatingActivities", 529000, "all"),
                            ("PaymentsToAcquirePropertyPlantAndEquipment", 2131000, "all"),
                            ("PaymentsRelatedToComputerHardware", 2693000, "all")]:
            xml += f'<ix:nonfraction contextref="{ref}" unitref="usd" scale="3" name="test:{tag}">{n}</ix:nonfraction>'
        facts = inline(xml.encode(), "IREN", "2026-09-30", "10-Q")
        self.assertEqual(facts.flows("IREN", "2026-09-30", 6)["capex"], 4824)
        self.assertEqual(facts.flows("IREN", "2026-09-30", 6)["revenue"], 228)
        with self.assertRaises(ValueError):
            inline(xml.encode(), "AMD", "2026-09-30", "10-Q")

    def test_precision_and_debt(self):
        f, end = Facts(), "2026-09-30"
        f.add("Cash", None, end, 5_895_591_000, "-3")
        f.add("Cash", None, end, 5_895_600_000, "-5")
        self.assertEqual(f.get("Cash", end=end), 5895.591)
        f.add("Cash", None, end, 5_896_000_000, "-3")
        with self.assertRaises(ValueError):
            f.get("Cash", end=end)
        tags = ["LongTermDebtMaturitiesRepaymentsOfPrincipal" + k for k in
                ["RemainderOfFiscalYear", "InNextTwelveMonths", "InYearTwo", "InYearThree", "InYearFour"]]
        for i, key in enumerate(tags + ["LongTermDebtMaturityAfterYearFour"]):
            f.add(key, None, end, (i + 1) * 1_000_000)
        self.assertIsNone(f.maturity("IREN", end, 6))
        f.add("DebtInstrumentCarryingAmount", None, end, 21_000_000)
        self.assertEqual(f.maturity("IREN", end, 6)["year"], 2027)
        self.assertEqual(f.maturity("IREN", end, 6)["amounts"], [1, 2, 3, 4, 5, 6])

    def test_chip_receivables_year_end(self):
        # A full year with a 53rd week. Use the opening date to measure Q4.
        history = [
            {"start": start, "asOf": end, "closingAR": 150, "revenue": 300,
             "sourceUrls": ["https://www.sec.gov/report.htm"], "publishedAt": "2026-08-20"}
            for start, end in [("2025-10-27", "2026-01-25"), ("2026-01-26", "2026-04-26"),
                               ("2026-04-27", "2026-07-26")]]
        end = "2026-11-01"
        filing = dict(form="10-K", filed="2026-12-01", url="https://www.sec.gov/annual.htm")
        facts = Facts()
        facts.add("Revenues", "2025-10-27", end, 1_300_000_000)
        facts.add("AccountsReceivableNetCurrent", None, end, 250_000_000)
        latest = receivable_row(facts, end, filing, history)
        self.assertTrue(latest["derivedRevenue"])
        self.assertEqual((latest["days"], latest["revenue"], latest["dso"], latest["endDso"]),
                         (98, 400, 49, 61.25))
        self.assertNotIn("issuerDso", latest)
        with self.assertRaises(ValueError):
            receivable_row(facts, end, filing, history[:-1])
        with self.assertRaises(ValueError):
            receivable_row(facts, end, dict(filing, form="10-K/A"), history)

    def test_dso_preserves_issuer_kpi_and_old_values(self):
        current = "2026-09-26"
        rows = {"2026-06-27": dict(closingAR=50, asOf="2026-06-27", publishedAt="2026-08-05",
                                   sourceUrls=["https://ir.amd.com/q2.htm"]),
                current: dict(closingAR=100, days=91, openingAR=50, revenue=150, issuerDso=67)}
        before = copy.deepcopy(rows)
        tags = Facts()
        tags.add("Revenues", "2026-06-28", current, 150_000_000)
        tags.add("AccountsReceivableNetCurrent", None, current, 100_000_000)
        idx = {current: dict(form="10-Q", filed="2026-11-04", url="https://ir.amd.com/q3.htm")}
        with patch("reports.receivables.issuer_index", return_value=idx), \
             patch("reports.receivables.inline", return_value=tags):
            client = Mock()
            verified, provenance = check_filings(client, "AMD", rows, "2026-11-04")
            self.assertEqual(verified, before)
            self.assertEqual(provenance["sourceType"], "issuer_ixbrl")
            with self.assertRaises(ValueError):
                check_filings(client, "AMD", rows, "2026-11-01")
            updated, _ = check_filings(client, "AMD", {"2026-06-27": rows["2026-06-27"]}, "2026-11-04")
            self.assertEqual(updated[current]["dso"], 45.5)
            self.assertNotIn("issuerDso", updated[current])
            tags.add("AccountsReceivableNetCurrent", None, current, 101_000_000)
            with self.assertRaises(ValueError):
                check_filings(client, "AMD", rows, "2026-11-04")
            self.assertEqual(rows, before)

    def test_archive_identity_form_and_precision(self):
        url = "https://www.sec.gov/Archives/edgar/data/1297996/000110465926120710/dlr-20260930x10q.htm"
        page = f"""<title>Digital Realty Trust (DLR)</title>
        <table><tr data-periodic="1"><td>10-Q</td><td>2026-10-30</td>
        <td>2026-09-30</td><td><a href="{url}">SEC</a></td></tr></table>"""
        item = filing_index("DLR", page)["2026-09-30"]
        self.assertEqual(item["accession"], "0001104659-26-120710")
        with self.assertRaises(ValueError):
            filing_index("DLR", page.replace("1297996", "1494877"))
        with self.assertRaises(ValueError):
            filing_index("MSFT", page)
        document = """
          <link rel="canonical" href="https://companiesmarketcap.com/digital-realty/sec-reports-10q/0001104659-26-120710/">
          <nonnumeric name="dei:EntityCentralIndexKey">0001297996</nonnumeric>
          <nonnumeric name="dei:DocumentType">10-Q</nonnumeric>
          <nonnumeric name="dei:DocumentPeriodEndDate">2026-09-30</nonnumeric>
          <unit id="usd"><measure>iso4217:USD</measure></unit>
          <context id="c"><identifier>1297996</identifier><instant>2026-09-30</instant></context>
          <nonfraction contextref="c" unitref="usd" name="us-gaap:Assets" scale="3">56,524,515</nonfraction>
        """
        archive = "https://companiesmarketcap.com/digital-realty/sec-reports-10q/0001104659-26-120710/"
        attrs = (document.encode(), "DLR", "2026-09-30", "10-Q")
        self.assertEqual(inline(*attrs, archive_url=archive).get("Assets", end="2026-09-30"), 56524.515)
        with self.assertRaises(ValueError):
            inline(*attrs, archive_url=archive.replace("120710", "120711"))

    def test_independent_indexes_and_stale_detection(self):
        url = "https://www.sec.gov/Archives/edgar/data/1297996/000110465926120710/dlr-20260930x10q.htm"
        primary = f"""<title>Digital Realty (DLR)</title>
        <table><tr><td>10-Q</td><td><time datetime="2026-10-30">Oct 30, 2026</time></td>
        <td><time datetime="2026-09-30">Sep 30, 2026</time></td>
        <td>0001104659-26-120710</td><td><a href="{url}">SEC</a></td></tr></table>"""
        fallback = f"""<title>Digital Realty (DLR)</title>
        <table><tr data-periodic="1"><td>10-Q</td><td>2026-10-30</td>
        <td>2026-09-30</td><td><a href="{url}">SEC</a></td></tr></table>"""
        expected = filing_index("DLR", fallback)
        self.assertEqual(filing_index("DLR", primary, dataknobs=True), expected)
        for bad in (primary.replace("1297996", "1494877"), primary.replace("-120710", "-999999"),
                    primary.replace("2026-09-30", "2026-09-29")):
            with self.assertRaises(ValueError):
                filing_index("DLR", bad, dataknobs=True)
        client = Mock()
        client.read.side_effect = [primary, ConnectionError("offline"), fallback, primary, fallback]
        first = "https://stocks-agent.dataknobs.com/sec-filings/DLR"
        second = "https://fundamentalfinance.com/companies/DLR"
        self.assertEqual(public_index(client, "DLR", "2026-09-30"), (expected, first))
        self.assertEqual(client.read.call_count, 1)
        self.assertEqual(public_index(client, "DLR", "2026-09-30"), (expected, second))
        self.assertEqual(client.read.call_count, 3)
        with self.assertRaises(ValueError):
            public_index(client, "DLR", "2026-12-31")
        saved = {"ticker": "DLR", "ytd": [{"end": "2026-09-30"}],
                 "reports": {"2026-09-30": {"form": "10-Q"}}}
        client.read.side_effect = [primary, ConnectionError("offline"), fallback]
        for url in [first, second]:
            saved, updated = refresh_one(saved, client, providers=[("mirror", archive)])
            self.assertFalse(updated)
            self.assertEqual(saved["check"]["indexUrl"], url)
        saved, _ = refresh_one(saved, client, providers=[("mirror", blocked)])
        self.assertNotIn("indexUrl", saved["check"])
        self.assertEqual(saved["check"]["status"], "unavailable")

    def test_unreachable_index_does_not_stall_other_issuers(self):
        client = Client()
        with patch.object(client.opener, "open", side_effect=TimeoutError()), patch("reports.common.time.sleep"):
            with self.assertRaises(TimeoutError):
                client.read("https://stocks-agent.dataknobs.com/sec-filings/AVGO")
            with self.assertRaises(ConnectionError):
                client.read("https://stocks-agent.dataknobs.com/sec-filings/DLR")
            self.assertEqual(client.opener.open.call_count, 2)
            self.assertEqual(client.denied, {"stocks-agent.dataknobs.com"})

    def test_filing_upgrade_and_quarantine(self):
        formal = copy.deepcopy(COMPANIES["AMZN"])
        end = formal["balance"]["asOf"]
        formal["reports"][end]["form"] = "10-K" if fiscal(end, 12) == 4 else "10-Q"
        provisional = copy.deepcopy(formal)
        provisional["reports"][end] = {"url": "https://ir.aboutamazon.com/", "form": "IR",
                                       "filed": formal["reports"][end]["filed"]}
        for corrupt in ("cash", "assets", "equity"):
            broken = candidate(formal)
            broken["balance"][corrupt] += 1
            result, changed = refresh_one(provisional, None, providers=[("mirror", lambda *_: [broken])])
            self.assertFalse(changed)
            self.assertEqual(result["check"]["status"], "review")
            self.assertEqual(result["reports"], provisional["reports"])
        result, changed = refresh_one(provisional, None, providers=[
            ("issuer", lambda *_: [candidate(provisional)]), ("mirror", lambda *_: [candidate(formal)])])
        self.assertTrue(changed)
        self.assertEqual(result["reports"], formal["reports"])
        self.assertEqual(result["ytd"], formal["ytd"])
        self.assertFalse(apply_report(result, candidate(provisional)))

    def test_international_indexes(self):
        soft = '<a href="/media/Project/sbg/sbg/pdf/ir/financials/financial_reports/financial-report_q4fy2025_01_en.pdf">'
        self.assertIn("2026-03-31", softbank_index(soft))
        nb = {"quarter": {"__typename": "ir_financials", "title": "Q3 2026", "date": "2026-11-12",
                          "year": 2026, "attachments": [{"__ref": "slides"}, {"__ref": "release"}]},
              "slides": {"title": "Letter to shareholders"}, "release": {"title": "Earnings release",
                         "file": {"__ref": "pdf"}}, "pdf": {"id": "a" * 36, "filename_download": "Q3 2026.pdf"}}
        link = nebius_index('"__APOLLO_STATE__":' + json.dumps(nb))["2026-09-30"]
        self.assertTrue(link[0].endswith("/Q3%202026.pdf"))
        self.assertEqual(link[1], "2026-11-12")

    def test_spacex_signed_filing_supersedes_existing_bulletin(self):
        previous = {"ticker": "SPCX", "ytd": [{"end": "2026-09-30"}],
                    "reports": {"2026-09-30": {"form": "IR"}}}
        docs = [{"DocumentCategory": "news", "DocumentPath": "https://s21.q4cdn.com/184289198/release.pdf"},
                {"DocumentCategory": "filing", "DocumentPath": "https://s21.q4cdn.com/184289198/signed.pdf"}]
        sample = {"ReportTitle": "Third Quarter 2026", "ReportDate": "10/20/2026", "Documents": docs}
        class Index:
            def json(self, _):
                return {"GetFinancialReportListResult": [sample]}
        with patch("reports.releases.spacex_filing", return_value="signed") as read:
            client = Index()
            self.assertEqual(list(quarterly_pdfs(client, previous)), ["signed"])
            read.assert_called_once_with(client, "2026-09-30", docs[1]["DocumentPath"])
            previous["reports"]["2026-09-30"]["form"] = "10-Q"
            self.assertFalse(list(quarterly_pdfs(client, previous)))
        annual = """FORM 10-K SpaceX in millions December 31, 2025 2024 2023 Revenue 51 24 17 Costs and expenses
        Net cash provided by operating activities 20 10 5 Purchases of property, plant, and equipment (9) (6) (4)
        Cash and cash equivalents 7 6 Total current assets 18 12 Total current liabilities 12 10 Total assets 42 32
        Total liabilities 21 17 Total shareholders’ equity 21 15"""
        flow = spacex(" ".join(annual.split()), "2026-02-20", docs[1]["DocumentPath"])["flow"]
        self.assertEqual((flow["revenue"], flow["ocf"], flow["capex"]), (51, 20, 9))

    def test_amazon_chooses_ytd_not_trailing(self):
        rows = {"In millions": "", "Three Months Ended September 30, Nine Months Ended September 30,": "",
                "2025": "2026 2025 2026", "Total net sales": "1 2 3 4",
                "Net cash provided by (used in) operating activities": "5 6 7 8 9 10",
                "Purchases of property and equipment": "(11) (12) (13) (14) (15) (16)",
                "Cash and cash equivalents": "1 2", "Total current assets": "4 5",
                "Total current liabilities": "1 2", "Long-term lease liabilities": "1 2",
                "Long-term debt": "1 2", "Other long-term liabilities": "1 2",
                "Total assets": "12 14", "Total stockholders' equity": "8 6"}
        text = "<table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows.items()) + "</table>"
        flow = table_statement(COMPANIES["AMZN"], parse_html(text), "2026-10-29", "https://ir.aboutamazon.com/")["flow"]
        self.assertEqual((flow["revenue"], flow["ocf"], flow["capex"]), (4, 8, 14))
        with self.assertRaises(ValueError):
            table_statement(COMPANIES["AMZN"], parse_html(text.replace("Nine Months", "Six Months")),
                            "2026-10-29", "https://ir.aboutamazon.com/")


if __name__ == "__main__":
    with contextlib.redirect_stdout(io.StringIO()):
        unittest.main()
