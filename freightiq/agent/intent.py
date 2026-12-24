"""ML router for the offline copilot.

An intent classifier (TF-IDF word + character n-grams -> logistic regression) picks the tool,
and a rule-based entity extractor fills its arguments: stations (codes, names, aliases and
misspellings), commodities (with synonyms), dates and times, and numbers. Entities are masked
before classification (``STN``, ``COMMODITY``, ``NUM``), so the model learns phrasing rather
than particular stations.

Training data is generated from paraphrase templates (no external data). The model is small
and trains in a few seconds; it is saved to artifacts/intent_model.joblib.
"""
from __future__ import annotations

import difflib
import random
import re
from datetime import date, datetime, timedelta
from functools import lru_cache

import joblib
import numpy as np

from ..config import ARTIFACTS
from ..data.reference import COMMODITIES as _COMMODITY_REF
from ..data.reference import STATIONS

MODEL_PATH = ARTIFACTS / "intent_model.joblib"
COMMODITIES = list(_COMMODITY_REF)
REGIONS = ["North", "East", "NorthEast", "Central", "West", "South"]

# ------------------------------------------------------------------ stations

_EXTRA_ALIASES = {
    "DDU": ["mughalsarai", "mughal sarai", "deen dayal upadhyaya", "pt dd upadhyaya"],
    "VSKP": ["visakhapatnam", "vizag"], "HLZ": ["haldia"], "PRDP": ["paradip", "paradeep"],
    "MUN": ["mundra"], "DER": ["dadri"], "SBC": ["bangalore", "bengaluru"], "CSMT": ["bombay", "mumbai"],
    "MAS": ["madras", "chennai"], "ERS": ["cochin", "kochi", "ernakulam"], "MAQ": ["mangalore"],
    "VSG": ["goa", "vasco"], "PRYJ": ["allahabad"], "BRC": ["baroda"], "SC": ["secunderabad"],
    "HWH": ["kolkata", "calcutta"], "NJP": ["siliguri"], "JNPT": ["nhava sheva", "jawaharlal nehru port"],
    "GIMB": ["kandla", "gandhidham"], "ET": ["itarsi"], "DLI": ["new delhi"], "TLHR": ["talchar"],
    "UMB": ["ambala"], "SUR": ["sholapur"], "R": ["raipur"],
}
_SHORT_CODES = {c for c, *_ in STATIONS if len(c) <= 2}  # R, ST, SC, SA, ET, RE, JP: only when typed in capitals


@lru_cache(maxsize=1)
def _alias_table() -> list[tuple[str, str]]:
    """(lower-case alias, station code), longest aliases first."""
    out = []
    for code, name, *_ in STATIONS:
        main = name.split(" (")[0].lower()
        out.append((main, code))
        if "(" in name:
            out.append((name.split("(")[1].rstrip(")").lower(), code))
        for a in _EXTRA_ALIASES.get(code, []):
            out.append((a, code))
    seen, uniq = set(), []
    for a, c in sorted(out, key=lambda x: -len(x[0])):
        if (a, c) not in seen:
            seen.add((a, c))
            uniq.append((a, c))
    return uniq


@lru_cache(maxsize=1)
def _single_word_aliases() -> dict[str, str]:
    return {a: c for a, c in _alias_table() if " " not in a and len(a) >= 5}


_STOP = {"route", "rakes", "trains", "where", "which", "about", "would", "there", "their", "these", "those",
         "delay", "delays", "between", "closed", "close", "shipment", "demand", "status", "station", "stations",
         "network", "forecast", "within", "around", "minutes", "hours", "tomorrow", "today", "morning", "evening",
         "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "pickup", "pickups",
         "depot", "segment", "maintenance", "failure", "health", "indents", "orders", "best", "fastest",
         "safest", "cheapest", "allocate", "assign", "containers", "cement", "steel", "petroleum", "freight",
         "please", "could", "should", "going", "leaving", "departing", "arrive", "arrival", "fertilizer",
         "fertiliser", "foodgrains", "automobiles", "coal", "bottleneck", "bottlenecks", "critical", "consolidate",
         "rerouting", "reroute", "plan", "planning", "risky", "risk", "least", "lower", "quick", "summary"}


