"""Lightweight intent classification and slot extraction.

Design notes
------------
* Classification is deterministic and testable. It uses a weighted lexicon
  (not a single fragile keyword check), recognises crop names from the crop
  knowledge module, and falls back safely to ``general_weather``.
* Follow-up answers such as "next week" or "irrigated" inherit the intent and
  slots of the recent conversation. No server-side session state is required:
  the client sends history and the backend re-derives slots from it.
* Date parsing is deliberately small (no new dependency) and supports the
  phrases this assistant advertises. Unparseable dates are treated as missing,
  which triggers a follow-up question rather than a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, List, Optional, Sequence, Tuple

from crops import CROPS, CropRequirement, find_crops

INTENTS = (
    "general_weather",
    "agriculture",
    "travel",
    "activity",
    "weather_risk",
)
SPECIFIC_INTENTS = ("agriculture", "travel", "activity", "weather_risk")

INTENT_LABELS = {
    "general_weather": "General weather",
    "agriculture": "Agriculture",
    "travel": "Travel",
    "activity": "Outdoor activity",
    "weather_risk": "Weather risk",
}


@dataclass
class DateRange:
    start: date
    end: date
    label: str
    explicit: bool = True
    out_of_range: bool = False

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass
class IntentResult:
    intent: str
    confidence: float
    scores: dict = field(default_factory=dict)
    signals: List[str] = field(default_factory=list)
    inherited: bool = False


@dataclass
class Slots:
    crops: List[str] = field(default_factory=list)
    unknown_crop: Optional[str] = None
    activity: Optional[str] = None
    activity_label: Optional[str] = None
    date_range: Optional[DateRange] = None
    soil_type: Optional[str] = None
    irrigation: Optional[str] = None
    destination: Optional[str] = None
    origin: Optional[str] = None
    travel_mode: Optional[str] = None
    travel_requested: bool = False
    road_requested: bool = False
    vehicle: Optional[str] = None
    departure_time: Optional[str] = None
    departure_explicit: bool = False
    departure_note: str = ""
    travel_dates: List[DateRange] = field(default_factory=list)
    compare_dates: bool = False
    compare_departures: bool = False


# ---------------------------------------------------------------------------
# Lexicons (weight, signal label). These are *signals*, not the whole logic:
# crops and date/activity slots add additional evidence to the score.
# ---------------------------------------------------------------------------

LEXICONS: dict[str, List[Tuple[str, float, str]]] = {
    "agriculture": [
        (r"\bcan\s+i\s+grow\b", 4.0, "can I grow"),
        (r"\bsuitable\s+for\s+(sowing|planting|growing)\b", 4.0, "suitable for sowing/planting"),
        (r"\b(grow|growing|sow|sowing|plant|planting|harvest|harvesting|cultivat\w*)\b", 2.0, "grow/sow/plant"),
        (r"\b(irrigat\w*|fertiliz\w*|pesticid\w*)\b", 2.0, "irrigation/inputs"),
        (r"\b(crop|crops|farm|farmer|farming|agriculture|agri|field|fields|yield|soil|paddy|orchard|greenhouse)\b", 1.5, "crop/farm terms"),
        (r"\brainfall\b", 0.75, "rainfall"),
        (r"\b(dry|drought|waterlog\w*|water\s+stress)\b", 1.0, "water stress terms"),
    ],
    "travel": [
        (r"\bsafe\s+to\s+travel\b", 5.0, "safe to travel"),
        (r"\bsafe\s+to\s+drive\b", 5.5, "safe to drive"),
        (r"\bis\s+it\s+safe\s+to\s+(?:drive|ride)\b", 5.0, "safe to drive/ride"),
        (r"\bbest\s+time\s+to\s+(?:leave|depart|set\s+off)\b", 5.5, "best time to leave"),
        (r"\bwhen\s+should\s+(?:i|we)\s+(?:leave|depart|set\s+off)\b", 5.0, "when to leave"),
        (r"\bdeparture\s+windows?\b", 5.0, "departure window"),
        (r"\b(?:compare|versus|vs\.?)\b.*\b(?:drive|route|travel|departure|tomorrow|day\s+after)\b", 4.0, "compare travel options"),
        (r"\bdrive\s+from\b", 4.5, "drive from"),
        (r"\bfrom\s+.+?\s+to\s+.+", 3.0, "origin to destination"),
        (r"\b(?!how\b|what\b|when\b|where\b|which\b|who\b|why\b|is\b|it\b|should\b|can\b|do\b|does\b|will\b|the\b|a\b|an\b)[a-z][a-z.'-]{2,}(?:\s+[a-z][a-z.'-]{2,}){0,2}\s+to\s+(?!leave\b|depart\b|drive\b|travel\b|go\b)[a-z][a-z.'-]{2,}(?:\s+[a-z][a-z.'-]{2,}){0,2}\b", 2.5, "place to place"),
        (r"\bbest\s+day\s+(?:for|to)\s+travel\b", 5.0, "best day to travel"),
        (r"\bpostpone\s+(?:my\s+|the\s+)?trip\b", 5.0, "postpone trip"),
        (r"\bshould\s+i\s+travel\b", 4.0, "should I travel"),
        (r"\b(travel|travelling|traveling|trip|journey|vacation|holiday)\b", 3.0, "travel/trip"),
        (r"\b(flight|fly|flying|drive|driving|commute|depart|return|itinerary|road\s+trip)\b", 2.0, "travel mode/plan"),
        (r"\b(destination|route|waypoint|origin|transit|layover)\b", 1.5, "route/destination"),
        (r"\bvisit(?:ing)?\b", 2.0, "visit"),
    ],
    "activity": [
        (r"\b(hike|hiking|trek|trekking|camping|camp|campsite)\b", 3.0, "hiking/camping"),
        (r"\b(picnic|wedding|festival|concert|ceremony|party|barbecue|bbq|fair|market)\b", 3.0, "event"),
        (r"\b(football|soccer|cricket|baseball|tennis|golf|marathon|race|match|game|athletics)\b", 3.0, "sports"),
        (r"\b(running|jogging|jog|cycling|biking|bike|bicycle)\b", 3.0, "running/cycling"),
        (r"\b(gardening|garden|lawn|mowing)\b", 3.0, "gardening"),
        (r"\b(construction|building\s+work|concrete|roofing|roof\s+repair|scaffold|crane|renovation|painting)\b", 3.0, "construction"),
        (r"\b(fishing|angling|boating|kayak\w*|sailing|canoe\w*)\b", 3.0, "water activity"),
        (r"\b(photography|photo\s+shoot|drone|filming|kite(?:\s+flying)?)\b", 2.5, "photography/kite"),
        (r"\b(outdoor|outside|open\s+air)\b", 1.5, "outdoor"),
        (r"\b(good|okay|ok|fine)\s+(day|weather|time)\s+(for|to)\b", 1.5, "suitability phrase"),
        (r"\bcan\s+(?:i|we)\s+(?:go|do|have|play|host)\b", 1.0, "can I/we ..."),
    ],
    "weather_risk": [
        (r"\bweather\s+risk\w*\b", 5.0, "weather risk"),
        (r"\b(risk|risks|hazard\w*|danger\w*|safety)\b", 3.0, "risk/hazard"),
        (r"\b(thunderstorm\w*|lightning|storm\w*|flood\w*|heat\s?wave|wildfire|air\s+quality)\b", 3.0, "severe hazard"),
        (r"\b(freeze|frost|severe|extreme|alerts?|warnings?)\b", 2.5, "alert/extreme"),
        (r"\bdamage\w*\b", 1.5, "damage"),
        (r"\bwatch\s+(?:out\s+)?for\b", 1.0, "watch for"),
    ],
    "general_weather": [
        (r"\bwhat(?:'s|\s+is)\s+the\s+weather\b", 4.0, "what's the weather"),
        (r"\bweekend\s+forecast\b", 3.0, "weekend forecast"),
        (r"\b(how\s+(?:hot|cold|windy|warm))\b", 3.0, "how hot/cold"),
        (r"\bwill\s+it\s+rain\b", 3.0, "will it rain"),
        (r"\b(weather|forecast)\b", 2.0, "weather/forecast"),
        (r"\b(temperature|temp)\b", 2.0, "temperature"),
        (r"\b(umbrella|raincoat|jacket|dress|clothing)\b", 2.0, "what to wear"),
        (r"\b(rain|rainy|sunny|cloudy|snow|humid|windy|foggy|warm|cool)\b", 1.5, "conditions"),
        (r"\b(today|tonight|tomorrow)\b", 0.5, "day reference"),
    ],
}

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_RE = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)"
)
_WEEKDAYS = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}
_WEEKDAY_RE = r"(monday|mon|tuesday|tue|tues|wednesday|wed|thursday|thu|thur|thurs|friday|fri|saturday|sat|sunday|sun)"


def normalize(text: str) -> str:
    text = (text or "").lower().replace("–", "-").replace("—", "-")
    text = text.replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


def _content(item) -> str:
    return getattr(item, "content", str(item))


def _role(item) -> str:
    return getattr(item, "role", "user")


# ---------------------------------------------------------------------------
# Date parsing
# ---------------------------------------------------------------------------

def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _make_range(start: date, end: date, label: str, explicit: bool, today: date) -> DateRange:
    if end < start:
        start, end = end, start
    return DateRange(
        start=start,
        end=end,
        label=label,
        explicit=explicit,
        out_of_range=(start < today - timedelta(days=1) or end > today + timedelta(days=16)),
    )


def _label_for(start: date, end: date) -> str:
    if start == end:
        return start.strftime("%a %d %b %Y")
    return f"{start.strftime('%a %d %b')} – {end.strftime('%a %d %b %Y')}"


def _month_date(raw_text: str, today: date) -> List[date]:
    """Find month/day dates such as "Dec 10", "10 December" (year optional)."""
    lower = normalize(raw_text)
    found: List[Tuple[int, date]] = []
    seen: set[Tuple[int, int, int]] = set()

    for m in re.finditer(rf"\b{_MONTH_RE}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", lower):
        month = _MONTHS[m.group(1)[:3]]
        day = int(m.group(2))
        for year in (today.year, today.year + 1):
            d = _safe_date(year, month, day)
            if d and d >= today - timedelta(days=30):
                key = (d.year, d.month, d.day)
                if key not in seen:
                    seen.add(key)
                    found.append((m.start(), d))
                break

    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH_RE}\b", lower):
        month = _MONTHS[m.group(2)[:3]]
        day = int(m.group(1))
        for year in (today.year, today.year + 1):
            d = _safe_date(year, month, day)
            if d and d >= today - timedelta(days=30):
                key = (d.year, d.month, d.day)
                if key not in seen:
                    seen.add(key)
                    found.append((m.start(), d))
                break

    found.sort(key=lambda item: item[0])
    return [d for _, d in found]


def find_date_range(text: str, today: Optional[date] = None) -> Optional[DateRange]:
    """Parse a user-supplied date or window. Returns None if nothing is understood."""
    today = today or date.today()
    raw = text or ""
    lower = normalize(raw)

    # 1. Explicit ISO dates (one date or a start/end pair).
    iso = re.findall(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", raw)
    iso_dates = [d for d in (_safe_date(int(y), int(m), int(day)) for y, m, day in iso) if d]
    if iso_dates:
        start = iso_dates[0]
        end = iso_dates[1] if len(iso_dates) > 1 else iso_dates[0]
        return _make_range(start, end, _label_for(start, end), True, today)

    # 2. Month/day names ("10-12 December", "Dec 10 to Dec 12").
    month_range_1 = re.search(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:-|to|until)\s*(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH_RE}\b",
        lower,
    )
    if month_range_1:
        month = _MONTHS[month_range_1.group(3)[:3]]
        start = _safe_date(today.year, month, int(month_range_1.group(1)))
        end = _safe_date(today.year, month, int(month_range_1.group(2)))
        if start and end:
            if end < today - timedelta(days=30):
                start = _safe_date(today.year + 1, month, int(month_range_1.group(1)))
                end = _safe_date(today.year + 1, month, int(month_range_1.group(2)))
            if start and end:
                return _make_range(start, end, _label_for(start, end), True, today)

    month_range_2 = re.search(
        rf"\b{_MONTH_RE}\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:-|to|until)\s*(\d{{1,2}})(?:st|nd|rd|th)?\b",
        lower,
    )
    if month_range_2:
        month = _MONTHS[month_range_2.group(1)[:3]]
        start = _safe_date(today.year, month, int(month_range_2.group(2)))
        end = _safe_date(today.year, month, int(month_range_2.group(3)))
        if start and end:
            if end < today - timedelta(days=30):
                start = _safe_date(today.year + 1, month, int(month_range_2.group(2)))
                end = _safe_date(today.year + 1, month, int(month_range_2.group(3)))
            if start and end:
                return _make_range(start, end, _label_for(start, end), True, today)

    month_dates = _month_date(raw, today)
    if month_dates:
        start = month_dates[0]
        end = month_dates[1] if len(month_dates) > 1 else start
        return _make_range(start, end, _label_for(start, end), True, today)

    # 3. "2-3 day trip" / "3-day visit" / "for 3 days".
    m = re.search(
        r"\b(\d{1,2})(?:\s*-\s*(\d{1,2}))?\s*-?\s*day\s*(?:trip|travel|journey|visit)\b",
        lower,
    )
    if m:
        n = int(m.group(2) or m.group(1))
        start = today
        end = today + timedelta(days=max(0, n - 1))
        return _make_range(start, end, _label_for(start, end), True, today)

    # 4. "next 2-3 days", "for the next 5 days".
    m = re.search(
        r"\bnext\s+(\d{1,2})(?:\s*-\s*(\d{1,2}))?\s*days?\b", lower
    )
    if m:
        n = int(m.group(2) or m.group(1))
        start = today
        end = today + timedelta(days=max(0, n - 1))
        return _make_range(start, end, _label_for(start, end), True, today)

    # 5. "in 2-3 days".
    m = re.search(r"\bin\s+(\d{1,2})(?:\s*-\s*(\d{1,2}))?\s*days?\b", lower)
    if m:
        lo = int(m.group(1))
        hi = int(m.group(2) or m.group(1))
        start = today + timedelta(days=lo)
        end = today + timedelta(days=hi)
        return _make_range(start, end, _label_for(start, end), True, today)

    # 6. "for 3 days".
    m = re.search(r"\bfor\s+(\d{1,2})\s*days?\b", lower)
    if m:
        n = int(m.group(1))
        start = today
        end = today + timedelta(days=max(0, n - 1))
        return _make_range(start, end, _label_for(start, end), True, today)

    # 7. Relative day words.
    if re.search(r"\bday\s+after\s+tomorrow\b", lower):
        d = today + timedelta(days=2)
        return _make_range(d, d, _label_for(d, d), True, today)
    if re.search(r"\btomorrow\b", lower):
        d = today + timedelta(days=1)
        return _make_range(d, d, _label_for(d, d), True, today)
    if re.search(r"\b(today|tonight|this\s+afternoon|this\s+evening)\b", lower):
        return _make_range(today, today, _label_for(today, today), True, today)

    # 8. Weekends / weeks.
    if re.search(r"\bnext\s+weekend\b", lower):
        wd = today.weekday()
        if wd == 5:
            saturday = today
        elif wd == 6:
            saturday = today - timedelta(days=1)
        else:
            saturday = today + timedelta(days=5 - wd)
        saturday += timedelta(days=7)
        sunday = saturday + timedelta(days=1)
        return _make_range(saturday, sunday, _label_for(saturday, sunday), True, today)
    if re.search(r"\b(this\s+)?weekend\b", lower):
        wd = today.weekday()
        if wd == 5:
            saturday = today
        elif wd == 6:
            saturday = today - timedelta(days=1)
        else:
            saturday = today + timedelta(days=5 - wd)
        end = saturday + timedelta(days=1)
        if today.weekday() == 6:
            start = today
        else:
            start = saturday
        return _make_range(start, end, _label_for(start, end), True, today)
    if re.search(r"\bnext\s+week\b", lower):
        days_to_monday = (7 - today.weekday()) % 7
        if days_to_monday == 0:
            days_to_monday = 7
        start = today + timedelta(days=days_to_monday)
        end = start + timedelta(days=6)
        return _make_range(start, end, _label_for(start, end), True, today)
    if re.search(r"\bthis\s+week\b", lower):
        # For a forecast assistant, "this week" is most useful as the coming
        # seven days (especially late in the week, when the calendar week is over).
        end = today + timedelta(days=6)
        return _make_range(today, end, _label_for(today, end), True, today)

    # 9. Weekday names ("on Friday", "this Saturday").
    m = re.search(rf"\b(?:(next|this)\s+)?{_WEEKDAY_RE}\b", lower)
    if m and not re.search(r"\bweekend\b", lower):
        target = _WEEKDAYS[m.group(2)]
        diff = (target - today.weekday()) % 7
        d = today + timedelta(days=diff)
        if m.group(1) == "next" and diff == 0:
            d = today + timedelta(days=7)
        return _make_range(d, d, _label_for(d, d), True, today)

    return None


def parse_iso_range(start_str: Optional[str], end_str: Optional[str]) -> Optional[DateRange]:
    if not start_str and not end_str:
        return None
    today = date.today()
    try:
        start = date.fromisoformat(start_str) if start_str else date.fromisoformat(end_str)
        end = date.fromisoformat(end_str) if end_str else start
    except (TypeError, ValueError):
        return None
    return _make_range(start, end, _label_for(start, end), True, today)


# ---------------------------------------------------------------------------
# Road-travel parsing
# ---------------------------------------------------------------------------

_ROAD_STOP_RE = (
    r"(?:tomorrow|today|tonight|on|by|at|via|for|next|this|with|using|and|or|"
    r"between|around|before|after|if|when|while|during|early|late|morning|"
    r"afternoon|evening|night|depart(?:ing|ure)?|leav(?:e|ing)|return(?:ing)?|"
    r"back|please|safely|safety|leave|depart|start|drive|driving|travel|"
    r"travelling|traveling|go|going|get|set|take|avoid|check|compare|know|see)"
)

_ROAD_BAD_PLACE_WORDS = {
    "safe", "safely", "drive", "driving", "drove", "route", "road", "travel",
    "travelling", "traveling", "trip", "journey", "best", "time", "leave",
    "leaving", "depart", "departing", "compare", "weather", "forecast", "what",
    "when", "where", "which", "should", "could", "would", "is", "it", "my",
    "the", "a", "an", "and", "or", "to", "from", "day", "after", "before",
    "tomorrow", "today", "tonight", "morning", "afternoon", "evening", "night",
}


def _clean_place(value: str) -> Optional[str]:
    candidate = re.sub(r"\s+", " ", (value or "").strip(" .,;:!?")).strip()
    candidate = re.sub(r"^(?:the|my|our)\s+", "", candidate, flags=re.I).strip()
    if not candidate or len(candidate) > 80:
        return None
    lower = candidate.lower()
    if lower in _STOP_PLACES:
        return None
    words = re.findall(r"[a-z0-9']+", lower)
    if not words or any(word in _ROAD_BAD_PLACE_WORDS for word in words):
        return None
    return candidate


def detect_road_places(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract origin/destination from road-style phrasing, including lowercase text."""
    if not text:
        return None, None
    raw = text.strip()

    # Strongest form: "from X to Y".
    m = re.search(
        rf"\bfrom\s+(.+?)\s+(?:to|towards?)\s+(.+?)(?=\s+{_ROAD_STOP_RE}\b|[,.;!?]|$)",
        raw,
        re.I,
    )
    if m:
        origin = _clean_place(m.group(1))
        destination = _clean_place(m.group(2))
        if origin and destination:
            return origin, destination

    # Road verb with a destination: "drive to Mysuru".
    m = re.search(
        rf"\b(?:drive|driving|ride|riding|travel|travelling|traveling|commute|go|going)\s+"
        rf"(?:from\s+.+?\s+)?(?:to|towards?)\s+(.+?)(?=\s+{_ROAD_STOP_RE}\b|[,.;!?]|$)",
        raw,
        re.I,
    )
    if m:
        destination = _clean_place(m.group(1))
        if destination:
            origin_m = re.search(
                rf"\bfrom\s+(.+?)(?=\s+{_ROAD_STOP_RE}\b|[,.;!?]|$)", raw, re.I
            )
            origin = _clean_place(origin_m.group(1)) if origin_m else None
            return origin, destination

    # "from X" on its own.
    m = re.search(
        rf"\bfrom\s+(.+?)(?=\s+{_ROAD_STOP_RE}\b|[,.;!?]|$)", raw, re.I
    )
    if m:
        origin = _clean_place(m.group(1))
        if origin:
            return origin, None

    # Plain "X to Y" (validate both sides to avoid "safe to drive").
    for m in re.finditer(
        rf"\b([A-Za-z][A-Za-z0-9 .'\-]{{1,60}}?)\s+to\s+"
        rf"([A-Za-z][A-Za-z0-9 .'\-]{{1,60}}?)(?=\s+{_ROAD_STOP_RE}\b|[,.;!?]|$)",
        raw,
        re.I,
    ):
        origin = _clean_place(m.group(1))
        destination = _clean_place(m.group(2))
        if origin and destination:
            return origin, destination

    # Last resort: "to Y" in an explicitly road-ish message.
    if re.search(r"\b(?:drive|driving|ride|riding|road|route|commute)\b", raw, re.I):
        m = re.search(
            rf"\b(?:to|towards?)\s+(.+?)(?=\s+{_ROAD_STOP_RE}\b|[,.;!?]|$)",
            raw,
            re.I,
        )
        if m:
            destination = _clean_place(m.group(1))
            if destination:
                return None, destination

    return None, None


