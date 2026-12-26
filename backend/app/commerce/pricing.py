from decimal import Decimal, ROUND_HALF_UP
from math import asin, ceil, cos, radians, sin, sqrt

from app.config import settings


def distance_km(lat1, lng1, lat2, lng2):
    a, b = radians(float(lat1)), radians(float(lat2))
    dlat, dlng = b - a, radians(float(lng2) - float(lng1))
    h = sin(dlat / 2) ** 2 + cos(a) * cos(b) * sin(dlng / 2) ** 2
    return 6371 * 2 * asin(sqrt(min(1, max(0, h))))


def delivery_quote(subtotal, prep_minutes, restaurant, lat=None, lng=None):
    if settings.delivery_speed_kmh <= 0 or min(settings.delivery_base_rupees,
            settings.delivery_per_km_rupees, settings.delivery_overhead_minutes) < 0:
        raise RuntimeError("Invalid delivery configuration")
    distance = 0 if lat is None or lng is None else distance_km(restaurant.lat, restaurant.lng, lat, lng)
    fee = (Decimal(settings.delivery_base_rupees) + Decimal(str(distance)) *
           settings.delivery_per_km_rupees).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    eta = prep_minutes + ceil(distance / settings.delivery_speed_kmh * 60) + settings.delivery_overhead_minutes
    return fee, subtotal + fee, eta
