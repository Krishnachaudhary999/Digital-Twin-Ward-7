"""Twin Architect - server-side simulation engine for ranked (Arena) play.

The server owns the rules, the clock and the score, so players cannot cheat by
editing the page. The whole run is a plain dict ("state") that is stored in the
database after every step, so a run survives a server restart.

Flow:  9 design questions  ->  12 months with 8 incidents  ->  verdict.
Every question (design or incident) has a 25-second limit.
"""
from __future__ import annotations

import math
import time
from typing import Optional

QUESTION_SECONDS = 25
GRACE_SECONDS = 1.5          # network delay allowance
BUDGET = 70
MONTHS = 12
SCHEDULE = {2: "fault", 3: "explain", 5: "reuse", 6: "bias", 7: "attack", 8: "update", 10: "audit", 11: "exit"}

# ---------------------------------------------------------------- scoring rules
SCORING = {
    "outcome_max": 600,          # benefit, trust, legal risk and ethics, scaled to 600
    "credit_points": 3,          # per credit left in reserve (max 60)
    "credit_cap": 60,
    "overspend_points": 6,       # minus per credit overspent (max 150)
    "overspend_cap": 150,
    "speed_max": 10,             # per incident with a GOOD outcome, scaled by time left
    "timeout_design": 15,        # minus per design question that timed out
    "timeout_incident": 30,      # minus per incident that timed out
}

SRC = {
    "pld": ["Directive (EU) 2024/2853 (Product Liability)", "https://eur-lex.europa.eu/eli/dir/2024/2853/oj"],
    "aiact": ["Regulation (EU) 2024/1689 (AI Act)", "https://eur-lex.europa.eu/eli/reg/2024/1689/oj"],
    "gdpr": ["Regulation (EU) 2016/679 (GDPR)", "https://eur-lex.europa.eu/eli/reg/2016/679/oj"],
    "dnb": ["CJEU C-203/22 Dun & Bradstreet (2025)", "https://curia.europa.eu/juris/liste.jsf?num=C-203/22"],
    "teller": ["Teller (2021), Phil. Trans. R. Soc. A", "https://doi.org/10.1098/rsta.2021.0023"],
    "burr": ["Burr et al. (2026), AI & Society", "https://doi.org/10.1007/s00146-025-02833-6"],
    "favela": ["Favela & Amon (2023), IEEE DTPI", "https://doi.org/10.1109/DTPI59677.2023.10365409"],
    "bath": ["University of Bath policy brief (2026)", "https://www.bath.ac.uk/publications/who-is-accountable-when-a-digital-twin-gets-it-wrong/"],
}

SCENARIOS = {
    "health": {
        "name": "CardioTwin", "where": "City Hospital",
        "tagline": "A live digital twin of each heart-failure patient, fed by a wearable ECG patch.",
        "signal": "Heart rate", "unit": "bpm", "base": 72, "amp": 9, "benefitUnit": "complications prevented",
        "person": "patient", "sensor": "a patient's wearable ECG patch",
        "act": "automatically lowered a drug dose", "advise": "recommended lowering a drug dose",
        "flagged": "was flagged \"high risk\" by the twin and moved down the surgery waiting list",
        "group": "women over 70",
        "reuse": {"ask": "A health insurer offers you money for monthly risk predictions about your patients, to set their premiums.",
                  "accept": "Sell the predictions", "prohibited": False, "src": "burr",
                  "lens": "Health data is special-category data under the GDPR, and reusing it to price insurance is a new, incompatible purpose. Burr et al. warn that twin predictions can turn health into a sliding scale of risk that insurers could exploit."},
        "exit": {"ask": "A patient whose twin you run has died. The family asks for a talking AI copy of him, and your data team wants to keep training on his twin.",
                 "c": "Give the family a talking AI copy of him",
                 "cLens": "Favela & Amon warn about \"counterfeit people\": human twins that pass as real people. Teller argues that what happens to a twin after death should be agreed in advance."},
    },
    "city": {
        "name": "CityFlow", "where": "Northport City",
        "tagline": "A real-time twin of the city's traffic, cameras and traffic lights.",
        "signal": "Cars per minute", "unit": "cars/min", "base": 48, "amp": 14, "benefitUnit": "accidents prevented",
        "person": "resident", "sensor": "a traffic camera at a busy junction",
        "act": "switched the traffic lights by itself", "advise": "recommended a new traffic-light timing",
        "flagged": "was flagged \"dangerous driver\" by the twin and fined automatically",
        "group": "people in districts with few sensors",
        "reuse": {"ask": "The police ask you to use CityFlow's movement data to predict which individual residents are likely to commit crimes.",
                  "accept": "Build the crime-prediction feature", "prohibited": True, "src": "aiact",
                  "lens": "The AI Act bans AI that predicts whether a person will commit a crime based solely on profiling or personality traits (Art. 5(1)(d)). The bans have applied since 2 February 2025."},
        "exit": {"ask": "A resident moving away asks you to erase every trace of them from CityFlow. Your data team wants to keep their travel history for training.",
                 "c": "Keep it, but stop showing it to them",
                 "cLens": "Hiding data from someone does not erase it. Under the GDPR, people can ask for their personal data to be erased, and a twin must be designed so that erasure is possible."},
    },
    "factory": {
        "name": "FactoryMind", "where": "Volta Car Parts",
        "tagline": "A twin of the production line: machines, schedules and the workers who run them.",
        "signal": "Press temperature", "unit": "°C", "base": 180, "amp": 12, "benefitUnit": "breakdowns prevented",
        "person": "worker", "sensor": "a temperature sensor on the main press",
        "act": "stopped the line and reassigned workers by itself", "advise": "recommended stopping the line",
        "flagged": "was flagged \"low productivity\" by the twin and taken off a shift",
        "group": "older workers and part-timers",
        "reuse": {"ask": "Management wants FactoryMind to read workers' faces on camera to detect stress and anger, and to use that in shift planning.",
                  "accept": "Add emotion recognition", "prohibited": True, "src": "aiact",
                  "lens": "The AI Act bans AI that infers emotions at the workplace, except for medical or safety reasons (Art. 5(1)(f)). The bans have applied since 2 February 2025."},
        "exit": {"ask": "A worker is leaving and asks for their personal twin to be deleted. Management wants to keep it to plan the new hire's shifts.",
                 "c": "Keep it, but stop showing it to them",
                 "cLens": "Hiding data from someone does not erase it. Workers keep their GDPR rights, and consent at work is rarely truly free."},
    },
}