def detect_road_vehicle(text: str) -> Optional[str]:
    """Return an explicitly supplied road vehicle; never infer one from 'drive'."""
    lower = normalize(text)
    if re.search(r"\b(motorcycle|motorbike|motor\s+bike|two[\s-]?wheeler|scooter)\b", lower):
        return "motorcycle"
    if re.search(r"\b(bus|coach)\b", lower):
        return "bus"
    if re.search(r"\b(car|automobile|suv|sedan|hatchback|taxi|cab)\b", lower):
        return "car"
    return None


def detect_road_requested(text: str) -> bool:
    lower = normalize(text)
    if re.search(r"\b(flight|flying|plane|air\s+travel|train|rail)\b", lower):
        return False
    if re.search(
        r"\b(drive|driving|drove|road\s+trip|road\s+travel|route|waypoint|"
        r"commute|by\s+road|from\s+.+?\s+to\s+.+)\b",
        lower,
    ):
        return True
    if re.search(
        r"\b(?!how\b|what\b|when\b|where\b|which\b|who\b|why\b|is\b|it\b|"
        r"should\b|can\b|do\b|does\b|will\b|the\b|a\b|an\b|safe\b|best\b|time\b|"
        r"travel\b|travelling\b|traveling\b|go\b|going\b|drive\b|driving\b|ride\b|"
        r"riding\b|commute\b|to\b|and\b|or\b|with\b|for\b|from\b)"
        r"[a-z][a-z.'-]{2,}(?:\s+[a-z][a-z.'-]{2,}){0,2}\s+to\s+"
        r"(?!leave\b|depart\b|drive\b|travel\b|go\b)"
        r"[a-z][a-z.'-]{2,}(?:\s+[a-z][a-z.'-]{2,}){0,2}\b",
        lower,
    ):
        return True
    if re.search(
        r"\b(best\s+time\s+to\s+(?:leave|depart|set\s+off)|"
        r"when\s+should\s+(?:i|we)\s+(?:leave|depart|set\s+off)|departure\s+windows?)\b",
        lower,
    ):
        return True
    return False


