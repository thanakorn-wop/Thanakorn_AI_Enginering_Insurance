"""Policy-grounded first-pass triage for synthetic motor claims (Python 3.10+)."""
import json
import os
from datetime import date
from http.client import HTTPException
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
POLICY = json.loads((ROOT / "policy.json").read_text(encoding="utf-8"))
SAMPLES = json.loads((ROOT / "samples.json").read_text(encoding="utf-8"))
PROMPT = (ROOT / "prompt.txt").read_text(encoding="utf-8").strip()
DOCS = POLICY["base_documents"] + sum(POLICY["conditional_documents"].values(), [])
ROUTING_REASON = {
    "Manual review": "unclear coverage, incomplete documents, or conflicting information",
    "Standard processing": "clear covered event, complete documents, no risk flags",
    "Fraud review": "suspicious pattern, inconsistent story, repeated claims, or severe damage with weak evidence",
    "Rejection review": "clear exclusion applies",
}
OBS = {
    "third_party": "Third party involved",
    "repeated_claims": "Repeated claims reported",
    "severe_damage": "Severe damage reported",
    "weak_evidence": "Weak evidence",
    "inconsistent_story": "Materially inconsistent account identified",
    "suspicious_pattern": "Specific suspicious pattern identified",
    "conflicting_info": "Conflicting information requires clarification",
}
LIMITS = {"claim_id": 80, "customer": 100, "vehicle": 120, "incident_date": 10,
          "submitted_date": 10, "description": 4000, "history": 600, "late_reason": 500}


