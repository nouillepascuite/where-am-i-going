"""Presentation-only helpers: pick an icon/color for a booking's category.

`category` is free text, never a closed enum (CLAUDE.md) - new booking types
must render sensibly without a code change, so anything not in the known-icon
map below falls back to a generic icon and a deterministic color instead of
failing to render.
"""

MOOD_COLORS = [
    "var(--mood-blue)",
    "var(--mood-lime)",
    "var(--mood-coral)",
    "var(--mood-gold)",
    "var(--mood-lilac)",
    "var(--mood-orange)",
    "var(--mood-purple)",
    "var(--mood-olive)",
    "var(--mood-pink)",
    "var(--mood-blue-soft)",
]

CATEGORY_ICONS = {
    "flight": "ph-airplane-takeoff",
    "train": "ph-train",
    "bus": "ph-bus",
    "ferry": "ph-boat",
    "car_rental": "ph-car",
    "car rental": "ph-car",
    "transfer": "ph-van",
    "hotel": "ph-house-line",
    "stay": "ph-house-line",
    "accommodation": "ph-house-line",
    "restaurant": "ph-fork-knife",
    "concert": "ph-ticket",
    "theatre": "ph-ticket",
    "sports": "ph-ticket",
    "museum": "ph-bank",
    "tour": "ph-map-trifold",
    "activity": "ph-confetti",
    "parking": "ph-park",
}

DEFAULT_ICON = "ph-bookmark-simple"


def icon_for(category: str) -> str:
    return CATEGORY_ICONS.get(category.strip().lower(), DEFAULT_ICON)


def color_for(category: str) -> str:
    index = sum(ord(c) for c in category.strip().lower()) % len(MOOD_COLORS)
    return MOOD_COLORS[index]