def detect_compare_departures(text: str) -> bool:
    lower = normalize(text)
    return bool(
        re.search(
            r"\b(best\s+time\s+to\s+(?:leave|depart|set\s+off)|"
            r"when\s+should\s+(?:i|we)\s+(?:leave|depart|set\s+off)|"
            r"compare\s+(?:departure|leave|travel)\s+times?|departure\s+windows?)\b",
            lower,
        )
    )


def _clock_value(hour: int, minute: int, meridiem: Optional[str]) -> Optional[str]:
    if not (0 <= minute <= 59):
        return None
    meridiem = (meridiem or "").lower().replace(".", "")
    if meridiem:
        if not (1 <= hour <= 12):
            return None
        if meridiem == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    if not (0 <= hour <= 23):
        return None
    return f"{hour:02d}:{minute:02d}"


def detect_departure(text: str) -> Tuple[Optional[str], bool, str]:
    """Return (HH:MM, explicit_numeric, disclosure_note).

    Vague words such as "morning" are converted to a labelled planning estimate,
    never a silent assumption. No time is invented when the message is silent.
    """
    lower = normalize(text)
    if not lower:
        return None, False, ""

    time_pattern = re.search(
        r"\b(?:at|by|around|about|depart(?:ing)?|leave|leaving|start(?:ing)?|"
        r"set\s+off)\s+(?:at\s+|around\s+|about\s+)?"
        r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?\b"
        r"(?!\s*(?:days?|day|hours?|hrs?|km|kilomet(?:er|re)s?|people|passengers)\b)",
        lower,
    )
    if not time_pattern:
        time_pattern = re.search(
            r"\b(\d{1,2}):(\d{2})\s*(a\.?m\.?|p\.?m\.?)?\b", lower
        )
    if time_pattern:
        hour = int(time_pattern.group(1))
        minute = int(time_pattern.group(2) or 0)
        value = _clock_value(hour, minute, time_pattern.group(3))
        if value:
            return value, True, ""

    vague = re.search(
        r"\b(?:in\s+the\s+|early\s+|late\s+)?(morning|afternoon|evening|night)\b",
        lower,
    )
    if vague:
        defaults = {
            "morning": ("08:00", "Morning was supplied; this uses 08:00 as a clearly labelled planning estimate."),
            "afternoon": ("14:00", "Afternoon was supplied; this uses 14:00 as a clearly labelled planning estimate."),
            "evening": ("18:00", "Evening was supplied; this uses 18:00 as a clearly labelled planning estimate."),
            "night": ("21:00", "Night was supplied; this uses 21:00 as a clearly labelled planning estimate."),
        }
        value, note = defaults[vague.group(1)]
        return value, False, note

    return None, False, ""