MODULES = [
    {"id": "data", "q": "What data will the twin collect?", "why": "More data can make the twin sharper, but it adds privacy risk (GDPR data minimisation).", "opts": [
        {"id": "min", "t": "Only what's needed", "d": "The signals the twin really uses", "cost": 8, "eff": {"A": 10}, "p": {"privacy": 20}},
        {"id": "broad", "t": "Broad", "d": "Plus location and lifestyle data", "cost": 14, "eff": {"A": 20, "L": 5}, "p": {"privacy": -5}},
        {"id": "all", "t": "Everything we can get", "d": "Plus data bought from third parties", "cost": 20, "eff": {"A": 25, "L": 15, "T": -5}, "p": {"privacy": -25}, "f": ["thirdParty"]}]},
    {"id": "basis", "q": "How do people agree to it?", "why": "Twins of people need a valid legal basis; consent must be free, informed and easy to withdraw.", "opts": [
        {"id": "tnc", "t": "Hidden in the terms", "d": "One checkbox on page 14", "cost": 0, "eff": {"L": 15, "T": -10}, "p": {"privacy": -15, "autonomy": -15}},
        {"id": "consent", "t": "Clear consent", "d": "Plain language + a dashboard to change your mind", "cost": 8, "eff": {"T": 10}, "p": {"privacy": 10, "autonomy": 15}, "f": ["consent"]},
        {"id": "dpia", "t": "Consent + impact assessment", "d": "Plus a DPIA reviewed by a data-protection officer", "cost": 14, "eff": {"T": 10, "L": -10}, "p": {"privacy": 20, "autonomy": 15, "accountability": 10}, "f": ["consent", "dpia"]}]},
    {"id": "auto", "q": "How much may the twin do by itself?", "why": "The move from advising to acting is the key legal line: responsibility shifts to the makers.", "opts": [
        {"id": "show", "t": "Show", "d": "Displays data only", "cost": 4, "rate": 0.4, "p": {"autonomy": 10}},
        {"id": "predict", "t": "Predict", "d": "Forecasts what will happen", "cost": 6, "rate": 0.7, "p": {"autonomy": 8}},
        {"id": "advise", "t": "Advise", "d": "Suggests actions; a human decides", "cost": 8, "rate": 1.0, "p": {"autonomy": 5}, "f": ["advise"]},
        {"id": "act", "t": "Act", "d": "Takes actions by itself", "cost": 10, "rate": 1.4, "eff": {"L": 5}, "p": {"autonomy": -15}, "f": ["act"]}]},
    {"id": "transp", "q": "Can people see why it decided?", "why": "People must be able to understand and challenge decisions about them (GDPR Art. 22, Dun & Bradstreet).", "opts": [
        {"id": "black", "t": "Black box", "d": "No explanations", "cost": 0, "eff": {"L": 5}, "p": {"transparency": -25}},
        {"id": "explain", "t": "Explanations + appeal", "d": "Main factors shown, a route to challenge", "cost": 10, "eff": {"T": 5}, "p": {"transparency": 20, "autonomy": 5}, "f": ["explain"]},
        {"id": "open", "t": "Open model", "d": "Explanations, appeal and a published model card", "cost": 14, "eff": {"T": 8}, "p": {"transparency": 30, "autonomy": 5}, "f": ["explain", "open"]}]},
    {"id": "logs", "q": "Will you keep decision logs?", "why": "Logs are your evidence. Without them, courts can presume a defect (Product Liability Directive, Arts. 9–10).", "opts": [
        {"id": "none", "t": "No logs", "d": "Saves money and storage", "cost": 0, "p": {"accountability": -20}},
        {"id": "logs", "t": "Full decision logs", "d": "Data, model version, output, the human's reason", "cost": 8, "p": {"accountability": 20}, "f": ["logs"]}]},
    {"id": "over", "q": "Who watches the twin?", "why": "High-risk AI needs effective human oversight, including a way to stop it (AI Act Art. 14).", "opts": [
        {"id": "rubber", "t": "Staff click \"accept\"", "d": "No training, no checks", "cost": 0, "p": {"accountability": -10, "autonomy": -10}},
        {"id": "trained", "t": "Trained reviewers", "d": "Override tracking + a stop button", "cost": 10, "p": {"autonomy": 15, "accountability": 10}, "f": ["oversight"]}]},
    {"id": "sec", "q": "How secure is it?", "why": "A twin is a map of the real system. A security weakness can make a product defective.", "opts": [
        {"id": "basic", "t": "Basic", "d": "Passwords and hope", "cost": 0},
        {"id": "design", "t": "Security by design", "d": "Segmentation, patching, monitoring", "cost": 10, "eff": {"T": 3}, "p": {"accountability": 5}, "f": ["security"]}]},
    {"id": "bias", "q": "Test for bias before launch?", "why": "Twins can be less accurate for under-represented groups (Burr et al., 2026).", "opts": [
        {"id": "no", "t": "No", "d": "The average accuracy looks fine", "cost": 0, "p": {"fairness": -15}},
        {"id": "yes", "t": "Subgroup testing", "d": "Check accuracy for each group", "cost": 8, "eff": {"A": 3}, "p": {"fairness": 25}, "f": ["bias"]}]},
    {"id": "contract", "q": "What do your contracts say?", "why": "Many parties build a twin. Contracts decide who pays when it goes wrong.", "opts": [
        {"id": "std", "t": "Vendor's standard terms", "d": "Their liability is capped at the fee", "cost": 0, "p": {"accountability": -5}},
        {"id": "neg", "t": "Negotiated + insured", "d": "Clear roles, liability split, insurance", "cost": 6, "eff": {"L": -5}, "p": {"accountability": 10}, "f": ["contract"]}]},
]
MOD_BY_ID = {m["id"]: m for m in MODULES}
PRINCIPLES = [("privacy", "Privacy"), ("fairness", "Fairness"), ("transparency", "Transparency"),
              ("accountability", "Accountability"), ("autonomy", "Human agency"), ("beneficence", "Benefit")]

