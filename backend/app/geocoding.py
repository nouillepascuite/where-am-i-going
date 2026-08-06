import json
import urllib.parse
import urllib.request

from app.config import settings

# Search Box API, not the plain Geocoding API - v6 of the latter dropped POI
# data entirely, so airport/hotel/venue names (exactly what location_name
# holds) don't resolve reliably there. /forward is a one-off request (no
# session_token needed), billed per-request like /category and /reverse.
GEOCODE_URL = "https://api.mapbox.com/search/searchbox/v1/forward"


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

    params = {"q": location_name, "access_token": settings.mapbox_token, "limit": 1}
    if near is not None:
        near_lat, near_lng = near
        params["proximity"] = f"{near_lng},{near_lat}"
    query = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{GEOCODE_URL}?{query}", timeout=10) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return None

    features = data.get("features") or []
    if not features:
        return None

    lng, lat = features[0]["geometry"]["coordinates"]
    return lat, lng