def find_date_mentions(text: str, today: Optional[date] = None) -> List[date]:
    """Extract individual date mentions for comparisons, preserving order.

    Unlike ``find_date_range`` this keeps "tomorrow and Friday" as two dates
    rather than treating them as a range.
    """
    today = today or date.today()
    raw = text or ""
    lower = normalize(raw)
    spans: List[Tuple[int, int, date]] = []

    def add(start: int, end: int, value: Optional[date]) -> None:
        if not value:
            return
        for existing_start, existing_end, _ in spans:
            if start < existing_end and end > existing_start:
                return
        spans.append((start, end, value))

    for m in re.finditer(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", raw):
        value = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        add(m.start(), m.end(), value)

    for m in re.finditer(
        rf"\b{_MONTH_RE}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", lower
    ):
        month = _MONTHS[m.group(1)[:3]]
        day = int(m.group(2))
        for year in (today.year, today.year + 1):
            value = _safe_date(year, month, day)
            if value and value >= today - timedelta(days=30):
                add(m.start(), m.end(), value)
                break

    for m in re.finditer(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH_RE}\b", lower
    ):
        month = _MONTHS[m.group(2)[:3]]
        day = int(m.group(1))
        for year in (today.year, today.year + 1):
            value = _safe_date(year, month, day)
            if value and value >= today - timedelta(days=30):
                add(m.start(), m.end(), value)
                break

    for m in re.finditer(r"\bday\s+after\s+tomorrow\b", lower):
        add(m.start(), m.end(), today + timedelta(days=2))
    for m in re.finditer(r"\b(?:the\s+)?day\s+after\b(?!\s+tomorrow)", lower):
        add(m.start(), m.end(), today + timedelta(days=2))
    for m in re.finditer(r"\btomorrow\b", lower):
        add(m.start(), m.end(), today + timedelta(days=1))
    for m in re.finditer(r"\b(today|tonight|this\s+afternoon|this\s+evening)\b", lower):
        add(m.start(), m.end(), today)

    if not re.search(r"\bweekend\b", lower):
        for m in re.finditer(rf"\b(?:(next|this)\s+)?{_WEEKDAY_RE}\b", lower):
            target = _WEEKDAYS[m.group(2)]
            diff = (target - today.weekday()) % 7
            value = today + timedelta(days=diff)
            if m.group(1) == "next" and diff == 0:
                value = today + timedelta(days=7)
            add(m.start(), m.end(), value)

    spans.sort(key=lambda item: item[0])
    ordered: List[date] = []
    seen: set[date] = set()
    for _, _, value in spans:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    return ordered


