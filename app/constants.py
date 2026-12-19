"""Lightweight shared constants (stdlib only, zero regexes or heavy imports).

Lives below both the web workers (`app/api.py`, `app/queries.py`, `app/accounts.py`,
`app/mcp_server.py`) and the offline/collection modules (`app/ingest.py`, `app/geo.py`,
`app/extract.py`, `app/sources/registry.py`, `app/invariants.py`, `app/caretaker.py`,
`app/discover.py`), so web workers do not pull in regex tables, feed adapters, or CLI tools
just to read a constant tuple or timestamp helper.

Every owning module re-exports its constants from here so existing imports and identity
checks stay unchanged.
"""

from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- ingest screens (re-exported by app/ingest.py) -----------------------------------------

SALES_TITLE_PHRASES = ("presales", "pre-sales", "pre sales", "sales engineer", "sales architect")
SALES_TEXT_PHRASES = ("quota-carrying", "quota carrying", "carry a quota", "carry a revenue quota")
BLOCKED_SITES = ("kerjainti.web.id", "infolokerupdate.web.id")
BLOCKED_EMPLOYERS = ("skillstandin",)


# --- geography (re-exported by app/geo.py) -------------------------------------------------

CITIES: dict[str, tuple[str, ...]] = {
    "Berlin": ("berlin",),
    "San Francisco": ("san francisco", "sf bay area", "bay area", "south san francisco"),
    "New York": ("new york", "nyc", "manhattan", "brooklyn"),
    "Hamburg": ("hamburg",),
    "Frankfurt": ("frankfurt",),
    "Munich": ("munich", "münchen", "muenchen"),
    "Austin": ("austin",),
    "Boston": ("boston", "cambridge, ma", "cambridge, massachusetts"),
    "London": ("london",),
    "Amsterdam": ("amsterdam",),
    "Seattle": (
        "seattle",
        "bellevue, wa",
        "bellevue, washington",
        "redmond, wa",
        "redmond, washington",
    ),
    "Los Angeles": ("los angeles", "la, ca", "santa monica"),
    "Chicago": ("chicago",),
    "San Jose": ("san jose", "santa clara", "sunnyvale", "mountain view", "palo alto", "cupertino"),
}

REMOTE_EU = "Remote (EU)"

COLLECTING_SINCE: dict[str, str] = {
    "Berlin": "2026-10-18",  # the first live polls
    REMOTE_EU: "2026-10-26",  # DECISIONS 2026-10-26
    "San Francisco": "2026-11-03",  # HIR-12
    "New York": "2026-11-03",  # HIR-132
    "Hamburg": "2026-11-08",  # HIR-165
    "Frankfurt": "2026-11-08",
    "Munich": "2026-11-08",
    "Austin": "2026-11-19",  # HIR-252
    "Boston": "2026-11-19",
    "London": "2026-11-19",
    "Amsterdam": "2026-11-19",
    "Seattle": "2026-11-19",  # HIR-302
    "Los Angeles": "2026-11-19",
    "Chicago": "2026-11-19",
    "San Jose": "2026-11-19",
}

EUROPE, US = "europe", "us"
REGIONS: tuple[str, ...] = (EUROPE, US)
REGION_OF: dict[str, str] = {
    "Berlin": EUROPE,
    REMOTE_EU: EUROPE,
    "Hamburg": EUROPE,
    "Frankfurt": EUROPE,
    "Munich": EUROPE,
    "London": EUROPE,
    "Amsterdam": EUROPE,
    "San Francisco": US,
    "New York": US,
    "Austin": US,
    "Boston": US,
    "Seattle": US,
    "Los Angeles": US,
    "Chicago": US,
    "San Jose": US,
}


# --- source kinds (re-exported by app/sources/registry.py) ---------------------------------

BOARD_SOURCES: tuple[str, ...] = ("greenhouse", "lever", "ashby", "join")
COMPLETE_SOURCES: tuple[str, ...] = BOARD_SOURCES
SEARCH_SOURCES: tuple[str, ...] = ("startup_jobs", "arbeitnow", "arbeitsagentur", "jsearch")
MANUAL_SOURCES: tuple[str, ...] = ("url", "paste", "screenshot")


# --- accounts & ops caps (re-exported by invariants, caretaker, discover, jsearch, admin) --

SESSION_DAYS = 30
LOGIN_LINK_MINUTES = 15
DAILY_CAP_EUR = 0.50
SEARCH_EUR = 0.005
MAX_LAUNCH_COST_EUR = 10.0
JSEARCH_MONTHLY_CAP = 5000
ADMIN_MCP_PAGE = "/admin/mcp"
