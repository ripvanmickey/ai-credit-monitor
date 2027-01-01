"""Online integration check. Rebuild the newest available quarter without writing files."""
import copy
import json
from pathlib import Path

from reports.common import Client, TODAY, require
from reports.refresh import DATA, match_universe, refresh_one, validate


def main():
    baseline = json.loads(DATA.read_text())
    match_universe(baseline, json.loads(Path("seed.json").read_text())["entities"])
    validate(baseline)
    client = Client()
    errors = []
    for idx, original in enumerate(baseline["companies"]):
        ticker = original["ticker"]
        previous = copy.deepcopy(original)
        row = previous["ytd"].pop()
        end = row["end"]
        # Leave the earlier flows intact, including explicitly sourced comparatives.
        del previous["reports"][end]
        previous["balance"] = {"asOf": previous["ytd"][-1]["end"]}
        if previous.get("maturity", {}).get("asOf") == end:
            del previous["maturity"]
        try:
            rebuilt, changed = refresh_one(previous, client)
            require(changed and rebuilt["check"]["status"] == "ok", "no report retrieved")
            require(rebuilt["balance"]["asOf"] == end, "different period, refresh the snapshot first")
            require(rebuilt["ytd"][:-1] == previous["ytd"], "history changed")
            sample = copy.deepcopy(baseline)
            sample["reviewed"] = TODAY
            sample["companies"][idx] = rebuilt
            validate(sample)
            rounded = "via" in rebuilt["reports"][end] or "via" in original["reports"][end]
            tolerance = .50001 if rounded else .00001
            deltas = {k: round(rebuilt["ytd"][-1][k] - row[k], 3) for k in ("revenue", "ocf", "capex")}
            deltas["cash"] = round(rebuilt["balance"]["cash"] - original["balance"]["cash"], 3)
            require(max(map(abs, deltas.values())) <= tolerance, f"unexpected difference {deltas}")
            print(ticker, end, "rounded" if rounded else "exact", deltas, flush=True)
        except Exception as exc:
            errors.append(ticker)
            print(ticker, "FAIL", (getattr(exc, "stderr", "") or str(exc))[:360], flush=True)
    count = len(baseline["companies"])
    print(f"Replayed {count - len(errors)}/{count} issuers. No changes written.")
    if errors:
        raise SystemExit("Check " + ", ".join(errors))


if __name__ == "__main__":
    main()