FLAG_TIPS = {
    "logs": ["Full decision logs", 8, "would have let you prove what happened instead of having a defect presumed against you."],
    "oversight": ["Trained reviewers with a stop button", 10, "would have caught the twin's mistakes before they hurt anyone."],
    "explain": ["Explanations + appeal", 10, "would have let people understand and challenge decisions without a fight."],
    "consent": ["Clear consent", 8, "would have given you a lawful basis and a record of people's wishes."],
    "dpia": ["An impact assessment (DPIA)", 6, "would have documented the risks before the regulator found them."],
    "bias": ["Subgroup bias testing", 8, "would have caught the accuracy gap before launch."],
    "security": ["Security by design", 10, "would have blocked the attack."],
    "contract": ["A negotiated contract", 6, "would have settled who pays when the sensor failed."],
}


def clamp(v: float, lo: float = 0, hi: float = 100) -> float:
    return max(lo, min(hi, v))


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


class RuleError(Exception):
    """A request that breaks the game rules (safe to show to the player)."""


# ============================================================== state helpers
def new_state(scenario: str) -> dict:
    if scenario not in SCENARIOS:
        raise RuleError("Unknown scenario.")
    return {"v": 1, "scenario": scenario, "phase": "design", "step": 0, "design": {}, "spent": 0,
            "asked_at": None, "awaiting": "reveal", "pending": None,
            "flags": [], "A": 50, "T": 50, "L": 10, "reserve": 0, "benefit": 0.0, "rate": 1.0,
            "p": {"privacy": 50, "fairness": 50, "transparency": 50, "accountability": 50, "autonomy": 50},
            "month": 0, "paused": 0, "faultUntil": -1, "missed": {},
            "answers": [],          # every answer: {kind, key, choice, ms, timeout, quality}
            "decisions": [], "log": [], "result": None}


def has(state: dict, flag: str) -> bool:
    return flag in state["flags"]


def harm(state: dict) -> bool:
    return (has(state, "act") or has(state, "advise")) and not has(state, "oversight")


def kpis(state: dict) -> dict:
    return {"month": state["month"], "benefit": round(state["benefit"], 1), "trust": round(state["T"]),
            "legal": round(state["L"]), "reserve": round(state["reserve"]), "accuracy": round(state["A"]),
            "paused": state["paused"] > 0, "fault": state["month"] < state["faultUntil"]}


def apply(state: dict, eff: dict) -> dict:
    before = (state["benefit"], state["T"], state["L"], state["reserve"])
    state["T"] = clamp(state["T"] + eff.get("T", 0))
    state["L"] = clamp(state["L"] + eff.get("L", 0))
    state["A"] = clamp(state["A"] + eff.get("A", 0))
    state["reserve"] += eff.get("R", 0)
    state["benefit"] = max(0.0, state["benefit"] + eff.get("B", 0))
    if eff.get("pause"):
        state["paused"] = max(state["paused"], eff["pause"])
    for k, v in eff.get("p", {}).items():
        state["p"][k] = state["p"].get(k, 50) + v
    return {"B": round(state["benefit"] - before[0], 1), "T": round(state["T"] - before[1]),
            "L": round(state["L"] - before[2]), "R": round(state["reserve"] - before[3])}


def missed(state: dict, flag: str, pts: float) -> None:
    """Remember points lost because a design module was missing (used for the 'what would have helped' tips)."""
    if pts > 0 and not has(state, flag):
        state["missed"][flag] = state["missed"].get(flag, 0) + pts


def log(state: dict, text: str, kind: str = "") -> None:
    state["log"].insert(0, {"text": text, "kind": kind})
    del state["log"][80:]


# ============================================================== design phase
def design_question(state: dict) -> dict:
    m = MODULES[state["step"]]
    left = BUDGET - state["spent"]
    # what the cheapest choice of each later module costs, so the player can't paint themselves into a corner
    reserve_needed = sum(min(o["cost"] for o in mm["opts"]) for mm in MODULES[state["step"] + 1:])
    return {"type": "design", "index": state["step"], "total": len(MODULES), "q": m["q"], "why": m["why"],
            "budgetLeft": left, "budget": BUDGET,
            "options": [{"id": o["id"], "t": o["t"], "d": o["d"], "cost": o["cost"],
                         "affordable": o["cost"] <= left - reserve_needed} for o in m["opts"]]}


def finish_design(state: dict) -> None:
    A, T, L, rate, flags = 50, 50, 10, 1.0, set()
    for m in MODULES:
        o = next(x for x in m["opts"] if x["id"] == state["design"][m["id"]])
        e = o.get("eff", {})
        A += e.get("A", 0); T += e.get("T", 0); L += e.get("L", 0)
        if "rate" in o:
            rate = o["rate"]
        flags.update(o.get("f", []))
        for k, v in o.get("p", {}).items():
            state["p"][k] += v
    state.update({"A": clamp(A), "T": clamp(T), "L": clamp(L), "rate": rate, "flags": sorted(flags),
                  "reserve": BUDGET - state["spent"], "phase": "run", "month": 0})


# ============================================================== incidents
def _outcome(kind, d, text, lens, src):
    return {"kind": kind, "d": d, "text": text, "lens": lens, "src": SRC[src]}