def find_comparison_dates(
    text: str, today: Optional[date] = None
) -> List[DateRange]:
    """Return date-by-date comparisons only when the user asks to compare."""
    lower = normalize(text)
    today = today or date.today()
    if not re.search(
        r"\b(compare|comparison|versus|vs\.?|difference|better|rather|which|"
        r"and|or|with|than|between)\b",
        lower,
    ):
        return []
    mentions = find_date_mentions(text, today=today)
    if len(mentions) < 2:
        return []
    return [
        _make_range(value, value, _label_for(value, value), True, today)
        for value in mentions
    ]


# ---------------------------------------------------------------------------
# Slot extraction
# ---------------------------------------------------------------------------

def detect_activity(text: str) -> Optional[Tuple[str, str]]:
    """Return (canonical key, display label) for an outdoor activity."""
    lower = normalize(text)
    groups = [
        ("hiking", "hiking", ("hike", "hiking", "trek", "trekking", "trail walk")),
        ("camping", "camping", ("camp", "camping", "campsite", "tent")),
        ("sports", "sports", ("sports", "football", "soccer", "cricket", "baseball", "tennis", "golf", "match", "game", "athletics")),
        ("running", "running", ("run", "running", "jog", "jogging", "marathon", "race")),
        ("cycling", "cycling", ("cycle", "cycling", "bike", "biking", "bicycle")),
        ("gardening", "gardening", ("garden", "gardening", "lawn", "mowing")),
        ("construction", "construction", ("construction", "building work", "concrete", "roofing", "roof repair", "scaffold", "crane", "renovation", "painting")),
        ("photography", "photography", ("photography", "photo shoot", "photo", "drone", "filming")),
        ("fishing", "fishing", ("fish", "fishing", "angling")),
        ("boating", "boating", ("boat", "boating", "kayak", "kayaking", "sailing", "canoe")),
        ("kite", "kite flying", ("kite", "kite flying")),
        ("event", "outdoor event", ("wedding", "festival", "concert", "event", "party", "ceremony", "market", "fair", "barbecue", "bbq", "picnic")),
        ("generic", "outdoor activity", ("outdoor", "outside", "open air")),
    ]
    for key, label, aliases in groups:
        for alias in aliases:
            pattern = r"\b" + re.escape(alias).replace(r"\ ", r"\s+") + r"\b"
            if re.search(pattern, lower):
                return key, label
    return None


