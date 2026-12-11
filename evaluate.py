"""Evaluate the five assignment cases. Print JSON or use --out FILE."""
import argparse
import json
from pathlib import Path
from triage import SAMPLES, run

# Reference labels/observations come from assignment section 7, independently of the rule engine.
REFERENCE = [
    ("Manual review", "Possibly covered", {"third-party contact", "third-party evidence"}, set(),
     "Request third-party contacts and evidence. A single earlier claim does not establish a suspicious pattern."),
    ("Rejection review", "Not covered", set(), {"Recorded exclusion: illegal racing"},
     "The confirmed racing exclusion takes priority over the incomplete checklist; an officer must verify it."),
    ("Manual review", "Possibly covered", {"police report"}, set(),
     "Theft is potentially covered. The claim form and registration alone do not satisfy the theft checklist."),
    ("Fraud review", "Cannot determine", set(), {"Repeated claims reported", "Severe damage with weak evidence"},
     "Specialist review is appropriate. Four claims and a poor photo are signals, not proof of fraud."),
    ("Manual review", "Possibly covered", {"Reason for late submission"}, {"Late filing; valid reason unverified"},
     "The 45-day interval triggers rule 2. The absence of a stated reason leaves validity unresolved."),
]
FIELDS = {"Claim Summary","Initial Coverage Assessment","Missing Information","Risk Flags",
          "Recommended Routing","Reasoning","Confidence Level"}


def evaluate(provider):
    items = []
    for sample, (route, coverage, missing, flags, assessment) in zip(SAMPLES, REFERENCE):
        case = sample["case"]
        result = run(case, provider)
        o = result["output"]
        checks = {"route": o["Recommended Routing"] == route,
                  "coverage": o["Initial Coverage Assessment"] == coverage,
                  "critical_missing": missing.issubset(o["Missing Information"]),
                  "critical_flags": flags.issubset(o["Risk Flags"]),
                  "seven_fields": set(o) == FIELDS,
                  "flags_clear_when_expected": bool(flags) or not o["Risk Flags"]}
        if case["claim_id"] == "MC-005":
            checks["explains_uncertainty"] = "45 days" in result["rule_reason"] and "reason" in result["rule_reason"].lower()
        ok = all(checks.values())
        items.append({"input":case, "result":result,"expected_route":route,"checks":checks,
                      "assessment":("Matches the checked criteria. " if ok else "Mismatch; investigate. ") + assessment,
                      "ai_prose_review":"Requires human review." if result["mode"] == "rules + AI draft"
                                        else "No live model draft in this result."})
    return {"provider_requested":provider, "cases":len(items),
            "routes_matched":sum(i["checks"]["route"] for i in items),
            "all_checked_criteria_passed":sum(all(i["checks"].values()) for i in items),
            "ai_drafts_received":sum(i["result"]["mode"] == "rules + AI draft" for i in items),
            "results":items}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("rules","openai","ollama"), default="rules")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = evaluate(args.provider)
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    else:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    if report["all_checked_criteria_passed"] < report["cases"] or (
            args.provider != "rules" and report["ai_drafts_received"] < report["cases"]):
        raise SystemExit(1)