def validate(raw):
    if not isinstance(raw, dict):
        raise ValueError("Claim must be a JSON object.")
    known = set(LIMITS) | {"event", "documents", "observations", "exclusion", "late_status"}
    if set(raw) - known:
        raise ValueError("Unknown claim field. Use the sample input format.")
    case = {}
    for field, limit in LIMITS.items():
        value = raw.get(field, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Invalid {field} (maximum {limit} characters).")
        case[field] = value.strip()
    if not case["claim_id"] or not case["description"]:
        raise ValueError("Enter a claim ID and incident description.")
    for field in ("incident_date", "submitted_date"):
        if case[field]:
            try:
                day = date.fromisoformat(case[field])
                if day.isoformat() != case[field]:
                    raise ValueError()
            except ValueError:
                raise ValueError(f"{field} must be YYYY-MM-DD.") from None
    choices = {"event": (["unknown"] + POLICY["events"], "unknown"),
               "exclusion": ([""] + POLICY["exclusions"], ""),
               "late_status": (["unverified", "valid", "no_valid_reason"], "unverified")}
    for name, (allowed, default) in choices.items():
        value = raw.get(name, default)
        if value not in allowed:
            raise ValueError(f"Unknown {name}.")
        case[name] = value
    for field, allowed in (("documents", DOCS), ("observations", OBS)):
        value = raw.get(field, [])
        if not isinstance(value, list) or any(not isinstance(v, str) or v not in allowed for v in value):
            raise ValueError(f"Unknown value in {field}.")
        case[field] = list(dict.fromkeys(value))
    if case["late_status"] == "valid" and not case["late_reason"]:
        raise ValueError("Record the valid reason verified by the officer.")
    return case


def apply_rules(case):
    event, obs = case["event"], set(case["observations"])
    required = list(POLICY["base_documents"])
    if event == "theft":
        required.extend(POLICY["conditional_documents"]["theft"])
    if event == "third-party damage" or "third_party" in obs:
        required.extend(POLICY["conditional_documents"]["third-party damage"])
    missing = [d for d in required if d not in case["documents"]]
    if event == "unknown":
        missing.append("Confirmation of incident type")
    for key, label in (("incident_date", "Incident date"), ("submitted_date", "Claim submitted date"),
                       ("history", "Customer claim history")):
        if not case[key]:
            missing.append(label)
    flags = [OBS[o] for o in OBS if o in obs and o not in ("third_party", "severe_damage")]
    if "severe_damage" in obs and "weak_evidence" in obs:
        flags.append("Severe damage with weak evidence")
    fraud_signal = bool(obs & {"repeated_claims", "inconsistent_story", "suspicious_pattern"}) or (
        {"weak_evidence", "severe_damage"} <= obs)
    exclusion = case["exclusion"]
    late_note = ""
    late_unresolved = False
    if case["incident_date"] and case["submitted_date"]:
        days = (date.fromisoformat(case["submitted_date"]) - date.fromisoformat(case["incident_date"])).days
        if days < 0:
            flags.append("Submission date precedes incident date")
        if days > 30:
            late_note = f"Filed {days} days after the incident."
            if case["late_status"] == "no_valid_reason":
                exclusion = exclusion or "filing after 30 days with no valid reason (officer verified)"
            elif case["late_status"] == "unverified":
                flags.append("Late filing; valid reason unverified")
                missing.append("Verification of late submission reason" if case["late_reason"]
                               else "Reason for late submission")
                late_unresolved = True
            else:
                late_note += " An officer recorded a valid reason, so the late-filing exclusion does not apply."
    rules = [1, 3, 4]
    if late_note or exclusion:
        rules.insert(1, 2)
    if exclusion:
        flags.append("Recorded exclusion: " + exclusion)
        assessment, route, confidence = "Not covered", "Rejection review", "High"
        reason = f"The recorded exclusion ({exclusion}) matches rule 2. Route for an officer to verify under rule 4."
    elif fraud_signal:
        assessment, route, confidence = "Cannot determine", "Fraud review", "Medium"
        reason = "Rule 4 calls for specialist review of the recorded signals: " + ", ".join(flags) + ". An officer must verify the evidence."
    elif missing or flags:
        assessment = "Cannot determine" if event == "unknown" else "Possibly covered"
        route, confidence = "Manual review", "Low" if event == "unknown" else "Medium"
        reason = ("Rule 1 lists this event as covered." if event != "unknown" else
                  "The information provided does not establish a covered event under rule 1.")
        if missing:
            reason += " The officer should obtain or confirm: " + ", ".join(missing) + "."
        if late_unresolved:
            reason += " Rule 2 requires an assessment of the reason for delay before applying the exclusion."
        if flags and not late_unresolved:
            reason += " Verify the flagged information."
        reason += " Rule 4 directs the case to manual review."
    else:
        assessment, route, confidence = "Likely covered", "Standard processing", "High"
        reason = "The event matches rule 1, the rule 3 checklist is complete and there are no recorded risk flags. Rule 4 supports standard processing."
    if late_note:
        reason = late_note + " " + reason
    output = {"Claim Summary": case["description"], "Initial Coverage Assessment": assessment,
              "Missing Information": missing, "Risk Flags": flags, "Recommended Routing": route,
              "Reasoning": reason, "Confidence Level": confidence}
    return output, rules


def make_messages(case, output, rules):
    facts = {k: v for k, v in case.items() if k not in ("customer", "claim_id", "vehicle")}
    return [{"role": "system", "content": PROMPT + "\nPolicy:\n" + json.dumps(POLICY["rules"])},
            {"role": "user", "content": json.dumps({"case_facts": facts, "rule_output": output,
                                                    "applicable_rule_ids": rules}, ensure_ascii=False)}]


def generate(messages, provider, allowed_rules):
    if provider == "openai":
        key = os.getenv("OPENAI_API_KEY")
        model = os.getenv("OPENAI_MODEL") or "gpt-4o-mini"
        if not key:
            raise ValueError("Set OPENAI_API_KEY to enable OpenAI.")
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {key}"}
        options = {"response_format": {"type": "json_object"}}
    else:
        model = os.getenv("OLLAMA_MODEL")
        if not model:
            raise ValueError("Set OLLAMA_MODEL to an installed local model.")
        url = "http://127.0.0.1:11434/api/chat"
        headers, options = {}, {"stream": False, "format": "json"}
    payload = {"model": model, "messages": messages, **options}
    req = Request(url, data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json", **headers})
    with urlopen(req, timeout=45) as response:
        raw = json.loads(response.read(262145))
    message = raw["choices"][0]["message"] if provider == "openai" else raw["message"]
    draft = json.loads(message["content"])
    if not isinstance(draft, dict) or set(draft) != {"summary", "explanation", "rule_ids"}:
        raise ValueError("Model returned an invalid draft schema.")
    for key in ("summary", "explanation"):
        if not isinstance(draft[key], str) or not 1 <= len(draft[key].strip()) <= 1200:
            raise ValueError("Model returned invalid draft text.")
    refs = draft["rule_ids"]
    if not isinstance(refs, list) or not refs or any(type(i) is not int or i not in allowed_rules for i in refs):
        raise ValueError("Model returned invalid policy references.")
    return draft, model


def run(raw, provider="rules"):
    if provider not in ("rules", "openai", "ollama"):
        raise ValueError("Unknown provider.")
    start = perf_counter()
    case = validate(raw)
    output, rules = apply_rules(case)
    record = {"claim_id": case["claim_id"], "policy_version": POLICY["version"],
              "provider_requested": provider, "mode": "rules", "rule_ids": rules,
              "rule_reason": output["Reasoning"], "output": output}
    if provider != "rules":
        try:
            draft, model = generate(make_messages(case, output, rules), provider, rules)
            output["Claim Summary"] = draft["summary"].strip()
            output["Reasoning"] = draft["explanation"].strip()
            record.update(mode="rules + AI draft", model=model, ai_rule_ids=draft["rule_ids"])
        except HTTPError as err:
            record["notice"] = f"HTTP {err.code}. "
            if err.code == 429:
                hints = {
                    "credit_balance_exhausted": "เครดิต API หมด ตรวจยอดในหน้า Billing",
                    "insufficient_quota": "ตรวจเครดิตและวงเงินของบัญชี API",
                    "organization_spend_limit_exceeded": "ตรวจวงเงินขององค์กร",
                    "project_spend_limit_exceeded": "ตรวจวงเงินของโปรเจกต์",
                    "api_key_spend_limit_exceeded": "ตรวจวงเงินของ API key",
                    "organization_usage_limit_exceeded": "ตรวจขีดจำกัดการใช้งานขององค์กร",
                    "rate_limit_exceeded": "เว้นระยะก่อนลองใหม่",
                    "rate_limit_error": "เว้นระยะก่อนลองใหม่",
                    "slow_down": "เว้นระยะก่อนลองใหม่",
                }
                try:
                    detail = json.loads(err.read(8192))["error"]
                    code = next((v for v in (detail.get("code"), detail.get("type"))
                                 if isinstance(v, str) and v in hints), None)
                except (ValueError, TypeError, KeyError, AttributeError, OSError, HTTPException):
                    code = None
                record["notice"] += (f"{code} · {hints[code]}" if code else
                                     "ผู้ให้บริการไม่ได้ระบุสาเหตุย่อยที่รู้จัก ตรวจโควตาและอัตราการเรียก API")
                delay = (err.headers or {}).get("Retry-After", "")
                if code in {"rate_limit_exceeded", "rate_limit_error", "slow_down"} and delay.isdecimal():
                    record["notice"] += f" (รอ {delay} วินาที)"
            else:
                record["notice"] += "Check provider access, model and configuration."
            err.close()
        except (TimeoutError, URLError, HTTPException, OSError):
            record["notice"] = "Model service unavailable or timed out."
        except (ValueError, TypeError, KeyError, IndexError) as err:
            config_errors = ("Set OPENAI_API_KEY to enable OpenAI.", "Set OLLAMA_MODEL to an installed local model.")
            record["notice"] = str(err) if str(err) in config_errors else "Model response failed validation."
        if "notice" in record:
            record["mode"] = "rules fallback"
    if record["mode"] in ("rules", "rules fallback"):
        output["Reasoning"] = ROUTING_REASON[output["Recommended Routing"]]
    record["elapsed_ms"] = round((perf_counter() - start) * 1000, 1)
    return record