def _station_spans(text: str) -> list[tuple[int, int, str]]:
    """All station mentions as (start, end, code): aliases, codes and close misspellings."""
    found: list[tuple[int, int, str]] = []
    low = text.lower()

    def free(s, e):
        return all(e <= a or s >= b for a, b, _ in found)

    for alias, code in _alias_table():
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", low):
            if free(m.start(), m.end()):
                found.append((m.start(), m.end(), code))
    codes = {c for c, *_ in STATIONS}
    for m in re.finditer(r"[A-Za-z]+", text):
        tok = m.group(0)
        if not free(m.start(), m.end()):
            continue
        up = tok.upper()
        if up in codes and (up not in _SHORT_CODES or tok.isupper()):
            found.append((m.start(), m.end(), up))
        elif len(tok) >= 5 and tok.lower() not in _STOP:
            close = difflib.get_close_matches(tok.lower(), list(_single_word_aliases()), n=1, cutoff=0.84)
            if close:
                found.append((m.start(), m.end(), _single_word_aliases()[close[0]]))
    return sorted(found)


def find_stations(text: str) -> list[tuple[int, str]]:
    """Station mentions as (character position, code), first mention of each, in order."""
    out, seen = [], set()
    for s, _e, c in _station_spans(text):
        if c not in seen:
            seen.add(c)
            out.append((s, c))
    return out


def station_roles(text: str, found: list[tuple[int, str]]) -> tuple[str | None, str | None]:
    """Origin and destination from cue words ("from X", "to Y"), else order of mention."""
    low = text.lower()
    origin = dest = None
    for pos, code in found:
        before = low[max(0, pos - 14):pos]
        if re.search(r"\b(from|ex|leaving|departing|out of|starting at|origin)\s+(the\s+)?$", before):
            origin = origin or code
        elif re.search(r"\b(to|into|towards|for|till|until|reach|destination|->|→)\s+(the\s+)?$", before) or before.rstrip().endswith(("->", "→")):
            dest = dest or code
    rest = [c for _, c in found if c not in (origin, dest)]
    if origin is None and rest:
        origin = rest.pop(0)
    if dest is None and rest:
        dest = rest.pop(0)
    return origin, dest


# ------------------------------------------------------------------ commodities, regions, numbers, dates

_COMMODITY_WORDS = {
    "Coal": ["coal", "thermal coal", "coking coal"], "Iron Ore": ["iron ore", "ore", "iron"],
    "Cement": ["cement", "clinker"], "Foodgrains": ["foodgrain", "foodgrains", "food grain", "food grains", "grain",
                                                    "grains", "wheat", "rice", "fci"],
    "Fertilizer": ["fertilizer", "fertilizers", "fertiliser", "fertilisers", "urea"],
    "Containers": ["container", "containers", "boxes", "box", "exim", "teu", "teus"],
    "Steel": ["steel", "coils", "billets"], "Petroleum": ["petroleum", "oil", "diesel", "pol", "fuel", "petrol"],
    "Automobiles": ["automobile", "automobiles", "cars", "car", "autos", "vehicles"],
}


def find_commodity(text: str) -> str | None:
    low = text.lower()
    best = None
    for c, words in _COMMODITY_WORDS.items():
        for w in words:
            m = re.search(rf"\b{re.escape(w)}\b", low)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), c)
    return best[1] if best else None


def find_region(text: str) -> str | None:
    low = text.lower().replace("north east", "northeast").replace("north-east", "northeast")
    for r in ["NorthEast", "North", "East", "Central", "West", "South"]:
        if re.search(rf"\b{r.lower()}(ern)?\b", low):
            return r
    return None


_WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
              "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
              "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "a": 1}


def _words_to_digits(text: str) -> str:
    def rep(m):
        return str(_WORD_NUMS[m.group(1).lower()]) + m.group(2)
    return re.sub(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|"
                  r"sixty|seventy|eighty|ninety|hundred)(\s+(?:day|days|week|weeks|month|indents|orders|rakes|stations|km))\b",
                  rep, text, flags=re.I)


def find_days(text: str) -> int | None:
    t = _words_to_digits(text.lower())
    if m := re.search(r"(\d+)\s*(?:-|\s)?days?\b", t):
        return int(m.group(1))
    if m := re.search(r"(\d+)\s*weeks?\b", t):
        return 7 * int(m.group(1))
    if re.search(r"\bfortnight\b", t):
        return 14
    if re.search(r"\b(next|coming|a|this)\s+week\b", t):
        return 7
    if re.search(r"\b(next|coming|a|this)\s+month\b|\b4 weeks\b", t):
        return 28
    return None