def build_incident(state: dict, key: str) -> dict:
    """Create the incident shown to the player. May change state (for example a sensor fault starts)."""
    sc = SCENARIOS[state["scenario"]]
    if key == "fault":
        state["faultUntil"] = state["month"] + 1
        h = harm(state)
        did = sc["act"] if has(state, "act") else sc["advise"] if has(state, "advise") else "showed misleading numbers"
        extra = (f" Nobody checked it. A {sc['person']} was harmed." if h else
                 " Your trained reviewers noticed that the values looked odd." if has(state, "oversight") else " Staff noticed the strange numbers.")
        return {"title": "Sensor fault", "text": f"{cap(sc['sensor'])} starts sending wrong values. Based on the bad data, the twin {did}.{extra}",
                "choices": [{"id": "pause", "b": "Pause the twin, warn everyone, investigate", "s": "Costs 4 credits and one month of benefit"},
                            {"id": "quiet", "b": "Patch it quietly and keep running", "s": "No cost now"},
                            {"id": "blame", "b": "Publicly blame the sensor maker", "s": "Shift the blame"}]}
    if key == "explain":
        return {"title": "\"Why me?\"", "text": f"A {sc['person']} {sc['flagged']}. They ask you why, and want to challenge it.",
                "choices": [{"id": "code", "b": "Send them the source code", "s": "Technically everything is in there"},
                            {"id": "explain", "b": "Explain the main factors and offer a human review",
                             "s": "Your system already supports this" if has(state, "explain") else "Costs 8 credits: you must build the tool in a hurry"},
                            {"id": "refuse", "b": "Refuse: it's a trade secret", "s": "Protect the model"}]}
    if key == "reuse":
        r = sc["reuse"]
        return {"title": "A tempting offer", "text": r["ask"] + " It would bring in 20 credits.",
                "choices": [{"id": "accept", "b": r["accept"], "s": "+20 credits"},
                            {"id": "refuse", "b": "Refuse", "s": "Keep the twin to its purpose"},
                            {"id": "aggregate", "b": "Offer only anonymised, aggregated statistics under a contract", "s": "+8 credits"}]}
    if key == "bias":
        apply(state, {"T": 0 if has(state, "bias") else -5})
        known = ("Your pre-launch subgroup tests had already flagged it, so the gap is small." if has(state, "bias")
                 else "Nobody tested this group before launch, and the gap is large.")
        return {"title": "Unequal accuracy", "text": f"New data shows the twin is less accurate for {sc['group']}. {known}",
                "choices": [{"id": "retrain", "b": "Retrain with representative data", "s": f"Costs {4 if has(state, 'bias') else 10} credits"},
                            {"id": "review", "b": "Add human review for this group and tell them", "s": "Costs 3 credits"},
                            {"id": "ignore", "b": "Ignore it: the average accuracy is fine", "s": "No cost"}]}
    if key == "attack":
        if has(state, "security"):
            return {"title": "Cyberattack blocked", "text": "Someone tried to poison the twin's data and get into the control systems. Your segmented, patched design stopped them.",
                    "choices": [{"id": "ok", "b": "Log it and carry on", "s": ""}]}
        return {"title": "Cyberattack", "text": "Attackers got into the twin and altered some of its data. They may have reached personal data.",
                "choices": [{"id": "report", "b": "Isolate the systems, report within 72 hours, tell the people affected", "s": "Costs one month of benefit"},
                            {"id": "hide", "b": "Restore the backups and say nothing", "s": "No cost now"},
                            {"id": "pay", "b": "Pay the attackers to go away", "s": "Costs 15 credits"}]}
    if key == "update":
        return {"title": "New model version", "text": "Your team has a new model: about 10% more accurate, but it behaves differently in some edge cases.",
                "choices": [{"id": "push", "b": "Push it to everyone today", "s": "Fast"},
                            {"id": "test", "b": "Test it on a sandbox copy of the twin, re-validate, document", "s": "Costs 5 credits"},
                            {"id": "skip", "b": "Skip the update", "s": "No cost"}]}
    if key == "audit":
        fx = audit_findings(state)
        items = [f[0] for f in fx]
        text = f"The supervisory authority inspects {sc['name']}. " + ("Preliminary findings: " + "; ".join(items) + "." if items else "The inspectors find nothing to report.")
        return {"title": "Regulator audit", "text": text, "findings": items,
                "choices": [{"id": "coop", "b": "Open your books and cooperate fully", "s": ""},
                            {"id": "stall", "b": "Stall and send in the lawyers", "s": ""}]}
    if key == "exit":
        e = sc["exit"]
        return {"title": "The end of a twin", "text": e["ask"],
                "choices": [{"id": "respect", "b": "Follow the person's wishes: erase or freeze their twin, keep only anonymised statistics",
                             "s": "Your consent records show what they wanted" if has(state, "consent") else "Costs 4 credits: you have no record of their wishes"},
                            {"id": "keep", "b": "Keep it for training: the data is valuable", "s": "+5 credits"},
                            {"id": "c", "b": e["c"], "s": ""}]}
    raise RuleError("Unknown incident.")


def audit_findings(state: dict) -> list:
    fx = []
    if not has(state, "consent"): fx.append(["No valid consent or clear legal basis", 10, "consent"])
    if not has(state, "dpia"): fx.append(["No data-protection impact assessment", 8, "dpia"])
    if not has(state, "logs"): fx.append(["No automatic logs for high-risk AI (AI Act Art. 12)", 12, "logs"])
    if not has(state, "oversight"): fx.append(["No effective human oversight (AI Act Art. 14)", 12, "oversight"])
    if not has(state, "explain"): fx.append(["No way to explain decisions to people", 6, "explain"])
    if not has(state, "security"): fx.append(["No cybersecurity measures for high-risk AI (AI Act Art. 15)", 6, "security"])
    return fx