def detect_soil(text: str) -> Optional[str]:
    lower = normalize(text)
    patterns = [
        (r"\b(black|red|alluvial)\s+soil\b", None),
        (r"\bsandy\b", "Sandy"),
        (r"\bsand\b", "Sandy"),
        (r"\bclayey\b", "Clay"),
        (r"\bclay\b", "Clay"),
        (r"\bloamy\b", "Loam"),
        (r"\bloam\b", "Loam"),
        (r"\bsilty\b", "Silt"),
        (r"\bsilt\b", "Silt"),
        (r"\bchalk\w*\b", "Chalky"),
        (r"\bpeat\w*\b", "Peaty"),
    ]
    for pattern, label in patterns:
        m = re.search(pattern, lower)
        if m:
            if label is None:
                return m.group(1).title() + " soil"
            return label
    return None


def detect_irrigation(text: str) -> Optional[str]:
    lower = normalize(text)
    if re.search(r"\b(no|without|lack(?:ing)?\s+of|don't\s+have|do\s+not\s+have)\s+(?:any\s+)?irrigation\b", lower):
        return "no irrigation"
    if re.search(r"\brain[- ]?fed\b", lower):
        return "rainfed (no irrigation)"
    if re.search(r"\bdrip\b", lower):
        return "drip irrigation"
    if re.search(r"\bsprinkler\b", lower):
        return "sprinkler irrigation"
    if re.search(r"\b(canal|borewell|bore\s+well|tube\s+well|well)\b", lower):
        return "irrigation available"
    if re.search(r"\birrigat\w*\b", lower):
        return "irrigation available"
    return None