def find_count(text: str, nouns: str) -> int | None:
    t = _words_to_digits(text.lower())
    if m := re.search(rf"\b(\d{{1,4}})\s+(?:[a-z-]+\s+){{0,2}}(?:{nouns})\b", t):
        return int(m.group(1))
    if m := re.search(r"\btop\s+(\d{1,3})\b", t):
        return int(m.group(1))
    return None


def find_radius(text: str) -> float | None:
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(?:km|kms|kilomet(?:er|re)s?)\b", text.lower()):
        return float(m.group(1))
    return None


def find_tons(text: str) -> float | None:
    if m := re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(?:t|tons?|tonnes?|mt)\b", text.lower()):
        v = float(m.group(1).replace(",", ""))
        return v * 1000 if m.group(2) else v
    return None


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def find_departure(text: str, today: date | None = None) -> str | None:
    """A departure date-time as 'YYYY-MM-DDTHH:MM', or None if the text names no date."""
    t = text.lower()
    today = today or date.today()
    d = None
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    elif re.search(r"\bday after tomorrow\b", t):
        d = today + timedelta(days=2)
    elif re.search(r"\btomorrow\b", t):
        d = today + timedelta(days=1)
    elif re.search(r"\b(today|tonight|now)\b", t):
        d = today
    elif m := re.search(r"\bin (\d+) days?\b", t):
        d = today + timedelta(days=int(m.group(1)))
    elif m := re.search(r"\b(next|this|on|coming)?\s*(" + "|".join(_DAYS) + r")\b", t):
        delta = (_DAYS.index(m.group(2)) - today.weekday()) % 7 or 7
        d = today + timedelta(days=delta + (7 if m.group(1) == "next" and delta < 3 else 0))
    elif m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTHS) + r")[a-z]*\b", t):
        d = _future(today, _MONTHS[m.group(2)], int(m.group(1)))
    elif m := re.search(r"\b(" + "|".join(_MONTHS) + r")[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t):
        d = _future(today, _MONTHS[m.group(1)], int(m.group(2)))
    elif m := re.search(r"\b(?:in|during|for)\s+(" + "|".join(_MONTHS) + r")[a-z]*\b", t):
        d = _future(today, _MONTHS[m.group(1)], 15)
    elif re.search(r"\bmonsoon\b", t):
        d = _future(today, 7, 20)
    elif re.search(r"\b(winter|fog|foggy)\b", t):
        d = _future(today, 1, 10)
    elif re.search(r"\bnext week\b", t):
        d = today + timedelta(days=7)
    if d is None:
        return None
    hour, minute = 8, 0
    if m := re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t):
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        minute = int(m.group(2) or 0)
    elif m := re.search(r"\b(\d{1,2}):(\d{2})\b", t):
        hour, minute = int(m.group(1)), int(m.group(2))
    elif re.search(r"\bevening\b", t):
        hour = 18
    elif re.search(r"\bnight|tonight\b", t):
        hour = 22
    return datetime(d.year, d.month, d.day, min(hour, 23), min(minute, 59)).strftime("%Y-%m-%dT%H:%M")


def _future(today: date, month: int, day: int) -> date:
    try:
        d = date(today.year, month, day)
    except ValueError:
        d = date(today.year, month, 28)
    return d if d >= today else date(d.year + 1, d.month, d.day)


def find_stop_loads(text: str, found: list[tuple[int, str]]) -> dict[str, float]:
    """For consolidation: tons written right after each station ("PUNE 1200t", "Surat: 900 tons")."""
    out = {}
    for i, (pos, code) in enumerate(found):
        end = found[i + 1][0] if i + 1 < len(found) else len(text)
        seg = text[pos:end]
        if m := re.search(r"(\d[\d,]{2,})\s*(k)?\s*(?:t|tons?|tonnes?)?\b", seg):
            v = float(m.group(1).replace(",", ""))
            out[code] = v * 1000 if m.group(2) else v
    return out


def extract(text: str) -> dict:
    found = find_stations(text)
    o, d = station_roles(text, found)
    return {"stations": [c for _, c in found], "origin": o, "destination": d, "found": found,
            "commodity": find_commodity(text), "region": find_region(text), "days": find_days(text),
            "radius_km": find_radius(text), "tons": find_tons(text), "departure": find_departure(text),
            "indents": find_count(text, "indents|indent|orders|order|requests|demands|rakes"),
            "top_n": find_count(text, "stations|rakes|bottlenecks|chokepoints|nodes|junctions")}