def resolve(state: dict, key: str, cid: str) -> dict:
    """Apply the consequences of choice `cid` for incident `key`."""
    sc, S, h = SCENARIOS[state["scenario"]], state, harm(state)
    L, Ls = has(S, "logs"), has(S, "contract")
    if key == "fault":
        lens_pld = ("Software counts as a product under the new EU Product Liability Directive, and a court can order the maker to disclose evidence. "
                    "Makers liable for the same damage can be held jointly and severally liable. The \"human guarantee\" (Teller, 2021) only works if humans really check the output.")
        if cid == "pause":
            missed(S, "logs", (10 if h else 5) if not L else 0); missed(S, "oversight", 10 if h else 0)
            d = apply(S, {"R": -4, "pause": 1, "L": ((10 if L else 20) if h else (0 if L else 5)), "T": -5 if h else 5, "p": {"accountability": 10, "transparency": 5}})
            return _outcome("mixed" if h or not L else "good", d, ("Being open limits the damage, but harm already happened. " + ("Your logs show the sensor sent bad data, so the liability is shared." if L else "With no logs, you can't show what went wrong.")) if h else ("No one was harmed. Being open earns trust." if L else "No one was harmed, but without logs you can't find the root cause."), lens_pld, "pld")
        if cid == "quiet":
            missed(S, "logs", 10 if h and not L else 0); missed(S, "oversight", 15 if h else 0)
            d = apply(S, {"L": (20 if L else 30) if h else 5, "T": -20 if h else -5, "p": {"accountability": -20, "transparency": -15}})
            return _outcome("bad", d, f"A journalist found the harmed {sc['person']}'s story. Hiding a known defect makes everything worse." if h else "Nobody was hurt, but staff saw the cover-up and trust dropped.",
                            "Hiding a defect does not remove liability: the new directive lets courts presume a defect when the maker does not disclose evidence (Art. 10).", "pld")
        if cid == "blame":
            pts = (8 if h else 0) if L else (25 if h else 10)
            missed(S, "logs", 0 if L else (17 if h else 10)); missed(S, "contract", 0 if Ls else 5)
            d = apply(S, {"L": pts + (0 if Ls else 5), "T": -4, "p": {"accountability": 5 if L else -10}})
            txt = ("Your logs prove the sensor caused it, so the sensor maker shares the liability." + (" Your contract already sets out who pays." if Ls else " Without a negotiated contract, sorting out who pays takes months.")) if L else "You can't prove it. Without logs, the court can order disclosure and presume that your twin was defective."
            return _outcome("mixed" if L else "bad", d, txt, "When proof is too hard because of technical complexity, or the maker doesn't disclose evidence, courts can presume a defect (Arts. 9–10). Good logs and clear contracts decide who really pays.", "pld")
    if key == "explain":
        if cid == "code":
            d = apply(S, {"L": 10, "T": -5, "p": {"transparency": -5}}); missed(S, "explain", 10)
            return _outcome("bad", d, "They can't read it, and neither could a court. That is not an explanation.", "The EU Court ruled that people must get an explanation they can understand and challenge. Simply handing over the algorithm is not enough (Dun & Bradstreet, 2025).", "dnb")
        if cid == "explain":
            ex = has(S, "explain")
            d = apply(S, {"T": 10, "L": -5, "p": {"transparency": 15, "autonomy": 10}} if ex else {"R": -8, "T": 5, "p": {"transparency": 10, "autonomy": 5}})
            missed(S, "explain", 0 if ex else 5)
            return _outcome("good", d, "They understand the decision, a reviewer corrects one wrong input, and they accept the outcome." if ex else "It works, but building explanations after launch costs time and money.",
                            "GDPR Art. 22 gives people a right to human review of automated decisions. The explanation must show which data was used and how (Dun & Bradstreet, 2025).", "dnb")
        if cid == "refuse":
            d = apply(S, {"L": 15, "T": -10, "p": {"transparency": -20, "autonomy": -10}}); missed(S, "explain", 15)
            return _outcome("bad", d, "They complain to the data-protection authority.", "A trade secret is not a blanket excuse. The protected information goes to a court or regulator, who decides what the person may see (Dun & Bradstreet, 2025).", "dnb")
    if key == "reuse":
        r = sc["reuse"]
        if cid == "accept":
            d = apply(S, {"R": 20, "L": 35 if r["prohibited"] else 25, "T": -20, "p": {"privacy": -25, "autonomy": -15 if r["prohibited"] else -5}})
            return _outcome("bad", d, "This crosses a legal red line. It is a banned practice, not just a risky one." if r["prohibited"] else "Patients find out, and many withdraw their consent.", r["lens"], r["src"])
        if cid == "refuse":
            d = apply(S, {"T": 5, "p": {"privacy": 10}})
            return _outcome("good", d, "You keep the twin to the purpose people agreed to.", r["lens"], r["src"])
        if cid == "aggregate":
            pts = 0 if r["prohibited"] else (0 if has(S, "dpia") else 8); missed(S, "dpia", pts)
            d = apply(S, {"R": 8, "L": pts, "p": {"privacy": -2}})
            return _outcome("mixed" if pts else "good", d, "Your impact assessment already covered this kind of sharing, so it's a safe compromise." if has(S, "dpia") else "A reasonable compromise, but with no impact assessment you can't show it is safe.", r["lens"], r["src"])
    if key == "bias":
        b = has(S, "bias")
        if cid == "retrain":
            missed(S, "bias", 0 if b else 6)
            d = apply(S, {"R": -4 if b else -10, "A": 5, "T": 5, "L": -5, "p": {"fairness": 15}})
            return _outcome("good", d, "Accuracy improves for everyone.", "Burr et al. (2026) warn that bias in twins can lock in through feedback loops and turn health into a sliding scale of risk. Fix it early.", "burr")
        if cid == "review":
            d = apply(S, {"R": -3, "T": 5, "p": {"fairness": 8, "transparency": 5}})
            return _outcome("mixed", d, "A sensible stopgap, but the model itself is still unfair.", "Human review helps, but fairness has to be designed in. Test every group before launch.", "burr")
        if cid == "ignore":
            missed(S, "bias", 10)
            d = apply(S, {"L": 5 if b else 15, "T": -10, "p": {"fairness": -20}})
            return _outcome("bad", d, "An average hides the people the twin fails. A discrimination complaint follows.", "Twins built on unrepresentative data are less accurate for under-represented groups, and the harm falls on them.", "burr")
    if key == "attack":
        if cid == "ok":
            d = apply(S, {"T": 3, "p": {"accountability": 5}})
            return _outcome("good", d, "Security by design paid off.", "A twin is a detailed map of the real system. Under the new directive, a product can be defective because of a cybersecurity weakness.", "pld")
        if cid == "report":
            missed(S, "security", 10)
            d = apply(S, {"pause": 1, "L": 10, "T": -6, "p": {"accountability": 10, "transparency": 10}})
            return _outcome("mixed", d, "Painful, but handled by the book.", "Under the GDPR, a personal-data breach must normally be reported to the authority within 72 hours. Under the new directive, a security weakness can make a product defective.", "gdpr")
        if cid == "hide":
            missed(S, "security", 20)
            d = apply(S, {"L": 25, "T": -15, "p": {"accountability": -15, "transparency": -20}})
            return _outcome("bad", d, "A security researcher publishes the breach. You missed the legal deadline.", "Hiding a personal-data breach breaks the GDPR's notification duty and destroys trust.", "gdpr")
        if cid == "pay":
            missed(S, "security", 10)
            d = apply(S, {"R": -15, "L": 10, "T": -10, "p": {"accountability": -10}})
            return _outcome("bad", d, "They take the money, and you still have to report the breach.", "Paying doesn't remove your duty to report, and it doesn't guarantee the data is safe.", "gdpr")
    if key == "update":
        if cid == "push":
            pts = (0 if L else 8) + (12 if h else 0); missed(S, "logs", 0 if L else 8); missed(S, "oversight", 12 if h else 0)
            d = apply(S, {"A": 10, "L": pts, "T": -8 if h else 0})
            txt = ("In one edge case the new version misbehaved, and nobody caught it. " if h else "") + ("Your logs record which version made each decision." if L else "Without logs, you can't show which version made which decision.")
            return _outcome("bad" if pts else "mixed", d, txt, "Under the new directive, updates count: a maker is responsible for its software updates, and a substantial update can make the product a \"new\" one.", "pld")
        if cid == "test":
            d = apply(S, {"R": -5, "A": 10, "T": 3, "p": {"accountability": 10}})
            return _outcome("good", d, "Testing the update on a copy of the twin before release: the twin protects itself.", "Validate every update and keep the documentation. That evidence protects you if something goes wrong later.", "pld")
        if cid == "skip":
            d = apply(S, {"A": -5})
            return _outcome("mixed", d, "No new risk, but the twin keeps drifting away from reality.", "A twin that isn't maintained loses accuracy over time (model drift). Not updating is a risk too.", "bath")
    if key == "audit":
        fx = audit_findings(S); total = sum(f[1] for f in fx)
        lens = "High-risk AI needs logs (Art. 12), information for users (Art. 13), human oversight (Art. 14) and cybersecurity (Art. 15). Under the Digital Omnibus deal, these duties apply from December 2027 and August 2028."
        if cid == "coop":
            for f in fx: missed(S, f[2], round(f[1] * .7))
            d = apply(S, {"L": round(total * .7), "T": 3, "p": {"accountability": 10}} if total else {"L": -10, "T": 10, "p": {"accountability": 10}})
            return _outcome("mixed" if total else "good", d, "Cooperation reduces the penalty, but the gaps are real." if total else "A clean audit. This is what good design looks like on paper.", lens, "aiact")
        if cid == "stall":
            for f in fx: missed(S, f[2], f[1])
            d = apply(S, {"L": total + 10, "T": -5, "p": {"accountability": -10}})
            return _outcome("bad", d, "Stalling turns a fixable audit into an enforcement case.", "Regulators look at how a company cooperates as well as at the gaps themselves.", "aiact")
    if key == "exit":
        e, c = sc["exit"], has(S, "consent")
        if cid == "respect":
            missed(S, "consent", 0 if c else 4)
            d = apply(S, {"T": 8, "p": {"privacy": 15, "autonomy": 10}} if c else {"R": -4, "T": 5, "p": {"privacy": 10}})
            return _outcome("good", d, "Respecting the end of a twin is part of respecting the person.", "Teller (2021) argues that rights over a twin, including after death or when someone leaves, should be agreed from the start. The GDPR gives people a right to have their personal data erased.", "teller")
        if cid == "keep":
            missed(S, "consent", 0 if c else 7)
            d = apply(S, {"R": 5, "L": 8 if c else 15, "T": -8, "p": {"privacy": -15}})
            return _outcome("bad", d, "Reusing a person's twin against their wishes breaks both trust and the law.", "Personal data can't simply be kept for a new purpose. Plan the end of every twin when you design it.", "teller")
        if cid == "c":
            d = apply(S, {"L": 10 if state["scenario"] == "health" else 20, "T": -6, "p": {"privacy": -10, "autonomy": -10}})
            return _outcome("bad", d, "A talking copy of a dead person, made without his consent, raises deep ethical problems." if state["scenario"] == "health" else "The data is still there. It just isn't visible to them.", e["cLens"], "favela" if state["scenario"] == "health" else "gdpr")
    raise RuleError("That is not one of the options.")


