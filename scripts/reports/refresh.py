"""Prepare a per-issuer candidate; never let a failed source corrupt a saved series."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile

from .common import CIKS, Client, PendingReport, REGISTRY, ReviewRequired, TODAY, fiscal, require, serial
from .edgar import INDEX, issuer, sec
from .international import international
from .archive import archive
from .releases import releases

DATA = Path("ui/financials.json")
SOURCES = {**{t: releases for t in CIKS}, **{t: issuer for t in INDEX if t in CIKS},
           "SFTBY": international, "NBIS": international, "DLR": archive}
FORMAL = {"10-Q", "10-K"}


def match_universe(data, entities):
    ids = [c["ticker"] for c in data["companies"]]
    require(len(ids) == len(set(ids)) == len(entities) == 16 and
            set(ids) == {e["id"] for e in entities} == set(SOURCES),
            "coverage mismatch: financials vs site vs collectors")


def apply_report(company, candidate):
    flow = candidate["flow"]
    end = flow["end"]
    filing = candidate["filing"]
    old = company["ytd"][-1]
    diff = serial(end) - serial(old["end"])
    require(diff in (0, 3), "missing or out-of-order reporting period")
    require(candidate["balance"]["asOf"] == end == flow["ref"], "balance / flow date mismatch")
    prior = candidate.get("prior")
    if prior:
        original = next((r for r in company["ytd"] if r["end"] == prior["end"]), None)
        if original and any(original[k] != prior[k] for k in ("revenue", "ocf", "capex")):
            raise ReviewRequired("revised comparative column requires review")
    if diff == 0:
        require(end == old["end"], "period end conflict")
        previous = company["reports"][end]
        if any(flow[k] != old[k] for k in ("revenue", "ocf", "capex")):
            raise ReviewRequired("revised figures require review")
        if previous["form"] != "IR" or filing["form"] not in FORMAL:
            return False
        if any(candidate["balance"][k] != company["balance"][k] for k in ("cash", "assets", "equity")):
            raise ReviewRequired("formal and preliminary balances disagree")
        company["ytd"][-1] = flow
    else:
        q = fiscal(end, company["yearEnd"])
        if q > 1:
            require(flow["revenue"] > old["revenue"] and flow["capex"] >= old["capex"],
                    "YTD reset outside fiscal Q1")
        require(filing["filed"] >= company["reports"][old["ref"]]["filed"], "filing date regression")
        company["ytd"].append(flow)
    company["reports"][end] = filing
    company["balance"] = candidate["balance"]
    # Independently dated. A new report need not contain a complete maturity table.
    maturity = candidate.get("maturity")
    if maturity:
        require(maturity["asOf"] == end and len(maturity["amounts"]) == 6 and
                all(v >= 0 for v in maturity["amounts"]) and
                abs(sum(maturity["amounts"]) - maturity["total"]) < .0001, "debt mismatch")
        company["maturity"] = maturity
    return True


def refresh_one(saved, client, today=TODAY, providers=None):
    ticker = saved["ticker"]
    if providers is None:
        providers = ([("sec", sec)] if ticker in CIKS else []) + [
            ("mirror" if ticker == "DLR" else "issuer", SOURCES[ticker])]
        if ticker != "DLR" and REGISTRY[ticker].get("archive"):
            providers.append(("mirror", archive))
    result = copy.deepcopy(saved)
    last = saved.get("check", {}).get("lastSuccess")
    source = None
    index_url = None
    reason = "unavailable"
    changed = False
    newest = serial(saved["ytd"][-1]["end"])
    for name, provider in providers:
        if name == "mirror" and source and newest <= serial(result["ytd"][-1]["end"]):
            # No third-party fetch if an up-to-date formal report is already available.
            if result["reports"][result["ytd"][-1]["ref"]]["form"] in FORMAL:
                break
        try:
            draft = copy.deepcopy(result)
            updated = False
            candidates = provider(client, draft)
            for candidate in candidates:
                # An earnings bulletin can precede its 10-Q/10-K. Never
                # replace a confirmed filing with a less precise bulletin.
                if candidate["flow"]["end"] < draft["ytd"][-1]["end"]:
                    continue
                newest = max(newest, serial(candidate["flow"]["end"]))
                updated |= apply_report(draft, candidate)
            if source is None or updated:
                result, source = draft, name
                index_url = getattr(candidates, "index_url", None)
                changed |= updated
            if name == "sec" and updated:
                break
        except Exception as error:
            print(f"{ticker} {name}: {type(error).__name__}: {str(error)[:145]}", flush=True)
            if isinstance(error, (ValueError, KeyError, TypeError, IndexError)):
                reason = "review"
                if isinstance(error, PendingReport):
                    newest = max(newest, serial(error.end))
                if isinstance(error, ReviewRequired):
                    source = None
                    changed = False
                    result = copy.deepcopy(saved)
                    break
    # A working but lagging fallback must not mask a failed newer filing.
    if newest > serial(result["ytd"][-1]["end"]):
        result, changed, source, reason = copy.deepcopy(saved), False, None, "review"
    check = dict(date=today, status="ok" if source else reason, source=source,
                 lastSuccess=today if source else last)
    if source == "mirror" and index_url:
        check["indexUrl"] = index_url
    if changed:
        check["updated"] = today
    elif saved.get("check", {}).get("updated"):
        check["updated"] = saved["check"]["updated"]
    result["check"] = check
    print(ticker, check["status"], source or "-", result["ytd"][-1]["end"],
          "updated" if changed else "retained", flush=True)
    return result, changed


def validate(data):
    """Share accounting and URL rules with the build, including per-issuer quarantine."""
    return subprocess.run(
        ["node", "--input-type=module", "-e",
         "import {verify} from './ui/financial-model.ts';"
         "import {readFileSync} from 'node:fs'; verify(JSON.parse(readFileSync(0,'utf8')))"],
        input=json.dumps(data, allow_nan=False), text=True, capture_output=True, check=True)


def refresh(data, entities, client, today=TODAY):
    match_universe(data, entities)
    validate(data)
    result = copy.deepcopy(data)
    for i, company in enumerate(data["companies"]):
        checked, changed = refresh_one(company, client, today)
        result["companies"][i] = checked
        if changed:
            version = result["reviewed"]
            result["reviewed"] = today
            try:
                validate(result)
            except (subprocess.CalledProcessError, ValueError) as exc:
                warning = getattr(exc, "stderr", "") or str(exc)
                print("::warning::" + company["ticker"] + " kept its last report. " +
                      " ".join(warning.split())[:350])
                result["reviewed"] = version
                rejected = copy.deepcopy(company)
                rejected["check"].pop("indexUrl", None)
                rejected["check"].update(date=today, status="review", source=None)
                result["companies"][i] = rejected
    return result


def save(data, path=DATA):
    validate(data)
    content = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if path.read_text() == content:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    temp = Path(tmp.name)
    temp.chmod(0o644)
    temp.replace(path)


def main():
    data = json.loads(DATA.read_text())
    entities = json.loads(Path("seed.json").read_text())["entities"]
    result = refresh(data, entities, Client())
    save(result)
    failed = [c["ticker"] for c in result["companies"] if c["check"]["status"] != "ok"]
    print(f"Checked {len(entities) - len(failed)}/{len(entities)} companies.")
    if failed:
        print("::warning::Financials kept at the previous verified period for " + ", ".join(failed))