def mask(text: str) -> str:
    """Replace entities with placeholders so the classifier learns the phrasing."""
    t = text
    for start, end, _code in sorted(_station_spans(text), reverse=True):
        t = t[:start] + " STN " + t[end:]
    low = t.lower()
    for words in _COMMODITY_WORDS.values():
        for w in sorted(words, key=len, reverse=True):
            low = re.sub(rf"\b{re.escape(w)}\b", " commodity ", low)
    low = re.sub(r"\d[\d,.]*", " NUM ", low)
    return re.sub(r"\s+", " ", low).replace("stn", "STN").strip()


# ------------------------------------------------------------------ training data

INTENTS = ["network_kpis", "predict_delay", "plan_route", "assign_rakes", "consolidate_pickups",
           "find_bottlenecks", "what_if_closure", "forecast_demand", "rake_health", "stations_near", "help"]

TEMPLATES = {
    "network_kpis": [
        "give me a quick status of the freight network", "how is the network doing", "how are we doing this month",
        "network summary", "show me the kpis", "what is our on-time rate", "overall performance this month",
        "how many shipments did we move last month", "dashboard summary please", "status update", "how's business",
        "how did we do compared to last month", "what is the average delay across the network", "on time performance",
        "give me the headline numbers", "how much tonnage did we carry", "which corridors are worst right now",
        "monthly performance report", "what's the overall delay situation", "network health overview",
        "total freight cost this month", "are we getting better or worse", "key metrics", "summary of operations",
    ],
    "predict_delay": [
        "will a {c} rake from {o} to {d} departing {when} be late", "what's the eta for {c} from {o} to {d}",
        "how late will the {o} to {d} train be", "predict delay {o} {d}", "when will a rake from {o} reach {d}",
        "delay risk for {c} going {o} to {d} {when}", "is the {o} {d} run likely to be on time",
        "expected arrival time {o} to {d}", "how long will it take from {o} to {d}", "transit time from {o} to {d}",
        "probability of delay from {o} to {d}", "chance {o} to {d} shipment is delayed", "eta {o} {d} {when}",
        "if i send {c} from {o} to {d} {when} when does it arrive", "how many hours late {o} to {d}",
        "{o} to {d} arrival estimate", "will my {c} reach {d} from {o} on time", "delay forecast for {o} to {d}",
        "what time will the rake from {o} get to {d}", "is {o} to {d} going to be delayed {when}",
        "estimate delay {c} {o} {d}", "how risky is a shipment from {o} to {d} {when}",
    ],
    "plan_route": [
        "best route from {o} to {d} for {c}", "find a less risky path from {o} to {d}", "how should i route {c} from {o} to {d}",
        "which path from {o} to {d}", "route {o} to {d}", "safest way to get from {o} to {d}", "fastest route {o} {d}",
        "recommend a route from {o} to {d} {when}", "alternative routes between {o} and {d}", "how to go from {o} to {d}",
        "path options {o} to {d}", "is there a better route than the usual from {o} to {d}", "should we go via another way to {d} from {o}",
        "plan a route for {c} {o} to {d}", "lowest eta route from {o} to {d}", "route that avoids delays from {o} to {d}",
        "which corridor should {c} from {o} to {d} use", "compare routes {o} {d}", "shortest path {o} to {d}",
        "risk aware routing from {o} to {d}", "route planning {o} {d} {when}",
    ],
    "assign_rakes": [
        "allocate rakes to the {n} pending indents", "assign rakes to indents", "solve the rake allocation for {n} orders",
        "which rake should serve each indent", "optimise rake assignment", "run the allocation", "match empty rakes to orders",
        "dispatch plan for {n} indents", "allocate rakes in the {r} region", "assign rakes to pending demands",
        "how should we allocate our empty rakes", "plan rake allocation for today", "run the optimiser for {n} indents",
        "who gets which rake", "allocate rakes using distance only", "minimise empty running for the pending orders",
        "rake to indent assignment", "best assignment of rakes for {r} indents", "optimize allocation of {n} indents",
        "fulfil the pending indents", "schedule rakes for open orders",
    ],
    "consolidate_pickups": [
        "consolidate pickups from {o}: {s1} {t1}t, {s2} {t2}t, {s3} {t3}t", "plan a milk run from {o} to {s1} and {s2}",
        "multi-stop pickup from {o} covering {s1} {t1} tons and {s2} {t2} tons", "combine loads at {s1} {s2} and {s3} starting from {o}",
        "one rake to collect from {s1} and {s2}, depot {o}", "vehicle routing from depot {o} for {s1} {s2}",
        "consolidation plan depot {o} stops {s1} {t1} {s2} {t2}", "pick up {t1} t at {s1} and {t2} t at {s2} from {o}",
        "how many rakes to collect loads at {s1}, {s2}, {s3} from {o}", "merge small loads at {s1} and {s2} into rakes from {o}",
        "cluster pickups around {o}: {s1}, {s2}, {s3}", "plan pickups {s1} {s2} {s3} out of {o}",
    ],
    "find_bottlenecks": [
        "which stations are the biggest bottlenecks", "top {n} critical stations", "where are the chokepoints",
        "most congested junctions", "which nodes are most critical", "show me bottlenecks", "network bottleneck analysis",
        "which stations carry the most through traffic", "critical points in the network", "betweenness centrality ranking",
        "where would a disruption hurt most", "single points of failure in the network", "most important junctions",
        "which stations should we upgrade first", "rank stations by criticality",
    ],
    "what_if_closure": [
        "what happens if we close the segment between {o} and {d}", "what if {o} station is shut for a day",
        "impact of closing {o}", "simulate an outage at {o}", "if the line {o} {d} is blocked what happens",
        "{o} is closed for maintenance, what is the impact", "what if the {o} to {d} section goes down",
        "suppose {o} junction is unavailable", "scenario: block {o}", "how many flows reroute if {o} closes",
        "disruption at {o}, how bad", "close the track between {o} and {d}", "track maintenance block {o} {d} impact",
        "what if there's a derailment between {o} and {d}", "flood closes {o}, what now",
    ],
    "forecast_demand": [
        "forecast {c} demand for the next {days} days", "how much {c} will we move next month", "demand outlook for {c}",
        "predict tonnage for the next {days} days", "expected bookings next week", "forecast total demand",
        "{c} volume forecast", "what will {c} demand look like over the next {days} days", "tonnage forecast next fortnight",
        "how many tons of {c} next month", "future demand for {c}", "projection of {c} loading", "will {c} demand go up",
        "demand forecast for all commodities", "next {days} days {c} forecast", "expected freight volume coming weeks",
    ],
    "rake_health": [
        "which rakes are most likely to fail soon", "rakes due for maintenance", "show high risk rakes",
        "fleet health", "which wagons need inspection", "breakdown risk by rake", "top {n} rakes by failure risk",
        "rakes likely to break down at {o}", "maintenance priorities", "predictive maintenance list",
        "how healthy is our fleet", "which rakes should go to the workshop", "failure risk at {o}",
        "rakes with poor condition", "risk of rake failure next 30 days",
    ],
    "stations_near": [
        "which stations are within {km} km of {o}", "stations near {o}", "what's around {o}", "terminals close to {o}",
        "stations within a {km} km radius of {o}", "nearby stations to {o}", "what is within {km} kilometres of {o}",
        "list stations close to {o}", "nearest stations to {o}", "find sidings near {o} within {km} km",
    ],
    "help": [
        "hi", "hello", "hey there", "what can you do", "help", "thanks", "thank you", "who are you",
        "how do i use this", "what questions can i ask", "good morning", "ok", "cool", "what is freightiq",
        "can you help me", "options", "menu",
    ],
}

