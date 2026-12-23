import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timezone
import requests

#google places (new) gives us real station-by-station fuel prices
NEARBY_URL = "https://places.googleapis.com/v1/places:searchNearby"
TEXT_URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = "places.id,places.displayName,places.formattedAddress,places.location,places.fuelOptions"

FUEL_LABELS = {
    "REGULAR_UNLEADED": "Regular",
    "MIDGRADE": "Midgrade",
    "PREMIUM": "Premium",
    "DIESEL": "Diesel",
    "E85": "E85",
}

#every request with fuelOptions is billed at the most expensive tier,
#so we cache results and cap how many calls we make per day
CACHE_SECONDS = 10 * 60
#a price older than this is shown as "may be outdated" and can't win "cheapest"
OUTDATED_DAYS = 3
_cache = {}
#where a zip or town is; Google allows keeping coordinates for up to 30 days
POINT_CACHE_SECONDS = 30 * 24 * 60 * 60
_points = {}
#"prices" are the station lookups, "points" the zip/town location lookups.
#Each gets PLACES_DAILY_LIMIT a day, so finding a zip doesn't cost a price lookup
_usage = {"day": None, "prices": 0, "points": 0}
#how many searches each person used today
_people = {}
#Failed Google calls don't use up anyone's allowance, but they can't be unlimited
#either: a few in a row pause lookups for a while, and a day can't have more
#failures than PLACES_DAILY_LIMIT
FAILURE_WINDOW_SECONDS = 10 * 60
FAILURES_PER_PERSON = 3
FAILURES_FOR_EVERYONE = 8
_failed = {"prices": 0, "points": 0}
_in_flight = {"prices": 0, "points": 0}
_recent_failures = []      # (time, person)
_lock = threading.Lock()
#a search that finds nothing close by looks this far before giving up
WIDE_RADIUS_M = 16000


class PlacesError(RuntimeError):
    """A lookup failed. The message is safe to show to people."""

    def __init__(self, message, code="google_error", status=502, retry=True):
        super().__init__(message)
        self.code = code
        self.status = status
        #whether trying again right away could work
        self.retry = retry