_STOP_PLACES = set(_MONTHS) | set(_WEEKDAYS) | {
    "today", "tomorrow", "tonight", "this", "next", "week", "weekend",
    "my", "our", "your", "the", "a", "an", "some", "home", "work",
    "there", "here", "area", "region", "city", "town", "village",
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
}


def detect_destination(text: str, selected_name: str = "") -> Optional[str]:
    """Best-effort place detection after 'to/in/at/near/visit' (capitalised)."""
    if not text:
        return None
    for m in re.finditer(
        r"\b(?:to|in|at|near|visit(?:ing)?)\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})",
        text,
    ):
        candidate = m.group(1).strip()
        first = candidate.split()[0].lower()
        if first in _STOP_PLACES:
            continue
        if selected_name:
            sel = selected_name.lower()
            if candidate.lower() in sel or sel.startswith(candidate.lower()):
                continue
        return candidate
    return None


def detect_origin(text: str) -> Optional[str]:
    if not text:
        return None
    m = re.search(
        r"\bfrom\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})", text
    )
    if not m:
        return None
    candidate = m.group(1).strip()
    if candidate.split()[0].lower() in _STOP_PLACES:
        return None
    return candidate


def detect_travel_mode(text: str) -> Optional[str]:
    lower = normalize(text)
    if re.search(r"\b(flight|flying|plane|air travel|fly)\b", lower):
        return "flight"
    if re.search(r"\b(train|rail)\b", lower):
        return "train"
    if re.search(r"\b(bus|coach)\b", lower):
        return "bus"
    if re.search(r"\b(drive|driving|car|road trip)\b", lower):
        return "car"
    if re.search(r"\b(bike|bicycle|cycling)\b", lower):
        return "bicycle"
    if re.search(r"\b(walk|walking|on foot)\b", lower):
        return "walking"
    return None


def _detect_unknown_crop(text: str) -> Optional[str]:
    lower = normalize(text)
    m = re.search(r"\b(?:grow|plant|sow|cultivate)\s+([a-z][a-z\-]+)\b", lower)
    if not m:
        return None
    word = m.group(1)
    stop = {
        "it", "them", "this", "that", "here", "there", "in", "on", "at",
        "my", "our", "a", "an", "the", "some", "crops", "crop", "food",
    }
    if word in stop:
        return None
    for crop in CROPS.values():
        if word in {alias.lower() for alias in crop.aliases}:
            return None
    return word