_WHEN = ["tomorrow", "today", "next monday", "on friday", "tomorrow at 6 pm", "in 3 days", "15 jan", "in july",
         "during the monsoon", "this evening", ""]


def training_data(per_template: int = 3, seed: int = 7) -> tuple[list[str], list[str]]:
    rng = random.Random(seed)
    names = []
    for code, name, *_ in STATIONS:
        names += [code, name.split(" (")[0], name.split(" (")[0].lower()]
    comms = [w for ws in _COMMODITY_WORDS.values() for w in ws[:2]]
    X, y = [], []
    for intent, temps in TEMPLATES.items():
        for t in temps:
            for _ in range(per_template if "{" in t else 1):
                s = t.format(o=rng.choice(names), d=rng.choice(names), c=rng.choice(comms), when=rng.choice(_WHEN),
                             n=rng.choice([10, 20, 30, 40, 60, 80]), r=rng.choice(REGIONS).lower(),
                             days=rng.choice([7, 14, 21, 28]), km=rng.choice([50, 100, 150, 200, 300]),
                             s1=rng.choice(names), s2=rng.choice(names), s3=rng.choice(names),
                             t1=rng.choice([600, 900, 1200]), t2=rng.choice([800, 1500]), t3=rng.choice([700, 1000]))
                if rng.random() < 0.3:
                    s = s.capitalize() + rng.choice(["?", ".", "", " please"])
                X.append(mask(s))
                y.append(intent)
    return X, y