def _setting(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


class _Search:
    """One search by one person. It can take several Google calls but counts once."""

    def __init__(self, person):
        self.person = person
        self.counted = False
        self.day = None


def _limit_error():
    return PlacesError("GassyBot has used all of today's price lookups. Try again tomorrow.",
                       "daily_limit", 429, retry=False)


def _roll_day():
    today = date.today()
    if _usage["day"] != today:
        _usage.update(day=today, prices=0, points=0)
        _failed.update(prices=0, points=0)
        _people.clear()


def _start_call(kind, search):
    """Set aside one Google call, or raise if there is none to give."""
    with _lock:
        _roll_day()
        limit = _setting("PLACES_DAILY_LIMIT", 30)
        #only searches that cost a Google call count; saved results are free
        personal = search.person is not None and not search.counted
        if personal and _people.get(search.person, 0) >= _setting("PLACES_PER_PERSON_LIMIT", 10):
            raise PlacesError("You've used all your searches for today. Try again tomorrow.",
                              "person_limit", 429, retry=False)
        if _usage[kind] >= limit:
            raise _limit_error()

        if _failed[kind] + _in_flight[kind] >= limit:
            raise PlacesError("Price lookups are off for today because Google Maps kept failing.",
                              "lookups_paused", 503, retry=False)
        since = time.time() - FAILURE_WINDOW_SECONDS
        _recent_failures[:] = [f for f in _recent_failures if f[0] > since]
        mine = sum(1 for f in _recent_failures if search.person is not None and f[1] == search.person)
        if mine >= FAILURES_PER_PERSON or len(_recent_failures) >= FAILURES_FOR_EVERYONE:
            raise PlacesError("Google Maps isn't answering right now. Please try again in 10 minutes.",
                              "lookups_paused", 503)

        _usage[kind] += 1
        _in_flight[kind] += 1
        if personal:
            _people[search.person] = _people.get(search.person, 0) + 1
            search.counted = True
            search.day = _usage["day"]


def _finish_call(kind, search, worked):
    with _lock:
        _in_flight[kind] -= 1
        if not worked:
            _usage[kind] = max(0, _usage[kind] - 1)
            _failed[kind] += 1
            _recent_failures.append((time.time(), search.person))


@contextmanager
def _one_search(person):
    """A person is only charged for a search that gets them an answer."""
    search = _Search(person)
    try:
        yield search
    except Exception as e:
        #"couldn't find that zip" is an answer Google charged for, so it still counts
        if getattr(e, "code", None) != "not_found":
            with _lock:
                if search.counted and search.day == _usage["day"] and _people.get(person, 0) > 0:
                    _people[person] -= 1
        raise


def reset():
    """Forget cached results and counters (used by the tests)."""
    _cache.clear()
    _points.clear()
    _people.clear()
    _recent_failures.clear()
    _usage.update(day=None, prices=0, points=0)
    _failed.update(prices=0, points=0)
    _in_flight.update(prices=0, points=0)


def _price_to_float(price):
    return int(price.get("units", 0)) + price.get("nanos", 0) / 1e9


def _days_ago(update_time):
    try:
        updated = datetime.fromisoformat(update_time.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return (datetime.now(timezone.utc) - updated).days


def is_outdated(price):
    """True when a price is over OUTDATED_DAYS old, or its age is unknown."""
    try:
        updated = datetime.fromisoformat(price["updated"].replace("Z", "+00:00"))
        age = datetime.now(timezone.utc) - updated
    except (KeyError, ValueError, AttributeError, TypeError):
        days = price.get("days_ago")
        return days is None or days > OUTDATED_DAYS
    return age.total_seconds() > OUTDATED_DAYS * 24 * 60 * 60


def _parse_station(place):
    prices = {}
    for fuel in place.get("fuelOptions", {}).get("fuelPrices", []):
        label = FUEL_LABELS.get(fuel.get("type"))
        if not label or "price" not in fuel:
            continue
        prices[label] = {
            "price": round(_price_to_float(fuel["price"]), 2),
            "days_ago": _days_ago(fuel.get("updateTime")),
            #the app works out the age itself, so it stays right on saved results
            "updated": fuel.get("updateTime"),
        }
    location = place.get("location", {})
    return {
        "id": place.get("id"),
        "name": place.get("displayName", {}).get("text", "Gas station"),
        "address": place.get("formattedAddress", ""),
        "lat": location.get("latitude"),
        "lng": location.get("longitude"),
        "prices": prices,
    }


def _call_google(url, body, fields, kind, search):
    api_key = os.getenv("GOOGLE_PLACES_API_KEY")
    if not api_key:
        print("GOOGLE_PLACES_API_KEY not set.")
        raise PlacesError("Price lookup isn't set up on the server.", "not_set_up", 500, retry=False)
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": fields,
    }
    _start_call(kind, search)
    worked = False
    try:
        try:
            rsp = requests.post(url, json=body, headers=headers, timeout=15)
            data = rsp.json()
        except (requests.RequestException, ValueError) as e:
            print("Google Places request failed:", type(e).__name__)
            raise PlacesError("Couldn't reach Google Maps for prices. Please try again.", "network")
        if rsp.status_code != 200 or "error" in data:
            #Google's own wording is for developers, so it goes to the log
            print("Google Places error:", rsp.status_code, data.get("error", {}).get("message"))
            raise PlacesError("Google Maps couldn't send prices just now. Please try again.")
        worked = True
        return data
    finally:
        _finish_call(kind, search, worked)


def _request(url, body, cache_key, search):
    cached = _cache.get(cache_key)
    if cached and time.time() - cached[0] < CACHE_SECONDS:
        return cached[1]

    data = _call_google(url, body, FIELDS, "prices", search)
    stations = [_parse_station(p) for p in data.get("places", [])]
    #"no stations here" is remembered too, or rural zips would be paid for every time
    _cache[cache_key] = (time.time(), stations)
    return stations


def stations_near(lat, lng, radius_m=5000, person=None):
    """Closest gas stations to a coordinate, nearest first.

    `person` says whose daily limit this counts against (None: no personal limit).
    """
    with _one_search(person) as search:
        return _nearby(lat, lng, radius_m, search)


def _nearby(lat, lng, radius_m, search):
    #rounding to ~1km means nearby lookups share the same cached result
    key = ("near", round(lat, 2), round(lng, 2), radius_m)
    body = {
        "includedTypes": ["gas_station"],
        "maxResultCount": 20,
        "rankPreference": "DISTANCE",
        "locationRestriction": {
            "circle": {
                "center": {"latitude": lat, "longitude": lng},
                "radius": float(radius_m),
            }
        },
    }
    return _request(NEARBY_URL, body, key, search)


def _pick_place(places, zip_code):
    """The result that is really the zip (or the first one, for a town)."""
    places = [p for p in places if p.get("location")]
    if not zip_code:
        return places[0] if places else None
    for p in places:
        if "postal_code" in p.get("types", []) and re.search(rf"\b{zip_code}\b", p.get("formattedAddress", "")):
            return p
    #otherwise anything whose address is in that zip ("NY 10001"), not a house number
    in_zip = re.compile(rf"(\b[A-Z]{{2}} {zip_code}\b|^{zip_code}\b,)")
    return next((p for p in places if in_zip.search(p.get("formattedAddress", ""))), None)


def find_point(query, search):
    """Turn a zip code or town into {"lat": ..., "lng": ...}."""
    query = " ".join(query.split())
    key = query.lower()
    cached = _points.get(key)
    if cached and time.time() - cached[0] < POINT_CACHE_SECONDS:
        return cached[1]

    zip_match = re.fullmatch(r"(\d{5})(-\d{4})?", query)
    zip_code = zip_match.group(1) if zip_match else None
    body = {
        "textQuery": f"zip code {zip_code}" if zip_code else query,
        "pageSize": 5,
        #the server runs in Oregon, so say which country a bare zip code is in
        "regionCode": "US",
    }
    #no point paying to find the place when its prices can't be looked up
    if _usage["day"] == date.today() and _usage["prices"] >= _setting("PLACES_DAILY_LIMIT", 30):
        raise _limit_error()
    #only asking for the location makes this Text Search Pro: $32 per 1,000 against
    #$40 for a price lookup, with 5,000 free a month against 1,000 (Dec 2026)
    data = _call_google(TEXT_URL, body, "places.location,places.formattedAddress,places.types",
                        "points", search)
    place = _pick_place(data.get("places", []), zip_code)
    if not place:
        raise PlacesError(f"Couldn't find \"{query}\". Check the zip code or town name.",
                          "not_found", 404, retry=False)
    point = {"lat": place["location"]["latitude"], "lng": place["location"]["longitude"]}
    _points[key] = (time.time(), point)
    return point


def stations_for_place(query, person=None):
    """Gas stations around a zip code or town, plus the point we searched around."""
    with _one_search(person) as search:
        point = find_point(query, search)
        stations = _nearby(point["lat"], point["lng"], 5000, search)
        if not stations:
            stations = _nearby(point["lat"], point["lng"], WIDE_RADIUS_M, search)
        return stations, point


def cheapest(stations, fuel="Regular", limit=5):
    """Stations that report a price for `fuel`, cheapest first, old prices last."""
    priced = [s for s in stations if fuel in s["prices"]]
    priced.sort(key=lambda s: (is_outdated(s["prices"][fuel]), s["prices"][fuel]["price"]))
    return priced[:limit]
