import os
from dotenv import load_dotenv

load_dotenv()

# MAX_LEADS_PER_SESSION is no longer fixed here — run.py now asks the user
# at the start of each session and passes it in directly. This default is
# only used as a fallback if something calls scrape_maps() without a value.
DEFAULT_MAX_LEADS = int(os.getenv("MAX_LEADS", 10))

# FAST MODE delays — tuned for low daily volume (5-10 leads/day).
# Still randomized so it doesn't look like a robotic fixed interval,
# but no longer wastes 8-20s per click when you only need a handful of leads.
MIN_DELAY = int(os.getenv("MIN_DELAY", 3))
MAX_DELAY = int(os.getenv("MAX_DELAY", 7))

HEADLESS = False
SLOW_MO = 30

# Time budget — much tighter now since the goal is 30-60 min sessions,
# not 2+ hour marathons.
SOFT_TIME_LIMIT_MINUTES = 25      # after this, start expanding to neighbor areas
HARD_TIME_LIMIT_MINUTES = 60      # absolute ceiling, agent always stops here

# Internet retry settings
MAX_INTERNET_RETRIES = 20
RETRY_WAIT_SECONDS = 15

# Neighboring area expansion (extend this per city as needed)
NEIGHBOR_AREAS = {
    "hollywood": ["West Hollywood", "Hollywood Hills", "Los Feliz", "East Hollywood"],
    "downtown": ["Midtown", "Uptown", "Old Town", "Riverside District"],
    "midtown": ["Downtown", "Uptown", "Arts District"],
}

DEBUG_SCREENSHOTS = True

# ---------------------------------------------------------------------------
# AGENT 2 SETTINGS — email/social enrichment
# ---------------------------------------------------------------------------
# Facebook/Instagram ban much faster than Google Maps. These caps exist to
# keep Agent 2 survivable on direct visits: stay logged out, stay under
# these limits, and back off the moment a login wall appears.
AGENT2_MAX_FB_VISITS_PER_SESSION = 15
AGENT2_MAX_IG_VISITS_PER_SESSION = 15
AGENT2_COOLDOWN_AFTER_LOGIN_WALL_MINUTES = 20

# Delay between each social page visit — slower than Agent 1's Maps delay
# on purpose, since FB/IG fingerprinting is more aggressive. Increased
# further (was 6-14s) since the agent now also clicks through the Google
# Knowledge Panel before each FB/IG visit, adding more total automated
# actions per lead — slower pacing reduces the cumulative risk profile.
AGENT2_MIN_DELAY = 10
AGENT2_MAX_DELAY = 22