def build_model():
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline, make_union
    from sklearn.feature_extraction.text import TfidfVectorizer
    return make_pipeline(
        make_union(TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1),
                   TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
        LogisticRegression(alpha=1 / 8.0, max_iter=3000))


def train(seed: int = 7) -> dict:
    from sklearn.model_selection import cross_val_score
    X, y = training_data(seed=seed)
    model = build_model()
    cv = cross_val_score(build_model(), X, y, cv=5, scoring="accuracy")
    model.fit(X, y)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics = {"examples": len(X), "intents": len(set(y)), "cv_accuracy": round(float(cv.mean()), 4)}
    joblib.dump({"model": model, "metrics": metrics}, MODEL_PATH)
    load.cache_clear()
    return metrics


@lru_cache(maxsize=1)
def load():
    if not MODEL_PATH.exists():
        train()
    return joblib.load(MODEL_PATH)


def classify(text: str) -> list[tuple[str, float]]:
    """Intents with probabilities, best first."""
    m = load()["model"]
    p = m.predict_proba([mask(text)])[0]
    order = np.argsort(-p)
    return [(str(m.classes_[i]), float(p[i])) for i in order]


# ------------------------------------------------------------------ routing with follow-ups and clarification

_FOLLOWUP = re.compile(r"^\s*(and|what about|how about|same|also|now|then|instead|ok(ay)?,?|but|for|with|what if it|"
                       r"and if|and for|and with|try)\b", re.I)
_DESCRIBE = {
    "network_kpis": "network status and KPIs", "predict_delay": "a delay and ETA prediction for a shipment",
    "plan_route": "route options between two stations", "assign_rakes": "rake allocation for pending indents",
    "consolidate_pickups": "a multi-stop pickup plan", "find_bottlenecks": "the most critical stations",
    "what_if_closure": "the impact of closing a station or line", "forecast_demand": "a demand forecast",
    "rake_health": "rakes with high failure risk", "stations_near": "stations within a radius",
}
CONFIDENCE = 0.35


def route(question: str, context: dict | None = None, force: str | None = None) -> dict:
    """Decide the tool and arguments.

    Returns {"tool", "args", "confidence", "followup"} or, when unsure or something is missing,
    {"clarify": text, "suggestions": [...]}.
    """
    e = extract(question)
    ranked = classify(question)
    intent, conf = ranked[0]
    if force in _DESCRIBE:  # the user picked a tool from a clarifying question
        intent, conf, context = force, 1.0, None
    prev = (context or {}).get("tool")
    prev_args = dict((context or {}).get("args") or {})
    new_info = any(e[k] for k in ("stations", "commodity", "departure", "days", "indents", "top_n", "radius_km", "region"))
    followup = bool(prev) and new_info and (bool(_FOLLOWUP.match(question)) or (conf < 0.5 and len(question.split()) <= 7)
                               or (context.get("pending") and not (conf >= 0.85 and intent != prev)))
    if followup:
        intent = prev
    if intent == "help" or (not followup and conf < CONFIDENCE):
        opts = [t for t, _ in ranked if t != "help"][:2]
        return {"clarify": ("I can help with " + "; ".join(_DESCRIBE[t] for t in _DESCRIBE) + ". "
                            "Use station codes or names, e.g. \"Will coal from DHN to JNPT tomorrow be late?\"")
                if intent == "help" else
                f"I'm not sure what you need. Did you mean {_DESCRIBE[opts[0]]} or {_DESCRIBE[opts[1]]}?",
                "suggestions": [] if intent == "help" else opts, "confidence": conf, "intent": intent}

    base = {k: v for k, v in prev_args.items() if v is not None} if followup else {}
    args = _args_for(intent, e, base, question)
    missing = _missing(intent, args)
    if missing:
        return {"clarify": missing, "suggestions": [], "confidence": conf, "intent": intent,
                "partial": {"tool": intent, "args": args}}
    return {"tool": intent, "args": args, "confidence": conf, "followup": followup}


