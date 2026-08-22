import json
import urllib.parse
import urllib.request

from app.config import settings

# Search Box API, not the plain Geocoding API - v6 of the latter dropped POI
# data entirely, so airport/hotel/venue names (exactly what location_name
# holds) don't resolve reliably there. /forward is a one-off request (no
# session_token needed), billed per-request like /category and /reverse.
GEOCODE_URL = "https://api.mapbox.com/search/searchbox/v1/forward"

# Search Box's default ranking prefers a POI *named after* a place over the
# place itself - an unrestricted "Biarritz" matched small businesses called
# "Biarritz" in Spain/Mexico (or, once proximity-biased, one 15km outside
# Paris) rather than the actual city 700km away. Restricting to admin-area
# types (no address/street/poi) and only trusting an *exact* name match
# targets that specific failure: a bare place name should prefer the real
# place over a same-named POI. Anything else - a full address, an airport
# code, a venue name - won't exactly match an administrative area's name
# under this restriction, so it falls through to the unrestricted query
# below unchanged (verified against every location string in production:
# this only ever changes the outcome for a bare, exact place name).
PLACE_TYPES = "country,region,district,place,locality"


def geocode(
    location_name: str, near: tuple[float, float] | None = None
) -> tuple[float, float] | None:
    """Returns (lat, lng) for a free-text place name, or None if it can't be
    resolved. Never raises - a booking with an ungeocodable location is
    still worth saving, it just won't get a pin on the map.

    `near`, if given as (lat, lng), biases matching toward that point - e.g.
    a train's destination is almost certainly near its (already-geocoded)
    origin, which matters a lot for common station/place names that exist
    in multiple countries (an unbiased "Oxford Station" lookup resolved to
    upstate New York rather than Oxford, England)."""
    if not settings.mapbox_token:
        return None

    admin_match = _search(location_name, near, types=PLACE_TYPES)
    if admin_match and admin_match[2].strip().casefold() == location_name.strip().casefold():
        return admin_match[0], admin_match[1]

    fallback = _search(location_name, near)
    return (fallback[0], fallback[1]) if fallback else None


def _search(
    location_name: str, near: tuple[float, float] | None, types: str | None = None
) -> tuple[float, float, str] | None:
    """Returns (lat, lng, matched_name), or None if nothing came back."""
    params = {"q": location_name, "access_token": settings.mapbox_token, "limit": 1}
    if near is not None:
        near_lat, near_lng = near
        params["proximity"] = f"{near_lng},{near_lat}"
    if types is not None:
        params["types"] = types
    query = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{GEOCODE_URL}?{query}", timeout=10) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return None

    features = data.get("features") or []
    if not features:
        return None

    feature = features[0]
    lng, lat = feature["geometry"]["coordinates"]
    return lat, lng, feature["properties"].get("name", "")