def extract_slots(
    message: str,
    history: Optional[Sequence] = None,
    today: Optional[date] = None,
) -> Slots:
    """Extract slots cumulatively from the current message + recent history."""
    today = today or date.today()
    history = list(history or [])
    user_texts = [_content(item) for item in history if _role(item) == "user"]
    all_texts = user_texts + [message]

    slots = Slots()

    # Crops: current message wins, otherwise the most recent mention.
    for text in reversed(all_texts):
        found = find_crops(text)
        if found:
            slots.crops = [crop.key for crop in found]
            break

    if not slots.crops:
        for text in reversed(all_texts):
            unknown = _detect_unknown_crop(text)
            if unknown:
                slots.unknown_crop = unknown
                break

    # Activity: most recent mention.
    for text in reversed(all_texts):
        activity = detect_activity(text)
        if activity:
            slots.activity, slots.activity_label = activity
            break

    # Dates: prefer the current message, then recent history.
    slots.date_range = find_date_range(message, today=today)
    if not slots.date_range:
        for text in reversed(user_texts):
            found = find_date_range(text, today=today)
            if found:
                slots.date_range = found
                break

    # Soil / irrigation: most recent mention.
    for text in reversed(all_texts):
        soil = detect_soil(text)
        if soil:
            slots.soil_type = soil
            break
    for text in reversed(all_texts):
        irrigation = detect_irrigation(text)
        if irrigation:
            slots.irrigation = irrigation
            break

    # Travel slots: current message first.
    for text in [message] + list(reversed(user_texts)):
        dest = detect_destination(text, selected_name="")
        if dest:
            slots.destination = dest
            break
    for text in [message] + list(reversed(user_texts)):
        origin = detect_origin(text)
        if origin:
            slots.origin = origin
            break
    slots.travel_mode = detect_travel_mode(message)
    if not slots.travel_mode:
        for text in reversed(user_texts):
            mode = detect_travel_mode(text)
            if mode:
                slots.travel_mode = mode
                break

    # Road-specific slots are cumulative so follow-ups such as "tomorrow" or
    # "what is the best time to leave?" retain the previous route.
    slots.road_requested = any(detect_road_requested(t) for t in all_texts)
    if slots.road_requested:
        ordered_texts = [message] + list(reversed(user_texts))
        for index, text in enumerate(ordered_texts):
            origin, destination = detect_road_places(text)
            if index == 0:
                if destination:
                    slots.destination = destination
                if origin:
                    slots.origin = origin
            else:
                if destination and not slots.destination:
                    slots.destination = destination
                if origin and not slots.origin:
                    slots.origin = origin
            if slots.origin and slots.destination:
                break

    slots.vehicle = detect_road_vehicle(message)
    if not slots.vehicle:
        for text in reversed(user_texts):
            vehicle = detect_road_vehicle(text)
            if vehicle:
                slots.vehicle = vehicle
                break

    current_compare_departures = detect_compare_departures(message)
    slots.compare_departures = current_compare_departures or any(
        detect_compare_departures(text) for text in user_texts
    )
    if not current_compare_departures:
        slots.departure_time, slots.departure_explicit, slots.departure_note = detect_departure(
            message
        )
        if not slots.departure_time:
            for text in reversed(user_texts):
                value, explicit, note = detect_departure(text)
                if value:
                    slots.departure_time = value
                    slots.departure_explicit = explicit
                    slots.departure_note = note
                    break

    comparison_dates = find_comparison_dates(message, today=today)
    if not comparison_dates and not find_date_mentions(message, today=today):
        for text in reversed(user_texts):
            found = find_comparison_dates(text, today=today)
            if found:
                comparison_dates = found
                break
    slots.travel_dates = comparison_dates
    slots.compare_dates = len(comparison_dates) >= 2

    slots.travel_requested = any(
        re.search(r"\b(travel|trip|journey|flight|drive|vacation|holiday)\b", normalize(t))
        for t in all_texts
    )

    return slots


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _score_once(text: str) -> Tuple[dict, dict]:
    scores = {intent: 0.0 for intent in INTENTS}
    signals: dict[str, List[str]] = {intent: [] for intent in INTENTS}

    for crop in find_crops(text):
        scores["agriculture"] += 3.0
        signals["agriculture"].append(crop.name)

    for intent, entries in LEXICONS.items():
        for pattern, weight, label in entries:
            if re.search(pattern, text, re.I):
                scores[intent] += weight
                signals[intent].append(label)

    return scores, signals


def _classify_once(text: str) -> IntentResult:
    normalized = normalize(text)
    scores, signals = _score_once(normalized)

    specific = max(SPECIFIC_INTENTS, key=lambda intent: scores[intent])
    general = scores["general_weather"]
    top_specific = scores[specific]

    if top_specific >= 2.0 and top_specific >= general:
        confidence = min(0.95, 0.5 + 0.06 * top_specific)
        return IntentResult(
            intent=specific,
            confidence=round(confidence, 2),
            scores=scores,
            signals=signals[specific],
        )

    if general >= 1.5:
        confidence = min(0.85, 0.35 + 0.05 * general)
        return IntentResult(
            intent="general_weather",
            confidence=round(confidence, 2),
            scores=scores,
            signals=signals["general_weather"],
        )

    # Safe fallback: still answer as general weather, with low confidence.
    return IntentResult(
        intent="general_weather",
        confidence=0.3,
        scores=scores,
        signals=signals["general_weather"],
    )


def classify_intent(message: str, history: Optional[Sequence[str]] = None) -> IntentResult:
    """Classify the current message, inheriting a recent intent for follow-ups."""
    result = _classify_once(message)

    if result.intent != "general_weather":
        return result

    # If the current message explicitly asks a general weather question, do not
    # inherit an older intent ("what's the weather tomorrow?" after a crop chat).
    if result.scores["general_weather"] >= 2.0:
        return result

    for previous in reversed(list(history or [])[-6:]):
        if not normalize(previous):
            continue
        previous_result = _classify_once(previous)
        if previous_result.intent != "general_weather" and previous_result.confidence >= 0.55:
            return IntentResult(
                intent=previous_result.intent,
                confidence=round(max(0.45, previous_result.confidence - 0.1), 2),
                scores=result.scores,
                signals=result.signals + [f"follow-up to {previous_result.intent}"],
                inherited=True,
            )

    return result