def _args_for(tool: str, e: dict, base: dict, q: str) -> dict:
    a = dict(base)
    st = e["stations"]
    if tool in ("predict_delay", "plan_route"):
        if len(st) >= 2:
            a["origin"], a["destination"] = e["origin"], e["destination"]
        elif len(st) == 1 and base:
            # one new station in a follow-up: replace the side the question points at
            if re.search(r"\bfrom\b", q, re.I):
                a["origin"] = st[0]
            else:
                a["destination"] = st[0]
        elif len(st) == 1:
            a["origin"] = st[0]
        if e["commodity"]:
            a["commodity"] = e["commodity"]
        a.setdefault("commodity", "Coal")
        if e["departure"]:
            a["departure"] = e["departure"]
        if e["tons"]:
            a["tons"] = e["tons"]
    elif tool == "assign_rakes":
        if e["indents"]:
            a["max_indents"] = min(e["indents"], 120)
        a.setdefault("max_indents", 60)
        if re.search(r"distance only|without ml|no ml|naive", q, re.I):
            a["use_ml_costs"] = False
        a.setdefault("use_ml_costs", True)
        if e["region"]:
            a["region"] = e["region"]
    elif tool == "consolidate_pickups":
        found = e["found"]
        depot = None
        m = re.search(r"\b(?:from|depot|starting at|out of|based at)\s*:?\s*", q, re.I)
        if m:
            after = [c for p, c in found if p >= m.end() - 1]
            depot = after[0] if after else None
        depot = depot or (st[0] if st else base.get("depot"))
        loads = find_stop_loads(q, [(p, c) for p, c in found if c != depot])
        stops = {c: loads.get(c, 1000.0) for _, c in found if c != depot} or base.get("stops", {})
        a.update({"depot": depot, "stops": stops})
    elif tool == "find_bottlenecks":
        if e["top_n"]:
            a["top_n"] = min(e["top_n"], 30)
        a.setdefault("top_n", 8)
    elif tool == "what_if_closure":
        if len(st) >= 2 and re.search(r"between|segment|line|section|track|link|->|-|to", q, re.I):
            a = {"segments": [[st[0], st[1]]]}
        elif st:
            a = {"stations": st[:3]}
    elif tool == "forecast_demand":
        if e["commodity"]:
            a["commodity"] = e["commodity"]
        elif re.search(r"\b(all|total|overall)\b", q, re.I):
            a["commodity"] = "All"
        a.setdefault("commodity", "All")
        if e["days"]:
            a["days"] = max(1, min(e["days"], 28))
        a.setdefault("days", 28)
    elif tool == "rake_health":
        if e["top_n"]:
            a["top_n"] = min(e["top_n"], 50)
        a.setdefault("top_n", 10)
        if st:
            a["station"] = st[0]
    elif tool == "stations_near":
        if st:
            a["station"] = st[0]
        if e["radius_km"]:
            a["radius_km"] = e["radius_km"]
        a.setdefault("radius_km", 200.0)
    return a


def _missing(tool: str, a: dict) -> str | None:
    if tool in ("predict_delay", "plan_route"):
        if not a.get("origin") or not a.get("destination"):
            have = a.get("origin")
            return (f"Where is it going from {have}?" if have else
                    "Which origin and destination? For example: \"DHN to JNPT\".")
        if a["origin"] == a["destination"]:
            return "The origin and destination are the same station. Which two stations do you mean?"
    if tool == "consolidate_pickups" and (not a.get("depot") or not a.get("stops")):
        return "Tell me the depot and the pickup stops with tons, e.g. \"from JNPT: PUNE 1200t, SUR 900t\"."
    if tool == "stations_near" and not a.get("station"):
        return "Near which station? For example: \"stations within 150 km of HWH\"."
    if tool == "what_if_closure" and not (a.get("stations") or a.get("segments")):
        return "Which station or line should I close? For example: \"close DDU\" or \"close the line between ET and NGP\"."
    return None