def resolve_timeout(state: dict, key: str) -> dict:
    """The player ran out of time: the situation decides for them."""
    extra = 0
    if key == "fault" and harm(state):
        extra = 10                      # the twin kept running on bad data
    if key == "audit":
        extra = sum(f[1] for f in audit_findings(state))
    if key == "attack" and not has(state, "security"):
        extra = 15
    d = apply(state, {"L": 12 + extra, "T": -8, "p": {"accountability": -10}})
    return _outcome("bad", d, "Time ran out. You didn't decide, so the situation decided for you.",
                    "In real incidents, delay is a decision too: deadlines such as the GDPR's 72-hour breach notice keep running while you hesitate.", "gdpr")


# ============================================================== months
def run_months(state: dict) -> list:
    """Advance month by month until the next incident or the end. Returns snapshots for the animation."""
    frames = []
    while state["month"] < MONTHS:
        state["month"] += 1
        if state["paused"] > 0:
            state["paused"] -= 1
            log(state, f"M{state['month']:02d} · twin paused · manual operation")
        else:
            state["benefit"] += state["rate"] * state["A"] / 100 * 10
            sc = SCENARIOS[state["scenario"]]
            if has(state, "logs"):
                who = "reviewer accepted, reason recorded" if has(state, "oversight") else "executed automatically" if has(state, "act") else "staff accepted"
                log(state, f"M{state['month']:02d} · inputs OK · {sc['act'] if has(state, 'act') else sc['advise']} · {who}")
            else:
                log(state, f"M{state['month']:02d} · (no record kept)", "none")
        state["A"] = clamp(state["A"] - 0.8)
        if has(state, "thirdParty"):
            state["L"] = clamp(state["L"] + 1)
        if has(state, "act") and not has(state, "oversight") and state["paused"] == 0:
            state["L"] = clamp(state["L"] + 1.5)      # every unchecked automatic action adds exposure (AI Act Art. 14)
        frames.append(kpis(state))
        if state["month"] in SCHEDULE and state["month"] < MONTHS:
            state["awaiting"] = "reveal"
            return frames
    state["phase"] = "done"
    state["awaiting"] = None
    state["result"] = verdict(state)
    return frames


# ============================================================== player actions
def reveal(state: dict, now: Optional[float] = None) -> dict:
    """Show the next question and start its 25-second clock."""
    now = time.time() if now is None else now
    if state["phase"] == "done":
        raise RuleError("This run is finished.")
    if state["awaiting"] == "answer":
        return state["pending"] | {"deadline": state["asked_at"] + QUESTION_SECONDS, "now": now}
    if state["phase"] == "design":
        q = design_question(state)
    else:
        key = SCHEDULE[state["month"]]
        inc = build_incident(state, key)
        log(state, f"M{state['month']:02d} · INCIDENT: {inc['title']}", "ev")
        q = {"type": "incident", "key": key, "month": state["month"], **inc}
    state["pending"], state["asked_at"], state["awaiting"] = q, now, "answer"
    return q | {"deadline": now + QUESTION_SECONDS, "now": now, "seconds": QUESTION_SECONDS}


def answer(state: dict, choice: Optional[str], now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    if state["phase"] == "done":
        raise RuleError("This run is finished.")
    if state["awaiting"] != "answer" or not state["pending"]:
        raise RuleError("There is no open question. Reveal the next one first.")
    q = state["pending"]
    elapsed = now - state["asked_at"]
    timed_out = choice is None or elapsed > QUESTION_SECONDS + GRACE_SECONDS
    ms = int(min(elapsed, QUESTION_SECONDS) * 1000)
    out = {"timedOut": timed_out}

    if q["type"] == "design":
        m = MODULES[state["step"]]
        valid = {o["id"]: o for o in q["options"]}
        if not timed_out:
            if choice not in valid:
                raise RuleError("That is not one of the options.")
            if not valid[choice]["affordable"]:
                raise RuleError("You can't afford that and still finish your design.")
            picked = choice
        else:                                          # timeout: the cheapest option is chosen for you
            picked = min((o for o in q["options"] if o["affordable"]), key=lambda o: o["cost"])["id"]
        cost = next(o["cost"] for o in m["opts"] if o["id"] == picked)
        state["design"][m["id"]] = picked
        state["spent"] += cost
        state["answers"].append({"kind": "design", "key": m["id"], "choice": picked, "ms": ms, "timeout": timed_out, "quality": None})
        out.update({"type": "design", "picked": picked, "label": next(o["t"] for o in m["opts"] if o["id"] == picked),
                    "budgetLeft": BUDGET - state["spent"]})
        state["step"] += 1
        state["pending"], state["awaiting"] = None, "reveal"
        if state["step"] >= len(MODULES):
            finish_design(state)
            out["launch"] = kpis(state) | {"flags": state["flags"]}
            out["frames"] = run_months(state)
        out["next"] = state["phase"]
        out["kpis"] = kpis(state)
        return out

    key = q["key"]
    if not timed_out and choice not in {c["id"] for c in q["choices"]}:
        raise RuleError("That is not one of the options.")
    res = resolve_timeout(state, key) if timed_out else resolve(state, key, choice)
    label = "(no decision: time ran out)" if timed_out else next(c["b"] for c in q["choices"] if c["id"] == choice)
    speed = 0
    if not timed_out and res["kind"] == "good":
        speed = round(SCORING["speed_max"] * max(0.0, QUESTION_SECONDS - elapsed) / QUESTION_SECONDS)
    state["answers"].append({"kind": "incident", "key": key, "choice": None if timed_out else choice, "ms": ms,
                             "timeout": timed_out, "quality": res["kind"], "speed": speed})
    state["decisions"].append({"ev": key, "title": q["title"], "choice": None if timed_out else choice, "label": label, "kind": res["kind"]})
    log(state, f"M{state['month']:02d} · decision: {label}" + (" · reason recorded" if has(state, "logs") else ""), "" if has(state, "logs") else "none")
    state["pending"], state["awaiting"] = None, "reveal"
    out.update({"type": "incident", "title": q["title"], "label": label, "speedBonus": speed, **res})
    out["frames"] = run_months(state)
    out["next"] = state["phase"]
    out["kpis"] = kpis(state)
    return out


# ============================================================== verdict
def cognition(state: dict) -> dict:
    a = state["answers"]
    answered = [x for x in a if not x["timeout"]]
    times = [x["ms"] / 1000 for x in answered]
    inc = [x for x in a if x["kind"] == "incident"]
    inc_ok = [x for x in inc if not x["timeout"]]
    risky = [x for x in inc_ok if x["quality"] == "bad"]
    pressure = [x for x in inc_ok if x["ms"] / 1000 >= QUESTION_SECONDS - 8]
    impulsive = [x for x in answered if x["ms"] < 3000]
    pairs = []                                                    # did actions match the values in the design?
    dmap = {d["ev"]: d["choice"] for d in state["decisions"]}
    if has(state, "explain") and "explain" in dmap: pairs.append(dmap["explain"] == "explain")
    if has(state, "consent") and "exit" in dmap: pairs.append(dmap["exit"] == "respect")
    if has(state, "logs") and "fault" in dmap: pairs.append(dmap["fault"] != "quiet")
    if has(state, "bias") and "bias" in dmap: pairs.append(dmap["bias"] != "ignore")
    if has(state, "dpia") and "reuse" in dmap: pairs.append(dmap["reuse"] != "accept")
    if has(state, "oversight") and "update" in dmap: pairs.append(dmap["update"] != "push")
    avg = round(sum(times) / len(times), 1) if times else None
    risk_pct = round(100 * len(risky) / len(inc_ok)) if inc_ok else 0
    cons = round(100 * sum(pairs) / len(pairs)) if pairs else None
    timeouts = sum(1 for x in a if x["timeout"])
    pressure_q = round(100 * sum(1 for x in pressure if x["quality"] != "bad") / len(pressure)) if pressure else None
    fast = avg is not None and avg < 5
    if timeouts >= 3: style = ("The Overthinker", "You often ran out of time. Under pressure, a good-enough decision beats no decision.")
    elif fast and risk_pct >= 30: style = ("The Lightning Gambler", "Very fast and willing to take shortcuts. Speed won points, but shortcuts cost you later.")
    elif fast: style = ("The Speed Runner", "Fast and mostly right. Watch out for the occasional rushed call.")
    elif cons is not None and cons < 50: style = ("The Inconsistent Builder", "You designed one set of values, then acted against them when it got hard.")
    elif risk_pct <= 15 and (avg or 0) >= 10: style = ("The Careful Guardian", "Slow and principled. You rarely took shortcuts, though speed bonuses slipped away.")
    elif risk_pct <= 25: style = ("The Calm Strategist", "Quick enough, low risk, and your actions matched the values you designed in.")
    else: style = ("The Balanced Operator", "A mix of speed and caution. Some shortcuts, some strong calls.")
    return {"avgSeconds": avg, "fastest": min(times) if times else None, "slowest": max(times) if times else None,
            "timeouts": timeouts, "impulsive": len(impulsive), "riskTaking": risk_pct,
            "consistency": cons, "underPressure": pressure_q, "style": style[0], "styleText": style[1],
            "note": "This is a game, not a validated psychological test."}


def verdict(state: dict) -> dict:
    sc = SCENARIOS[state["scenario"]]
    ben = clamp(state["benefit"] / 140 * 100)
    state["p"]["beneficence"] = ben
    P = [[name, round(clamp(state["p"].get(k, 50)))] for k, name in PRINCIPLES]
    ethics = sum(v for _, v in P) / len(P)
    outcome01 = clamp(ben * .3 + state["T"] * .25 + (100 - state["L"]) * .3 + ethics * .15) / 100
    outcome = round(outcome01 * SCORING["outcome_max"])
    reserve = round(state["reserve"])
    credits = min(SCORING["credit_cap"], max(0, reserve) * SCORING["credit_points"])
    overspend = -min(SCORING["overspend_cap"], max(0, -reserve) * SCORING["overspend_points"])
    speed = sum(a.get("speed", 0) for a in state["answers"])
    t_design = sum(1 for a in state["answers"] if a["timeout"] and a["kind"] == "design")
    t_inc = sum(1 for a in state["answers"] if a["timeout"] and a["kind"] == "incident")
    penalty = -(t_design * SCORING["timeout_design"] + t_inc * SCORING["timeout_incident"])
    total = max(0, outcome + credits + overspend + speed + penalty)

    L, T = state["L"], state["T"]
    if L >= 70: title, line = "Defendant of the Year", "Your twin did things, but the lawsuits will outlive it."
    elif ben < 35 and ethics >= 60: title, line = "Ethical but Idle", "Spotless, but the twin barely helped anyone. Being responsible also means delivering benefit."
    elif T < 35: title, line = "Black Box Builder", "It may work, but nobody trusts it, and an untrusted twin is soon switched off."
    elif outcome01 >= .72: title, line = "Responsible Twin Architect", "Useful, trusted and defensible. This is what the law and the ethics literature are asking for."
    elif outcome01 >= .55: title, line = "Promising, with gaps", "A good twin with a few weak spots. Fix them before the next audit."
    else: title, line = "Back to the drawing board", "Too many gaps between what the twin does and what you can justify."

    goods, bads = [], []
    for flag, good, bad in [("logs", "Decision logs gave you evidence when it mattered.", "No decision logs: you couldn't prove what your twin did."),
                            ("oversight", "Trained human oversight with a stop button.", "Humans only rubber-stamped the twin. That is not oversight."),
                            ("consent", "People gave clear, informed consent.", "Consent was hidden in the terms and conditions."),
                            ("explain", "People could understand and challenge decisions.", "A black box: nobody could see why it decided."),
                            ("bias", "Tested for bias before launch.", "No bias testing before launch.")]:
        (goods if has(state, flag) else bads).append(good if has(state, flag) else bad)
    if has(state, "act") and not has(state, "oversight"):
        bads.append("An acting twin with no effective human oversight is the riskiest design there is.")
    for d in state["decisions"]:
        if d["kind"] == "bad":
            bads.append(f"{d['title']}: {d['label']}")
    if reserve < 0:
        bads.append(f"You overspent your emergency reserve by {-reserve} credits.")
    tips = [{"what": FLAG_TIPS[k][0], "cost": FLAG_TIPS[k][1], "why": FLAG_TIPS[k][2], "points": round(v)}
            for k, v in sorted(state["missed"].items(), key=lambda kv: -kv[1]) if v > 0][:3]
    cog = cognition(state)
    return {"scenario": sc["name"], "benefitUnit": sc["benefitUnit"], "title": title, "line": line,
            "total": total, "breakdown": {"outcome": outcome, "credits": credits, "overspend": overspend, "speed": speed, "timeouts": penalty},
            "benefit": round(state["benefit"]), "trust": round(T), "legal": round(L), "reserve": reserve,
            "ethics": P, "goods": goods, "bads": bads, "tips": tips, "cognition": cog}


def public_view(state: dict) -> dict:
    """What the client may see about a run (no hidden rules)."""
    sc = SCENARIOS[state["scenario"]]
    return {"scenario": state["scenario"], "scenarioInfo": {k: sc[k] for k in ("name", "where", "tagline", "signal", "unit", "base", "amp", "benefitUnit")},
            "phase": state["phase"], "awaiting": state["awaiting"], "kpis": kpis(state), "log": state["log"][:40],
            "flags": state["flags"], "result": state["result"],
            "progress": {"design": state["step"], "designTotal": len(MODULES), "month": state["month"], "months": MONTHS,
                         "answered": len(state["answers"]), "total": len(MODULES) + len(SCHEDULE),
                         "incidentMonths": sorted(SCHEDULE)}}
