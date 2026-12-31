import os
import math
import json
import psycopg2
import psycopg2.extras
import asyncio
import httpx
import hashlib
from datetime import date, datetime, timedelta
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel


load_dotenv()

API_KEY = os.getenv("FOOTBALL_DATA_KEY")
if not API_KEY:
    print("ATTENTION : FOOTBALL_DATA_KEY n'est pas definie !")

# ===== THE ODDS API CONFIG =====
ODDS_API_BASE = "https://api.the-odds-api.com/v4"
ODDS_API_KEY = os.getenv("ODDS_API_KEY")
if not ODDS_API_KEY:
    print("⚠️ ATTENTION : ODDS_API_KEY n'est pas définie !")

ODDS_API_KEY_BTTS = os.getenv("ODDS_API_KEY_BTTS")
if not ODDS_API_KEY_BTTS:
    print("⚠️ ATTENTION : ODDS_API_KEY_BTTS n'est pas définie !")

# ===== FOOTBALL-CHARTS.COM CONFIG =====
FC_API_KEY = os.getenv("FC_API_KEY")
FC_BASE_URL = "https://footballcharts-backend.onrender.com/api/v1"
FC_LEAGUES = {
    # --- Existantes ---
    "SAU": "saudi1",
    "JPN": "japan1",
    "KOR": "korea1",
    # --- D2 (tier 1 : marchés principaux) ---
    "CHA": "cha",              # Championship (England)
    "BL2": "germany2",         # 2. Bundesliga
    "SB":  "italy2",           # Serie B
    "L2":  "france2",          # Ligue 2
    "ED":  "holland2",         # Eerste Divisie (PAS netherlands2)
    "P2":  "portugal2",        # Liga Portugal 2
    "J2":  "japan2",           # J2 League
    "B2":  "brazil2",          # Serie B (Brazil)
    # --- D2 bonus (marchés solides) ---
    "LL2": "spain2",           # LaLiga2
    "KL2": "korea2",           # K League 2
    # --- Féminines disponibles ---
    "WSL": "wengland1",        # WSL (England)
    "WF1": "wfrance1",         # Premiere Ligue Women (France)
    "WBL": "wgermany1",        # Bundesliga Women (Germany)
    # --- Afrique (marché Gabon) ---
    "EGY": "egypt",            # Egyptian Premier League
    "MAR": "morocco",          # Botola Pro
    "ALG": "algir1",           # Ligue 1 (Algeria)
}

# ===== GOAL API CONFIG (Argentine + Chine) =====
GOAL_API_KEY = os.getenv("GOAL_API_KEY")
GOAL_API_BASE_URL = "https://api.goal-api.com/v1"
GOAL_API_LEAGUES = {
    "ARG": "cmr77dvtc0093rx0667jirsnv",
    "CHN": "cmr77dvlv0067rx06potai161",
    # 👇 Ajoute ces deux lignes pour les compétitions africaines
    "AFCON": "cmr77dvhf0015rx069i57rsbo",      # Coupe d'Afrique des Nations
    "AFCON_Q": "cmr77dvhg001srx060axumqos",    # Qualifications CAN
}


# The Odds API — sport_key par ligue (noms exacts de ta DB)
ODDS_SPORT_KEYS = {
    # === Priority leagues (8/8 couvertes) ===
    "Premier League":        "soccer_epl",
    "La Liga":               "soccer_spain_la_liga",
    "Serie A":               "soccer_italy_serie_a",
    "Bundesliga":            "soccer_germany_bundesliga",
    "Ligue 1":               "soccer_france_ligue_one",
    "Champions League":      "soccer_uefa_champs_league",
    "Eredivisie":            "soccer_netherlands_eredivisie",
    "Saudi Pro League":      "soccer_saudi_arabia_pro_league",
    # === Ligues FC additionnelles ===
    "Championship":          "soccer_efl_champ",
    "2. Bundesliga":         "soccer_germany_bundesliga2",
    "Serie B":               "soccer_italy_serie_b",
    "Ligue 2":               "soccer_france_ligue_two",
    "LaLiga2":               "soccer_spain_segunda_division",
    # === Zafronix ===
    "Europa League":         "soccer_uefa_europa_league",
    "UEFA Nations League":   "soccer_uefa_nations_league",
}

BASE_URL = "https://api.football-data.org/v4"
HEADERS = {"X-Auth-Token": API_KEY or ""}
# Configuration de la base de données
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    print("⚠️ ATTENTION : DATABASE_URL n'est pas définie. La base va planter.")

# Plus besoin de DB_PATH = "/tmp/sportia.db"

#DB_PATH = "/tmp/sportia.db"
_HT_SYNC_STATUS = {"running": False, "done": 0, "total": 0, "updated": 0, "not_found": 0, "errors": 0}
_PIPELINE_RUNNING = False

# Cache pour les ETags Zafronix (URL -> ETag)
_ZAFRONIX_ETAG_CACHE = {}
# Zafronix
ZAFRONIX_API_KEY = os.getenv("ZAFRONIX_API_KEY")
ZAFRONIX_BASE_URL = "https://api.zafronix.com/uefa/europaleague/v1"
ZAFRONIX_BASE_URL_MLS = "https://api.zafronix.com/usa/mls/v1"
ZAFRONIX_BASE_URL_UECL = "https://api.zafronix.com/uefa/conferenceleague/v1"
# Ajouter après vos autres constantes Zafronix
ZAFRONIX_NATIONS_LEAGUE_URL = "https://api.zafronix.com/uefa/nationsleague/v1"
#ZAFRONIX_WC_QUAL_UEFA_URL = "https://api.zafronix.com/fifa/worldcup/qualifiers/uefa/v1"
#ZAFRONIX_WC_QUAL_CAF_URL = "https://api.zafronix.com/fifa/worldcup/qualifiers/caf/v1"
#ZAFRONIX_AFRICA_CUP_URL = "https://api.zafronix.com/caf/afcon/v1"
ZAFRONIX_LEAGUES = {
    "EL": "Europa League",
    "MLS": "Major League Soccer",
    "UECL": "Conference League",
    "UNL": "UEFA Nations League",  # 👈 AJOUTE CETTE LIGNE
}

# ===== THE ODDS API CONFIG =====
ODDS_API_KEY = os.getenv("ODDS_API_KEY")
ODDS_BASE_URL = "https://api.the-odds-api.com/v4"

# Mapping ligue interne -> sport_key The Odds API
ODDS_SPORT_KEYS = {
    "Premier League": "soccer_epl",
    "La Liga": "soccer_spain_la_liga",
    "Serie A": "soccer_italy_serie_a",
    "Bundesliga": "soccer_germany_bundesliga",
    "Ligue 1": "soccer_france_ligue_one",
    "Eredivisie": "soccer_netherlands_eredivisie",
    "Primeira Liga": "soccer_portugal_primeira_liga",
    "Championship": "soccer_efl_champ",
    "LaLiga2": "soccer_spain_segunda_division",
    "2. Bundesliga": "soccer_germany_bundesliga2",
    "Serie B": "soccer_italy_serie_b",
    "Ligue 2": "soccer_france_ligue_two",
    "Champions League": "soccer_uefa_champs_league",
    "Europa League": "soccer_uefa_europa_league",
    "UEFA Nations League": "soccer_uefa_nations_league",
    "Africa Cup of Nations Qualification": "soccer_africa_cup_of_nations_qualification",
    "Major League Soccer": "soccer_usa_mls",
}

# ===== BZZOIRO SPORTS DATA CONFIG =====
BZZOIRO_API_KEY = os.getenv("BZZOIRO_API_KEY")
BZZOIRO_BASE_URL = "https://sports.bzzoiro.com/api/v2"


# ===== BIGBALLSDATA CONFIG =====
BBS_API_KEY = os.getenv("BBS_API_KEY")
BBS_BASE_URL = "https://api.bigballsdata.com"

BBS_LEAGUES = {
    "Premier League": "epl",
    "La Liga": "laliga",
    "Serie A": "seriea",
    "Bundesliga": "bundesliga",
    "Ligue 1": "ligue1",
    "Champions League": "ucl",
}

COMPETITIONS = {
    "PL": "Premier League", "PD": "La Liga", "SA": "Serie A",
    "BL1": "Bundesliga", "FL1": "Ligue 1", "DED": "Eredivisie",
    "PPL": "Primeira Liga", "CL": "Champions League",
    "BSA": "Campeonato Brasileiro",
    "WC": "FIFA World Cup",
    "EC": "UEFA European Championship",
}
LEAGUES_AUTO_INCLUDE = {
    "Champions League", "Europa League", "Conference League",
    "Championship", "2. Bundesliga", "Serie B", "Ligue 2",
    "Eerste Divisie", "Liga Portugal 2", "J2 League",
    "Brasileirão Série B", "LaLiga2", "K League 2",
    "Women's Super League", "Premiere Ligue Women", "Bundesliga Women",
    "Egyptian Premier League", "Botola Pro", "Ligue 1 Algeria",
}
LEAGUE_AVG_GOALS = {
    "PL": 2.85, "PD": 2.65, "SA": 2.75, "BL1": 3.15, "FL1": 2.70,
    "DED": 3.20, "PPL": 2.55, "CL": 2.80, "EC": 2.60, "WC": 2.70,
    "BSA": 2.75,
    "SAU": 2.95, "JPN": 2.65, "KOR": 2.55,
    "ARG": 2.70, "CHN": 2.80,
    "MLS": 2.90,
    "WC": 2.60,
    "EC": 2.50,
        # ... existant ...
    "CHA": 2.60, "BL2": 2.95, "SB": 2.60, "L2": 2.55,
    "ED": 3.10,  "P2": 2.50,  "J2": 2.55, "B2": 2.45,
    "LL2": 2.45, "KL2": 2.50,
    "WSL": 2.85, "WF1": 2.75, "WBL": 2.90,
    "EGY": 2.40, "MAR": 2.20, "ALG": 2.30,
}

DAYS_AHEAD = 7
HOME_ADVANTAGE = 1.18
_SQRT_HA = math.sqrt(HOME_ADVANTAGE)
RHO = -0.05
K_SHRINK = 10.0
FREE_MATCHES_PER_DAY = 2

LEAGUE_TOP_N = {
    "PL": 5, "PD": 4, "FL1": 4, "DED": 4, "BL1": 5, "PPL": 4,
    "BSA": 5,
}

# ===== LIGUES PRIORITAIRES POUR LES TICKETS =====
PRIORITY_LEAGUES = {
    # 5 grands
    "Premier League", "La Liga", "Serie A", "Bundesliga", "Ligue 1",
    # Coupe d'Europe
    "Champions League",
    # Autres ligues prioritaires
    "Eredivisie", "Saudi Pro League",
}


def _split_picks_by_priority(all_picks, min_priority_matches=5):
    """
    Si les ligues prioritaires ont assez de matchs, on les garde seuls.
    Sinon, on inclut les autres championnats (fallback).
    """
    priority = [p for p in all_picks if p.get("league") in PRIORITY_LEAGUES]
    other = [p for p in all_picks if p.get("league") not in PRIORITY_LEAGUES]

    priority_matches = len(set(p["match_id"] for p in priority))
    other_matches = len(set(p["match_id"] for p in other))

    if priority_matches >= min_priority_matches:
        print(f"Priority only : {priority_matches} matchs prioritaires")
        return priority

    print(f"Priority + fallback : {priority_matches} priority + {other_matches} autres")
    return priority + other
# Top teams hardcodés pour les ligues sans standings football-data.org
TOP_TEAMS_HARDCODED = {
    "SAU": ["Al Hilal", "Al Ittihad", "Al Nassr", "Al Ahli", "Al Shabab"],
    "JPN": ["Kashima Antlers", "Vissel Kobe", "Urawa Reds", "Yokohama F. Marinos", "Sanfrecce Hiroshima"],
    "KOR": ["Ulsan HD", "Jeonbuk Motors", "Pohang Steelers", "FC Seoul", "Gangwon FC"],
    "ARG": ["River Plate", "Boca Juniors", "Racing Club", "Independiente", "Vélez Sársfield"],
    "MLS": ["Inter Miami", "LAFC", "Columbus Crew", "Philadelphia Union", "Seattle Sounders"],
}

_STANDINGS_CACHE = {}
MIGRATE_DB = False


# ===== APP SETUP =====

scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler.add_job(daily_pipeline, "cron", hour=6, minute=0)
    scheduler.add_job(flag_scheduled_fallbacks_job, "cron", hour=6, minute=15)
    scheduler.add_job(daily_pipeline, "cron", hour=12, minute=0)
    scheduler.add_job(flag_scheduled_fallbacks_job, "cron", hour=12, minute=15)
    scheduler.add_job(sync_recent_days, "cron", hour=4, minute=0, kwargs={"days_back": 30})
    # ✅ Sync bookmaker odds (1x/jour, après le daily_pipeline de 6h)
    scheduler.add_job(sync_bookmaker_odds, "cron", hour=7, minute=0, kwargs={"days_ahead": 3})
    # ✅ Sync BTTS (2e compte, 8h — décalé pour ne pas concurrencer le 1er)
    scheduler.add_job(sync_btts_odds, "cron", hour=8, minute=0, kwargs={"days_ahead": 3})
    scheduler.start()
    asyncio.create_task(daily_pipeline())
    yield
    scheduler.shutdown()


app = FastAPI(title="SportIA Predict", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


# ===== BASE DE DONNEES =====

def init_db():
    conn = db()
    c = conn.cursor()
    
    # Table matches
    c.execute("""
        CREATE TABLE IF NOT EXISTS matches (
            id BIGINT PRIMARY KEY,
            league TEXT, country TEXT,
            home TEXT, away TEXT,
            home_logo TEXT, away_logo TEXT,
            kickoff TEXT, status TEXT,
            home_goals INTEGER, away_goals INTEGER,
            ht_home_goals INTEGER, ht_away_goals INTEGER,
            home_win DOUBLE PRECISION, draw DOUBLE PRECISION, away_win DOUBLE PRECISION,
            over_15 DOUBLE PRECISION, under_15 DOUBLE PRECISION,
            over_25 DOUBLE PRECISION, under_25 DOUBLE PRECISION,
            over_35 DOUBLE PRECISION, under_35 DOUBLE PRECISION,
            over_45 DOUBLE PRECISION, under_45 DOUBLE PRECISION,
            btts_yes DOUBLE PRECISION, btts_no DOUBLE PRECISION,
            first_half_goal DOUBLE PRECISION,
            handicap_home_1 DOUBLE PRECISION, handicap_away_1 DOUBLE PRECISION,
            dc_1x DOUBLE PRECISION, dc_12 DOUBLE PRECISION, dc_x2 DOUBLE PRECISION,
            dnb_home DOUBLE PRECISION, dnb_away DOUBLE PRECISION,
            over_05 DOUBLE PRECISION, under_05 DOUBLE PRECISION,
            btts_over_25 DOUBLE PRECISION, btts_under_35 DOUBLE PRECISION,
            handicap_home_minus1 DOUBLE PRECISION, handicap_away_minus1 DOUBLE PRECISION,
            handicap_home_plus1 DOUBLE PRECISION, handicap_away_plus1 DOUBLE PRECISION,
            handicap_home_minus2 DOUBLE PRECISION, handicap_away_minus2 DOUBLE PRECISION,
            first_half_over_15 DOUBLE PRECISION,
            exact_scores TEXT,
            home_scores DOUBLE PRECISION, away_scores DOUBLE PRECISION,
            home_xg DOUBLE PRECISION, away_xg DOUBLE PRECISION, total_xg DOUBLE PRECISION,
            confidence DOUBLE PRECISION,
            free_access INTEGER DEFAULT 0,
            updated_at TEXT
        )
    """)
    
    # Table api_log
    c.execute("CREATE TABLE IF NOT EXISTS api_log (day TEXT PRIMARY KEY, count INTEGER)")
    
    # Table team_logos
    c.execute("CREATE TABLE IF NOT EXISTS team_logos (team TEXT PRIMARY KEY, logo TEXT)")
    
    # Table team_stats
    c.execute("""
        CREATE TABLE IF NOT EXISTS team_stats (
            team TEXT,
            league TEXT,
            matches_played INTEGER, wins INTEGER, draws INTEGER, losses INTEGER,
            goals_for INTEGER, goals_against INTEGER,
            goals_for_home INTEGER, goals_against_home INTEGER,
            goals_for_away INTEGER, goals_against_away INTEGER,
            points INTEGER, form TEXT, cached_at TEXT,
            PRIMARY KEY (team, league)
        )
    """)
    c.execute("""
    CREATE TABLE IF NOT EXISTS api_cache (
        cache_key TEXT PRIMARY KEY,
        data TEXT NOT NULL,
        cached_at TIMESTAMP DEFAULT NOW(),
        expires_at TIMESTAMP NOT NULL
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_api_cache_expires ON api_cache(expires_at)")
# Index pour les requêtes as-of (compute_stats_from_history + backtest)
    c.execute("CREATE INDEX IF NOT EXISTS idx_matches_home_kickoff ON matches(home, kickoff DESC)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_matches_away_kickoff ON matches(away, kickoff DESC)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_matches_status ON matches(status)")
    c.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS is_fallback INTEGER DEFAULT 0")
    c.execute("""
        CREATE TABLE IF NOT EXISTS match_odds (
            match_id BIGINT,
            market TEXT,
            cote_bookmaker DOUBLE PRECISION,
            bookmaker TEXT,
            updated_at TIMESTAMP DEFAULT NOW(),
            PRIMARY KEY (match_id, market, bookmaker)
        )
    """)
    c.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS xg_home_real DOUBLE PRECISION")
    c.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS xg_away_real DOUBLE PRECISION")
    c.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS source_primary TEXT")
    # ✅ Table pour les cotes bookmaker (API-Football)
    c.execute("""
        CREATE TABLE IF NOT EXISTS bookmaker_odds (
            match_id BIGINT NOT NULL,
            bookmaker TEXT NOT NULL,
            market TEXT NOT NULL,
            cote_bookmaker DOUBLE PRECISION,
            fetched_at TIMESTAMP DEFAULT NOW(),
            PRIMARY KEY (match_id, bookmaker, market)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_bookmaker_odds_match ON bookmaker_odds(match_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_bookmaker_odds_fetched ON bookmaker_odds(fetched_at DESC)")

    c.execute("""
        CREATE TABLE IF NOT EXISTS tickets_history (
            id SERIAL PRIMARY KEY,
            ticket_date TEXT NOT NULL,
            ticket_type TEXT NOT NULL,
            total_cote DOUBLE PRECISION,
            joint_prob DOUBLE PRECISION,
            count INTEGER,
            fallback_count INTEGER DEFAULT 0,
            picks JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW(),
            UNIQUE (ticket_date, ticket_type)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_tickets_history_date ON tickets_history(ticket_date DESC)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_tickets_history_type ON tickets_history(ticket_type)")
    
    conn.commit()
    c.close()
    conn.close()

def db():
    # On utilise RealDictCursor pour que les résultats se comportent comme des dictionnaires
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    return conn

def cache_get(key: str):
    """Retourne les données si présentes et non expirées, sinon None."""
    conn = db()
    c = conn.cursor()
    c.execute(
        "SELECT data FROM api_cache WHERE cache_key = %s AND expires_at > NOW()",
        (key,)
    )
    row = c.fetchone()
    c.close()
    conn.close()
    if row:
        try:
            return json.loads(row["data"])
        except Exception:
            return None
    return None


def cache_set(key: str, data, ttl_hours: float = 6.0):
    """Stocke data avec un TTL en heures. Purge les entrées expirées au passage."""
    from datetime import datetime, timedelta
    expires = datetime.now() + timedelta(hours=ttl_hours)
    conn = db()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO api_cache (cache_key, data, cached_at, expires_at)
        VALUES (%s, %s, NOW(), %s)
        ON CONFLICT (cache_key) DO UPDATE SET
            data = EXCLUDED.data,
            cached_at = EXCLUDED.cached_at,
            expires_at = EXCLUDED.expires_at
        """,
        (key, json.dumps(data, ensure_ascii=False), expires)
    )
    # Nettoyage léger : purge les entrées expirées depuis >1 jour
    c.execute("DELETE FROM api_cache WHERE expires_at < NOW() - INTERVAL '1 day'")
    conn.commit()
    c.close()
    conn.close()

def increment_count():
    today = date.today().isoformat()
    conn = db()
    c = conn.cursor()
    c.execute(
        "INSERT INTO api_log (day, count) VALUES (%s, 1) "
        "ON CONFLICT(day) DO UPDATE SET count = api_log.count + 1",
        (today,),
    )
    conn.commit()
    c.close()
    conn.close()

def get_today_count() -> int:
    today = date.today().isoformat()
    conn = db()
    c = conn.cursor()
    c.execute("SELECT count FROM api_log WHERE day=%s", (today,))
    row = c.fetchone()
    c.close()
    conn.close()
    return row["count"] if row else 0

# ===== LOGOS =====

_TEAM_NAME_PREFIXES = [
    "FC ", "AC ", "SC ", "AS ", "SS ", "SSC ", "CF ", "RC ",
    "1. ", "SV ", "TSG ", "VfB ", "VfL ", "FK ", "SK ",
    "CD ", "GD ", "CA ", "Real ", "Sporting ", "Club ",
    "Atletico ", "Atlético ", "Olympique ", "Stade ",
    "Al ", "Al-", "Club ", "Deportivo ", "Atletico ",
]


def _clean_team_name(name: str) -> str:
    cleaned = name
    for p in _TEAM_NAME_PREFIXES:
        cleaned = cleaned.replace(p, "")
    return cleaned.strip()


async def _lookup_logo_thesportsdb(team_name: str, client: httpx.AsyncClient = None) -> str:
    url = "https://www.thesportsdb.com/api/v1/json/3/searchteams.php"
    variants = [team_name, _clean_team_name(team_name)]
    seen = set()
    variants = [v for v in variants if v and not (v.lower() in seen or seen.add(v.lower()))]

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=4)  # 👈 8s → 4s

    try:
        for variant in variants:
            try:
                r = await client.get(url, params={"t": variant})
                if "application/json" not in r.headers.get("content-type", ""):
                    continue
                data = r.json()
                for t in data.get("teams") or []:
                    logo = t.get("strTeamBadge") or t.get("strTeamLogo")
                    if logo:
                        return logo
            except Exception:
                continue
    finally:
        if own_client:
            await client.aclose()
    return ""

async def get_team_logo(team_data: dict, force_lookup: bool = False,
                        client: httpx.AsyncClient = None,
                        existing: dict = None) -> str:
    team_name = team_data.get("name") or team_data.get("shortName", "")
    if not team_name:
        return ""

    # 1. Cache mémoire (passé depuis daily_pipeline)
    if existing and team_name in existing and existing[team_name]:
        return existing[team_name]

    # 2. Crest de l'API
    crest = team_data.get("crest")
    if crest and not force_lookup:
        if not crest.endswith('.svg'):
            crest = crest.rsplit('.', 1)[0] + '.svg'
        conn = db(); c = conn.cursor()
        c.execute(
            "INSERT INTO team_logos (team, logo) VALUES (%s, %s) "
            "ON CONFLICT (team) DO UPDATE SET logo = EXCLUDED.logo",
            (team_name, crest),
        )
        conn.commit(); c.close(); conn.close()
        return crest

    # 3. TheSportsDB
    logo = await _lookup_logo_thesportsdb(team_name, client=client)
    if logo:
        conn = db(); c = conn.cursor()
        c.execute(
            "INSERT INTO team_logos (team, logo) VALUES (%s, %s) "
            "ON CONFLICT (team) DO UPDATE SET logo = EXCLUDED.logo",
            (team_name, logo),
        )
        conn.commit(); c.close(); conn.close()
        return logo
    return ""
# ===== MODELE POISSON =====

def poisson_prob(k: int, lam: float) -> float:
    return (lam ** k) * math.exp(-lam) / math.factorial(k)


def _tau(h, a, lh, la, rho=RHO):
    if h == 0 and a == 0: return 1 - lh * la * rho
    if h == 0 and a == 1: return 1 + lh * rho
    if h == 1 and a == 0: return 1 + la * rho
    if h == 1 and a == 1: return 1 - rho
    return 1.0


def _form_factor(form_str):
    if not form_str: return 1.0
    w = form_str.upper().count('W')
    d = form_str.upper().count('D')
    t = len(form_str)
    if t == 0: return 1.0
    r = (w * 3 + d) / (t * 3) if t * 3 > 0 else 0.5
    return 0.90 + (r * 0.20)

def compute_stats_from_history(team_name: str, n_matches: int = 40, before_date: str = None) -> dict:
    """Calcule les stats pondérées. Si before_date fourni, ignore les matchs postérieurs."""
    conn = db()
    c = conn.cursor()
    
    if before_date:
        c.execute("""
            SELECT home, away, home_goals, away_goals, kickoff,
                   xg_home_real, xg_away_real
            FROM matches 
            WHERE (home = %s OR away = %s) AND status = 'FINISHED'
            AND home_goals IS NOT NULL 
            AND away_goals IS NOT NULL
            AND kickoff < %s
            ORDER BY kickoff DESC LIMIT %s
        """, (team_name, team_name, before_date, n_matches))
    else:
        c.execute("""
            SELECT home, away, home_goals, away_goals, kickoff,
                   xg_home_real, xg_away_real
            FROM matches 
            WHERE (home = %s OR away = %s) AND status = 'FINISHED'
            AND home_goals IS NOT NULL 
            AND away_goals IS NOT NULL
            ORDER BY kickoff DESC LIMIT %s
        """, (team_name, team_name, n_matches))    
    rows = c.fetchall()
    c.close()
    conn.close()

    if not rows or len(rows) < 3:
        return None

    import math
    from datetime import datetime

    stats = {
    "matches_played": len(rows),
    "points": 0,
    "weight_sum": 0,
    "weighted_gf": 0, "weighted_ga": 0,
    "weighted_gf_home": 0, "weighted_ga_home": 0,
    "weighted_gf_away": 0, "weighted_ga_away": 0,
    # 👇 AJOUTE CES 2 LIGNES
    "weight_sum_home": 0,
    "weight_sum_away": 0,
    "wins": 0, "draws": 0, "losses": 0,
    "form_list": []
    }

    # Demi-vie de 60 jours (un match de 60 jours compte 2x moins qu'un match d'aujourd'hui)
    HALF_LIFE_DAYS = 60.0
    decay_rate = math.log(2) / HALF_LIFE_DAYS

    if before_date:
        now = datetime.fromisoformat(before_date.replace("Z", "+00:00")).replace(tzinfo=None)
    else:
        now = datetime.now()
    for r in rows:
        # Calcul du poids en fonction de l'âge du match
        match_date = datetime.fromisoformat(r["kickoff"].replace("Z", "+00:00")).replace(tzinfo=None)
        days_ago = (now - match_date).days
        if days_ago < 0: days_ago = 0
        
        weight = math.exp(-decay_rate * days_ago)
        stats["weight_sum"] += weight
        is_home = (r["home"] == team_name)
        if is_home:
            stats["weight_sum_home"] += weight
        else:
            stats["weight_sum_away"] += weight

                # Utiliser xG réel en priorité (Bzzoiro), sinon les buts
        if is_home:
            if r["xg_home_real"] is not None and r["xg_away_real"] is not None:
                team_gf = r["xg_home_real"]
                team_ga = r["xg_away_real"]
            else:
                team_gf = r["home_goals"]
                team_ga = r["away_goals"]
        else:
            if r["xg_away_real"] is not None and r["xg_home_real"] is not None:
                team_gf = r["xg_away_real"]
                team_ga = r["xg_home_real"]
            else:
                team_gf = r["away_goals"]
                team_ga = r["home_goals"]        
        # On pondère les buts
        stats["weighted_gf"] += team_gf * weight
        stats["weighted_ga"] += team_ga * weight
        
        if is_home:
            stats["weighted_gf_home"] += team_gf * weight
            stats["weighted_ga_home"] += team_ga * weight
        else:
            stats["weighted_gf_away"] += team_gf * weight
            stats["weighted_ga_away"] += team_ga * weight

        # Forme et points (on garde les 5 derniers)
        if len(stats["form_list"]) < 5:
            if team_gf > team_ga:
                stats["form_list"].append("W")
            elif team_gf == team_ga:
                stats["form_list"].append("D")
            else:
                stats["form_list"].append("L")
                
        if team_gf > team_ga: stats["wins"] += 1
        elif team_gf == team_ga: stats["draws"] += 1
        else: stats["losses"] += 1

    stats["form"] = "".join(stats["form_list"][::-1]) # Du plus ancien au plus récent
    
    # Nombre de matchs réels à domicile/extérieur (pour le Shrinkage)
    stats["n_home"] = sum(1 for r in rows if r["home"] == team_name)
    stats["n_away"] = sum(1 for r in rows if r["away"] == team_name)

    return stats

def calc_expected_goals_v2e(league_code: str, home_team: str, away_team: str, before_date: str = None):
    """v2e : Poisson + Dixon-Coles + Shrinkage + Time Decay. As-of si before_date fourni."""
    base = LEAGUE_AVG_GOALS.get(league_code, 2.7)
    
    hs = compute_stats_from_history(home_team, before_date=before_date)
    as_ = compute_stats_from_history(away_team, before_date=before_date)
    
    # ... le reste de la fonction ne change PAS    
    if (not hs or not as_ or hs["matches_played"] < 3 or as_["matches_played"] < 3):
        return ((base / 2.0) * _SQRT_HA, (base / 2.0) / _SQRT_HA)

    la_h = (base / 2.0) * _SQRT_HA
    la_a = (base / 2.0) / _SQRT_HA
    K = 10.0
    
        # 1. Poids effectifs par zone (time decay)
    w_home_h = max(hs["weight_sum_home"], 0.1)   # poids des matchs domicile de A
    w_away_a = max(as_["weight_sum_away"], 0.1)   # poids des matchs extérieur de B
    w_away_h = max(hs["weight_sum_away"], 0.1)   # poids des matchs extérieur de A
    w_home_a = max(as_["weight_sum_home"], 0.1)   # poids des matchs domicile de B

    # 2. Moyennes par match (dénominateur correct)
    att_home = hs["weighted_gf_home"] / w_home_h if hs["n_home"] > 0 else (hs["weighted_gf"] / max(hs["weight_sum"], 0.1))
    def_home = hs["weighted_ga_home"] / w_home_h if hs["n_home"] > 0 else (hs["weighted_ga"] / max(hs["weight_sum"], 0.1))
    att_away = as_["weighted_gf_away"] / w_away_a if as_["n_away"] > 0 else (as_["weighted_gf"] / max(as_["weight_sum"], 0.1))
    def_away = as_["weighted_ga_away"] / w_away_a if as_["n_away"] > 0 else (as_["weighted_ga"] / max(as_["weight_sum"], 0.1))

    # 3. Shrinkage bayésien (utiliser les poids effectifs, pas n_home/n_away)
    att_home_shrunk = (att_home * w_home_h + K * la_h) / (w_home_h + K)
    def_away_shrunk = (def_away * w_away_a + K * la_h) / (w_away_a + K)
    att_away_shrunk = (att_away * w_away_a + K * la_a) / (w_away_a + K)
    def_home_shrunk = (def_home * w_home_h + K * la_a) / (w_home_h + K)
    # 3. Calcul final
    hx = (att_home_shrunk * def_away_shrunk) / la_h
    ax = (att_away_shrunk * def_home_shrunk) / la_a
    
    # 4. Forme
        
    # 5. Limites
    hx = max(0.6, min(3.0, round(hx, 2)))
    ax = max(0.6, min(3.0, round(ax, 2)))
    
    tot = hx + ax
    if tot > 4.5:
        r = 4.5 / tot
        hx = round(hx * r, 2)
        ax = round(ax * r, 2)

        # ✅ NOUVEAU : ajustement H2H (30% H2H, 70% xG normal)
    try:
        h2h = _get_h2h(home_team, away_team, before_date or datetime.now().isoformat(), limit=10)
        if h2h and h2h["total"] >= 3:
            H2H_WEIGHT = 0.30
            
            # Cap les stats H2H pour éviter les extrêmes (ex: 7-0)
            h2h_home = min(h2h["avg_home_goals"], 3.5)
            h2h_away = min(h2h["avg_away_goals"], 3.5)
            
            hx = (1 - H2H_WEIGHT) * hx + H2H_WEIGHT * h2h_home
            ax = (1 - H2H_WEIGHT) * ax + H2H_WEIGHT * h2h_away
            
            # Re-cap à 0.6-3.0
            hx = max(0.6, min(3.0, round(hx, 2)))
            ax = max(0.6, min(3.0, round(ax, 2)))
            
            # Re-cap du total (max 4.5)
            tot = hx + ax
            if tot > 4.5:
                r = 4.5 / tot
                hx = round(hx * r, 2)
                ax = round(ax * r, 2)
    except Exception as e:
        print(f"⚠️ H2H blend {home_team}-{away_team}: {e}")
    
    return hx, ax
        
    return hx, ax

def predict_all_markets(home_xg: float, away_xg: float) -> dict:
    MAX_GOALS = 10
    score_probs = {}
    total_prob = 0.0
    for h in range(MAX_GOALS + 1):
        p_h = poisson_prob(h, home_xg)
        for a in range(MAX_GOALS + 1):
            p_a = poisson_prob(a, away_xg)
            p = p_h * p_a * _tau(h, a, home_xg, away_xg)
            score_probs[(h, a)] = p
            total_prob += p
    if total_prob > 0:
        for k in score_probs:
            score_probs[k] /= total_prob

    home_win = sum(p for (h, a), p in score_probs.items() if h > a)
    draw = sum(p for (h, a), p in score_probs.items() if h == a)
    away_win = sum(p for (h, a), p in score_probs.items() if h < a)

    total_dist = {}
    for (h, a), p in score_probs.items():
        t = h + a
        total_dist[t] = total_dist.get(t, 0) + p

    def over(line):
        return sum(p for t, p in total_dist.items() if t > line)

    over_15 = over(1.5)
    over_25 = over(2.5)
    over_35 = over(3.5)
    over_45 = over(4.5)

    p_home_scores = 1 - poisson_prob(0, home_xg)
    p_away_scores = 1 - poisson_prob(0, away_xg)
    btts_yes = p_home_scores * p_away_scores

    total_xg = home_xg + away_xg
    first_half_goal = 1 - math.exp(-0.45 * total_xg)
    handicap_home_1 = sum(p for (h, a), p in score_probs.items() if h - a >= 2)
    handicap_away_1 = sum(p for (h, a), p in score_probs.items() if a - h >= 2)

    main_probs = [home_win, draw, away_win, over_15, over_25, btts_yes]
    best = max(main_probs)
    confidence = max(0.0, min(1.0, (best - 0.33) / 0.67))

    return {
        "home_win": round(home_win, 3),
        "draw": round(draw, 3),
        "away_win": round(away_win, 3),
        "over_15": round(over_15, 3),
        "under_15": round(1 - over_15, 3),
        "over_25": round(over_25, 3),
        "under_25": round(1 - over_25, 3),
        "over_35": round(over_35, 3),
        "under_35": round(1 - over_35, 3),
        "over_45": round(over_45, 3),
        "under_45": round(1 - over_45, 3),
        "btts_yes": round(btts_yes, 3),
        "btts_no": round(1 - btts_yes, 3),
        "first_half_goal": round(first_half_goal, 3),
        "handicap_home_1": round(handicap_home_1, 3),
        "handicap_away_1": round(handicap_away_1, 3),
        "home_xg": home_xg,
        "away_xg": away_xg,
        "total_xg": round(total_xg, 2),
        "confidence": round(confidence, 2),
    }


def predict_extended_markets(home_xg, away_xg, home_win, draw, away_win):
    MAX_GOALS = 8
    score_probs = {}
    for h in range(MAX_GOALS + 1):
        p_h = poisson_prob(h, home_xg)
        for a in range(MAX_GOALS + 1):
            p_a = poisson_prob(a, away_xg)
            score_probs[(h, a)] = p_h * p_a

    dc_1x = home_win + draw
    dc_12 = home_win + away_win
    dc_x2 = draw + away_win
    dnb_home = home_win / (home_win + away_win) if (home_win + away_win) > 0 else 0
    dnb_away = away_win / (home_win + away_win) if (home_win + away_win) > 0 else 0
    over_05 = 1 - score_probs.get((0, 0), 0)
    under_05 = score_probs.get((0, 0), 0)
    btts_yes = (1 - poisson_prob(0, home_xg)) * (1 - poisson_prob(0, away_xg))

    btts_over_25 = 0.0
    btts_under_35 = 0.0
    for (h, a), p in score_probs.items():
        if h > 0 and a > 0:
            if (h + a) > 2.5:
                btts_over_25 += p
            if (h + a) < 3.5:
                btts_under_35 += p

    handicap_home_minus1 = sum(p for (h, a), p in score_probs.items() if h - a >= 2)
    handicap_away_minus1 = sum(p for (h, a), p in score_probs.items() if a - h >= 2)
    handicap_home_plus1 = sum(p for (h, a), p in score_probs.items() if h - a >= -1)
    handicap_away_plus1 = sum(p for (h, a), p in score_probs.items() if a - h >= -1)
    handicap_home_minus2 = sum(p for (h, a), p in score_probs.items() if h - a >= 3)
    handicap_away_minus2 = sum(p for (h, a), p in score_probs.items() if a - h >= 3)

    total_xg = home_xg + away_xg
    first_half_goal = 1 - math.exp(-0.45 * total_xg)

    h_xg_1mt = home_xg * 0.45
    a_xg_1mt = away_xg * 0.45
    p_h_0_1mt = math.exp(-h_xg_1mt)
    p_h_1_1mt = h_xg_1mt * math.exp(-h_xg_1mt)
    p_a_0_1mt = math.exp(-a_xg_1mt)
    p_a_1_1mt = a_xg_1mt * math.exp(-a_xg_1mt)
    prob_under_15_1mt = (p_h_0_1mt + p_h_1_1mt) * (p_a_0_1mt + p_a_1_1mt)
    first_half_over_15 = 1 - prob_under_15_1mt

    top_scores = sorted(score_probs.items(), key=lambda x: x[1], reverse=True)[:3]
    exact_scores = [{"score": str(h) + "-" + str(a), "prob": round(p, 3)} for (h, a), p in top_scores]
    home_scores = 1 - poisson_prob(0, home_xg)
    away_scores = 1 - poisson_prob(0, away_xg)

    return {
        "dc_1x": round(dc_1x, 3),
        "dc_12": round(dc_12, 3),
        "dc_x2": round(dc_x2, 3),
        "dnb_home": round(dnb_home, 3),
        "dnb_away": round(dnb_away, 3),
        "over_05": round(over_05, 3),
        "under_05": round(under_05, 3),
        "btts_over_25": round(btts_over_25, 3),
        "btts_under_35": round(btts_under_35, 3),
        "handicap_home_minus1": round(handicap_home_minus1, 3),
        "handicap_away_minus1": round(handicap_away_minus1, 3),
        "handicap_home_plus1": round(handicap_home_plus1, 3),
        "handicap_away_plus1": round(handicap_away_plus1, 3),
        "handicap_home_minus2": round(handicap_home_minus2, 3),
        "handicap_away_minus2": round(handicap_away_minus2, 3),
        "first_half_goal": round(first_half_goal, 3),
        "first_half_over_15": round(first_half_over_15, 3),
        "exact_scores": json.dumps(exact_scores),
        "home_scores": round(home_scores, 3),
        "away_scores": round(away_scores, 3),
    }


def generate_analysis(match: dict) -> str:
    home = match["home"]
    away = match["away"]
    league = match["league"]
    hw = match.get("home_win") or 0.33
    d = match.get("draw") or 0.34
    aw = match.get("away_win") or 0.33
    over_15 = match.get("over_15") or 0.5
    over_25 = match.get("over_25") or 0.5
    under_35 = match.get("under_35") or 0.5
    btts = match.get("btts_yes") or 0.5
    fh = match.get("first_half_goal") or 0.5
    hxg = match.get("home_xg") or 0.0
    axg = match.get("away_xg") or 0.0
    total_xg = match.get("total_xg") or 0.0
    markets = {
        "Victoire " + home: hw, "Match nul": d, "Victoire " + away: aw,
        "+1.5 buts": over_15, "+2.5 buts": over_25, "-3.5 buts": under_35,
        "Les 2 equipes marquent": btts, "But en 1ere MT": fh,
    }
    best_name, best_prob = max(markets.items(), key=lambda x: x[1])

    return "\n".join([
        home + " vs " + away + " (" + league + ")",
        "",
        "Buts attendus : " + str(total_xg) + " (dom " + str(hxg) + " - ext " + str(axg) + ")",
        "1X2 : " + str(round(hw * 100)) + "% / " + str(round(d * 100)) + "% / " + str(round(aw * 100)) + "%",
        "Total : +1.5 " + str(round(over_15 * 100)) + "% | +2.5 " + str(round(over_25 * 100)) + "% | -3.5 " + str(round(under_35 * 100)) + "%",
        "BTTS : " + str(round(btts * 100)) + "% | But 1MT : " + str(round(fh * 100)) + "%",
        "",
        "Pronostic recommande : " + best_name + " (" + str(round(best_prob * 100)) + "%)",
    ])


# ===== FOOTBALL-CHARTS FETCH =====

async def fetch_footballcharts_fixtures(league_key: str, date_from: str, date_to: str):
    season = date.today().year
    if date.today().month < 7:
        season -= 1

    cache_key = f"fc:fixtures:{league_key}:{season}"
    cached = cache_get(cache_key)
    if cached is not None:
        filtered = []
        for f in cached:
            kickoff = (
                f.get("match_date") or f.get("kickoff_utc") or f.get("kickoff")
                or f.get("date") or f.get("datetime")
            )
            if kickoff and isinstance(kickoff, str) and date_from <= kickoff[:10] <= date_to:
                filtered.append(f)
        print(f"Football-Charts {league_key}: {len(cached)} en cache, {len(filtered)} dans la fenetre")
        return filtered

    url = f"{FC_BASE_URL}/leagues/{league_key}/fixtures/"
    params = {"season": season}
    headers = {}
    if FC_API_KEY:
        headers["Authorization"] = f"Bearer {FC_API_KEY}"

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(url, headers=headers, params=params)
            if r.status_code != 200:
                print(f"Erreur Football-Charts {league_key}: HTTP {r.status_code} - {r.text[:200]}")
                return []
            data = r.json()

            fixtures = []
            if isinstance(data, dict):
                fixtures = data.get("matches") or data.get("fixtures") or data.get("data") or []
            elif isinstance(data, list):
                fixtures = data

            if not fixtures:
                note = data.get("note") if isinstance(data, dict) else None
                print(f"Football-Charts {league_key}: aucun match ({note or 'liste vide'})")
                # On met quand même en cache le "vide" pour économiser les appels
                cache_set(cache_key, [], ttl_hours=3)
                return []

            # Cache avant filtre (on garde la liste complète)
            cache_set(cache_key, fixtures, ttl_hours=6)

            filtered = []
            for f in fixtures:
                kickoff = (
                    f.get("match_date") or f.get("kickoff_utc") or f.get("kickoff")
                    or f.get("date") or f.get("datetime")
                )
                if kickoff and isinstance(kickoff, str):
                    if date_from <= kickoff[:10] <= date_to:
                        filtered.append(f)
            print(f"Football-Charts {league_key}: {len(fixtures)} bruts, {len(filtered)} dans la fenetre")
            return filtered
    except Exception as e:
        print(f"Exception Football-Charts {league_key}: {e}")
        return []
        
async def fetch_fc_results_for_range(league_key: str, date_from: str, date_to: str):
    """Fetch FC results (finished matches) for a date range from /results/ endpoint."""
    year = date.today().year
    if date.today().month < 7:
        year -= 1
    season = f"{year}-{year+1}"   # ✅ format obligatoire "YYYY-YYYY"
    url = f"{FC_BASE_URL}/leagues/{league_key}/results/"
    headers = {"Authorization": f"Bearer {FC_API_KEY}"} if FC_API_KEY else {}
    
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(url, headers=headers, params={"season": season})
            if r.status_code != 200:
                return []
            data = r.json()
            matches = data if isinstance(data, list) else (data.get("matches") or [])
            
            # Filtre par date range
            filtered = []
            for m in matches:
                kickoff = m.get("match_date") or m.get("date") or m.get("kickoff_utc")
                if kickoff and date_from <= kickoff[:10] <= date_to:
                    filtered.append(m)
            return filtered
    except Exception as e:
        print(f"FC results fetch {league_key}: {e}")
        return []

def convert_footballcharts_to_internal(fixtures: list, league_code: str, league_name: str) -> list:
    import hashlib
    converted = []
    for f in fixtures:
        try:
            home = (f.get("home") or f.get("home_team") or f.get("homeTeam") or f.get("home_name") or "?")
            away = (f.get("away") or f.get("away_team") or f.get("awayTeam") or f.get("away_name") or "?")
            if isinstance(home, dict): home = home.get("name", "?")
            if isinstance(away, dict): away = away.get("name", "?")
                
            # ✅ FIX heures : priorise les champs contenant une heure réelle
            kickoff = (
                f.get("kickoff_utc") or f.get("kickoff")
                or f.get("datetime") or f.get("start_time")
                or f.get("match_date") or f.get("date")
            )
            if not kickoff: 
                continue
                
            if isinstance(kickoff, str) and "T" not in kickoff:
                # Essaie de concaténer avec un champ time séparé
                time_field = f.get("time") or f.get("start_time") or f.get("kickoff_time")
                if time_field and ":" in str(time_field):
                    kickoff = f"{kickoff}T{time_field}"
                else:
                    kickoff = kickoff + "T00:00:00"
                
            slug = f.get("slug") or f.get("id") or f"{league_code}-{home}-{away}-{kickoff[:10]}"
            
            hash_obj = hashlib.md5(str(slug).encode())
            numeric_hash = int(hash_obj.hexdigest(), 16) % (10**10)
            match_id = 2_000_000_000 + numeric_hash
            
            internal_match = {
                "id": match_id,
                "homeTeam": {"name": home, "crest": None},
                "awayTeam": {"name": away, "crest": None},
                "utcDate": kickoff,
                "status": "SCHEDULED",
                "score": {"fullTime": {"home": None, "away": None}},
                "league": {"name": league_name, "country": "International"},
                "_code": league_code,
            }
            converted.append(internal_match)
        except Exception as e:
            print(f"Erreur conversion Football-Charts {f.get('slug')}: {e}")
    return converted

# ===== GOAL API FETCH =====

async def fetch_goal_api_fixtures(league_id: str, date_from: str, date_to: str):
    if not GOAL_API_KEY:
        return []

    cache_key = f"goal:fixtures:{league_id}"

    # --- CACHE HIT ---
    cached = cache_get(cache_key)
    if cached is not None:
        filtered = []
        for f in cached:
            kickoff = f.get("kickoffUtc") or f.get("matchDate")
            if kickoff and isinstance(kickoff, str) and date_from <= kickoff[:10] <= date_to:
                filtered.append(f)
        print(f"GOAL API {league_id}: {len(cached)} en cache, {len(filtered)} dans la fenetre")
        return filtered

    # --- FETCH (pagination) ---
    url = f"{GOAL_API_BASE_URL}/leagues/{league_id}/fixtures"
    headers = {"Authorization": f"Bearer {GOAL_API_KEY}"}
    all_fixtures = []
    offset = 0
    limit = 50
    max_iterations = 10

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            for _ in range(max_iterations):
                params = {"limit": limit, "offset": offset}
                r = await client.get(url, headers=headers, params=params)
                if r.status_code != 200:
                    print(f"Erreur GOAL API {league_id} (offset={offset}): HTTP {r.status_code}")
                    break
                data = r.json()
                if not data.get("success"):
                    print(f"Erreur GOAL API {league_id}: {data.get('message', 'unknown')}")
                    break
                fixtures = data.get("data", [])
                if isinstance(fixtures, dict):
                    fixtures = fixtures.get("fixtures", [])
                if not fixtures:
                    break
                all_fixtures.extend(fixtures)
                pagination = data.get("pagination") or {}
                if not pagination.get("hasMore", False):
                    break
                offset += limit
                await asyncio.sleep(0.3)
    except Exception as e:
        print(f"Exception GOAL API {league_id}: {e}")
        return []

    # --- MISE EN CACHE (seulement si succès) ---
    if all_fixtures:
        cache_set(cache_key, all_fixtures, ttl_hours=6)

    # --- FILTRE ---
    filtered = []
    for f in all_fixtures:
        kickoff = f.get("kickoffUtc") or f.get("matchDate")
        if kickoff and isinstance(kickoff, str):
            if date_from <= kickoff[:10] <= date_to:
                filtered.append(f)
        else:
            filtered.append(f)

    print(f"GOAL API {league_id}: {len(all_fixtures)} bruts (toutes pages), {len(filtered)} dans la fenetre")
    return filtered

def convert_goal_api_to_internal(fixtures: list, league_code: str, league_name: str) -> list:
    """Convertit le format GOAL API vers le format interne."""
    import hashlib  # 👈 On s'assure que hashlib est importé ici
    
    converted = []
    for f in fixtures:
        try:
            home = f.get("homeTeamName") or f.get("homeTeam", {}).get("name") or "?"
            away = f.get("awayTeamName") or f.get("awayTeam", {}).get("name") or "?"
            kickoff = f.get("kickoffUtc") or f.get("matchDate")
            
            if not kickoff:
                continue
                
            if isinstance(kickoff, str) and "T" not in kickoff:
                kickoff = kickoff + "T00:00:00"
                
            status_raw = (f.get("matchStatus") or "SCHEDULED").upper()
            if status_raw in ["LIVE", "IN_PLAY", "1H", "2H", "HT"]:
                status = "IN_PLAY"
            elif status_raw in ["FINISHED", "FT"]:
                status = "FINISHED"
            else:
                status = "SCHEDULED"
                
            # 👈 LA LIGNE QUI MANQUAIT EST ICI :
            slug = f.get("id") or f"{league_code}-{home}-{away}-{kickoff[:10]}"
            
            # Le hachage déterministe pour éviter les doublons à chaque redémarrage
            hash_obj = hashlib.md5(str(slug).encode())
            numeric_hash = int(hash_obj.hexdigest(), 16) % (10**10)
            match_id = 3_000_000_000 + numeric_hash
            
            internal_match = {
                "id": match_id,
                "homeTeam": {"name": home, "crest": None},
                "awayTeam": {"name": away, "crest": None},
                "utcDate": kickoff,
                "status": status,
                "score": {
                    "fullTime": {
                        "home": f.get("homeTeamScore") or f.get("homeScore"),    # ✅ fix
                        "away": f.get("awayTeamScore") or f.get("awayScore"),    # ✅ fix
                    }
                },
                "league": {"name": league_name, "country": "International"},
                "_code": league_code,
            }
            converted.append(internal_match)
        except Exception as e:
            print(f"Erreur conversion GOAL API {f.get('id')}: {e}")
            
    return converted

# ===== BOOKMAKER ODDS (The Odds API) =====

def _norm_team_name(s: str) -> str:
    """Normalise un nom d'équipe pour matching (Odds API vs DB)."""
    if not s:
        return ""
    n = s.lower().strip()
    # Retire suffixes/prefixes courants
    for prefix in ["fc ", "ac ", "as ", "sc ", "cf ", "rc ", "cd ", "ca ", "us ", "ssc ", "ss "]:
        if n.startswith(prefix):
            n = n[len(prefix):]
    for suffix in [" fc", " ac", " sc", " cf", " rc", " cd", " ca", " afc", " ssc", " ss"]:
        if n.endswith(suffix):
            n = n[:-len(suffix)]
    return n.replace(" ", "").replace("-", "").replace(".", "").replace("'", "").strip()


async def _fetch_odds_api_events(sport_key: str) -> list:
    """Récupère les événements à venir pour un sport (GRATUIT — 0 crédit)."""
    if not ODDS_API_KEY:
        return []
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(
                f"{ODDS_API_BASE}/sports/{sport_key}/events",
                params={"apiKey": ODDS_API_KEY}
            )
            if r.status_code != 200:
                print(f"  ⚠️ odds events {sport_key}: HTTP {r.status_code}")
                return []
            return r.json()
    except Exception as e:
        print(f"  ⚠️ odds events {sport_key}: {e}")
        return []


async def _fetch_odds_api_match(sport_key: str, event_id: str) -> dict:
    """Récupère les cotes d'un événement (PAYANT — 2 crédits pour h2h+totals)."""
    if not ODDS_API_KEY:
        return {}
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(
                f"{ODDS_API_BASE}/sports/{sport_key}/events/{event_id}/odds",
                params={
                    "apiKey": ODDS_API_KEY,
                    "regions": "eu",
                    "markets": "h2h,totals",
                    "oddsFormat": "decimal",
                }
            )
            if r.status_code != 200:
                return {}
            # Log du quota restant
            rem = r.headers.get("x-requests-remaining")
            if rem:
                print(f"    Quota restant: {rem}")
            return r.json()
    except Exception as e:
        print(f"  ⚠️ odds match {event_id}: {e}")
        return {}


def _map_odds_api_outcome(market_key: str, outcome: dict, home: str, away: str) -> str:
    """Mappe un outcome The Odds API vers notre clé interne."""
    name = (outcome.get("name") or "").strip()
    point = outcome.get("point")

    if market_key == "h2h":
        if name.lower() == home.lower():
            return "1"
        if name.lower() == away.lower():
            return "2"
        if name.lower() == "draw":
            return "X"

    if market_key == "totals" and point is not None:
        line = str(point).replace(".0", "")
        if name.lower() == "over":
            return f"+{line}"
        if name.lower() == "under":
            return f"-{line}"

    if market_key == "spreads" and point is not None:
        # Handicap — à mapper si tu veux l'utiliser
        pass

    return None


def _get_bookmaker_odd(match_id: int, market: str) -> float:
    """Récupère la cote bookmaker depuis la table (None si absente)."""
    conn = db(); c = conn.cursor()
    c.execute("""
        SELECT cote_bookmaker FROM bookmaker_odds
        WHERE match_id = %s AND market = %s
        ORDER BY fetched_at DESC LIMIT 1
    """, (match_id, market))
    row = c.fetchone()
    c.close(); conn.close()
    return float(row["cote_bookmaker"]) if row and row["cote_bookmaker"] else None

def _get_all_bookmaker_odds_for_match(match_id: int) -> dict:
    """Récupère TOUTES les cotes d'un match en 1 requête.
    Prend la MEILLEURE cote par marché (gestion doublons 1er/2e compte)."""
    try:
        conn = db()
        try:
            c = conn.cursor()
            c.execute("""
                SELECT market, MAX(cote_bookmaker) as cote_bookmaker
                FROM bookmaker_odds
                WHERE match_id = %s
                GROUP BY market
            """, (match_id,))
            rows = c.fetchall()
            return {r["market"]: float(r["cote_bookmaker"]) for r in rows if r["cote_bookmaker"]}
        finally:
            conn.close()
    except Exception as e:
        print(f"⚠️ _get_all_bookmaker_odds_for_match({match_id}): {e}")
        return {}
        
def _derive_dc_odd(raw_odds: dict, dc_label: str):
    """Dérive une cote double chance (1X, 12, X2) depuis les cotes 1/X/2."""
    c1 = raw_odds.get("1")
    cx = raw_odds.get("X")
    c2 = raw_odds.get("2")
    
    if dc_label == "1X":
        if not c1 or not cx: return None
        p = 1.0/c1 + 1.0/cx
    elif dc_label == "12":
        if not c1 or not c2: return None
        p = 1.0/c1 + 1.0/c2
    elif dc_label == "X2":
        if not cx or not c2: return None
        p = 1.0/cx + 1.0/c2
    else:
        return None
    
    return round(1.0 / p, 2) if p > 0 else None

def _derive_btts_composite(raw_odds: dict, label: str):
    """Dérive BTTS+2.5 ou BTTS-3.5 depuis BTTS + totals.
    Approximation multiplicative avec facteur de sécurité 0.9.
    (BTTS et Over/Under sont corrélés → cote réelle < produit pur)."""
    c_btts = raw_odds.get("BTTS")
    if not c_btts: return None
    
    if label == "BTTS+2.5":
        c_other = raw_odds.get("+2.5")
    elif label == "BTTS-3.5":
        c_other = raw_odds.get("-3.5")
    else:
        return None
    
    if not c_other: return None
    
    return round(c_btts * c_other * 0.9, 2)


def proba_to_bookmaker_odd(proba: float, margin: float = 0.05) -> float:
    """Convertit une probabilité en cote bookmaker avec marge (fallback)."""
    if not proba or proba <= 0:
        return 1.01
    return round(1.0 / (proba * (1 + margin)), 2)


async def sync_bookmaker_odds(days_ahead: int = 3, cooldown_hours: int = 48, force: bool = False):
    """
    Récupère les cotes bookmaker via The Odds API.
    Stratégie : /events (gratuit) d'abord → /odds (payant) seulement si match en DB.
    """
    if not ODDS_API_KEY:
        print("  ⚠️ Pas de clé ODDS_API_KEY → skip")
        return

    today = date.today()
    date_to = (today + timedelta(days=days_ahead)).isoformat()

    # 1. Charge les matchs SCHEDULED/TIMED à venir, groupés par ligue
    conn = db(); c = conn.cursor()
    c.execute("""
        SELECT id, home, away, league, SUBSTRING(kickoff, 1, 10) as day
        FROM matches
        WHERE status IN ('SCHEDULED', 'TIMED')
          AND SUBSTRING(kickoff, 1, 10) BETWEEN %s AND %s
        ORDER BY kickoff ASC
    """, (today.isoformat(), date_to))
    db_matches = c.fetchall()
    c.close(); conn.close()

    if not db_matches:
        print("  Aucun match à venir")
        return

        # ✅ Filtre priority + date J+1 (économie quota)
    PRIORITY_ODDS_LEAGUES = {
        # 5 grands championnats
        "Premier League",
        "La Liga",
        "Serie A",
        "Bundesliga",
        "Ligue 1",
        # Eredivisie (Pays-Bas)
        "Eredivisie",
        # Saudi Pro League
        "Saudi Pro League",
    }
    tomorrow_str = (today + timedelta(days=1)).isoformat()
    
    matches_by_league = {}
    skipped = 0
    for m in db_matches:
        lg = m["league"]
        if lg not in ODDS_SPORT_KEYS:
            continue
        if lg not in PRIORITY_ODDS_LEAGUES:
            skipped += 1
            continue
        if m["day"] > tomorrow_str:
            skipped += 1
            continue
        matches_by_league.setdefault(lg, []).append(m)
    
    if skipped > 0:
        print(f"  ⏭️ {skipped} matchs skippés (non-priority ou date > J+1)")

    print(f"  {len(matches_by_league)} ligues couvertes / {len(db_matches)} matchs")
    if not matches_by_league:
        return

    total_odds = 0
    credits_used = 0

    async with httpx.AsyncClient(timeout=20) as client:
        for league_name, league_matches in matches_by_league.items():
            sport_key = ODDS_SPORT_KEYS[league_name]

            # 3. Appel /events (GRATUIT) pour voir les matchs disponibles
            try:
                r = await client.get(
                    f"{ODDS_API_BASE}/sports/{sport_key}/events",
                    params={"apiKey": ODDS_API_KEY}
                )
                if r.status_code != 200:
                    print(f"  ⚠️ events {sport_key}: HTTP {r.status_code}")
                    continue
                events = r.json()
            except Exception as e:
                print(f"  ⚠️ events {sport_key}: {e}")
                continue

            if not events:
                print(f"  {sport_key}: aucun event à venir")
                continue

            # 4. Matching DB ↔ Events par (home_norm, away_norm, date)
            # On construit un index des events par date pour matcher efficacement
            events_by_day = {}
            for ev in events:
                ev_day = (ev.get("commence_time") or "")[:10]
                events_by_day.setdefault(ev_day, []).append(ev)

            matched_events = []  # (match_db, event)
            for m in league_matches:
                db_home = _norm_team_name(m["home"])
                db_away = _norm_team_name(m["away"])
                candidates = events_by_day.get(m["day"], [])
                for ev in candidates:
                    ev_home = _norm_team_name(ev.get("home_team", ""))
                    ev_away = _norm_team_name(ev.get("away_team", ""))
                    # Match exact normalisé OU match par inclusion (home ET away)
                    if (db_home == ev_home and db_away == ev_away) or \
                       (db_home in ev_home or ev_home in db_home) and \
                       (db_away in ev_away or ev_away in db_away):
                        matched_events.append((m, ev))
                        break

            if not matched_events:
                print(f"  {sport_key}: 0 match DB↔Events")
                continue

            print(f"  {sport_key}: {len(matched_events)} matchs à fetcher")

            # 5. Pour chaque match matche, appel /odds (PAYANT — 2 crédits)
            for m, ev in matched_events:
                event_id = ev.get("id")
                if not event_id:
                    continue
                
                # ✅ FIX : skip si déjà fetched < 12h
                conn = db(); c = conn.cursor()
                c.execute("""
                    SELECT MAX(fetched_at) as last FROM bookmaker_odds 
                    WHERE match_id = %s AND fetched_at > NOW() - INTERVAL '12 hours'
                """, (m["id"],))
                row = c.fetchone()
                c.close(); conn.close()
                if row and row["last"]:
                    continue  # déjà fresh, skip (0 crédit)
                try:
                    r = await client.get(
                        f"{ODDS_API_BASE}/sports/{sport_key}/events/{event_id}/odds",
                        params={
                            "apiKey": ODDS_API_KEY,
                            "regions": "eu",
                            "markets": "h2h,totals",
                            "oddsFormat": "decimal",
                        }
                    )
                    if r.status_code != 200:
                        continue
                    credits_used += 2  # h2h + totals × 1 région

                    rem = r.headers.get("x-requests-remaining")
                    if rem:
                        print(f"    {m['home']} vs {m['away']} → quota restant: {rem}")

                    ev_odds = r.json()
                    for bm in ev_odds.get("bookmakers", []):
                        bm_key = (bm.get("key") or "").lower()
                        for mk in bm.get("markets", []):
                            mk_key = mk.get("key")
                            for out in mk.get("outcomes", []):
                                internal_market = _map_odds_api_outcome(
                                    mk_key, out, ev.get("home_team", ""), ev.get("away_team", "")
                                )
                                if not internal_market:
                                    continue
                                price = out.get("price")
                                if price is None:
                                    continue
                                conn = db(); c = conn.cursor()
                                c.execute("""
                                    INSERT INTO bookmaker_odds 
                                    (match_id, bookmaker, market, cote_bookmaker, fetched_at)
                                    VALUES (%s, %s, %s, %s, NOW())
                                    ON CONFLICT (match_id, bookmaker, market) DO UPDATE SET
                                        cote_bookmaker = EXCLUDED.cote_bookmaker,
                                        fetched_at = EXCLUDED.fetched_at
                                """, (m["id"], bm_key, internal_market, float(price)))
                                conn.commit(); c.close(); conn.close()
                                total_odds += 1

                except Exception as e:
                    print(f"    odds {event_id}: {e}")
                await asyncio.sleep(0.2)

            await asyncio.sleep(0.5)

    print(f"=== Sync odds terminé : {total_odds} cotes stockées, ~{credits_used} crédits ===")

def _get_last_odds_sync():
    """Retourne la dernière date de sync réussie (via MAX(fetched_at))."""
    try:
        conn = db()
        try:
            c = conn.cursor()
            c.execute("SELECT MAX(fetched_at) as last FROM bookmaker_odds")
            row = c.fetchone()
            return row["last"] if row and row["last"] else None
        finally:
            conn.close()
    except Exception:
        return None

async def sync_btts_odds(days_ahead: int = 3, cooldown_hours: int = 48, force: bool = False):
    """
    Sync BTTS + totals via 2e compte Odds API (Config B).
    Alimente le Risky BTTS avec BTTS, BTTS+2.5, BTTS-3.5.
    """
    if not ODDS_API_KEY_BTTS:
        print("  ⚠️ Pas de clé ODDS_API_KEY_BTTS → skip")
        return
    
    # Cooldown 48h
    if not force:
        last = _get_last_odds_sync()  # réutilise le cooldown global
        if last:
            age_h = (datetime.now() - last).total_seconds() / 3600
            if age_h < cooldown_hours:
                print(f"  ⏭️ Sync BTTS skippé — dernière sync il y a {age_h:.1f}h")
                return
    
    today = date.today()
    date_to = (today + timedelta(days=days_ahead)).isoformat()
    
    conn = db(); c = conn.cursor()
    c.execute("""
        SELECT id, home, away, league, SUBSTRING(kickoff, 1, 10) as day
        FROM matches
        WHERE status IN ('SCHEDULED', 'TIMED')
          AND SUBSTRING(kickoff, 1, 10) BETWEEN %s AND %s
    """, (today.isoformat(), date_to))
    db_matches = c.fetchall()
    c.close(); conn.close()
    
    if not db_matches:
        print("  Aucun match à venir (BTTS)")
        return
    
    PRIORITY_LEAGUES = {
        "Premier League", "La Liga", "Serie A", "Bundesliga",
        "Ligue 1", "Eredivisie", "Saudi Pro League",
    }
    tomorrow = (today + timedelta(days=1)).isoformat()
    
    matches_by_league = {}
    for m in db_matches:
        lg = m["league"]
        if lg not in ODDS_SPORT_KEYS: continue
        if lg not in PRIORITY_LEAGUES: continue
        if m["day"] > tomorrow: continue
        matches_by_league.setdefault(lg, []).append(m)
    
    if not matches_by_league:
        return
    
    total = 0
    credits = 0
    async with httpx.AsyncClient(timeout=20) as client:
        for league_name, league_matches in matches_by_league.items():
            sport_key = ODDS_SPORT_KEYS[league_name]
            
            # /events (gratuit)
            r = await client.get(
                f"{ODDS_API_BASE}/sports/{sport_key}/events",
                params={"apiKey": ODDS_API_KEY_BTTS}
            )
            if r.status_code != 200: continue
            events = r.json()
            events_by_day = {}
            for ev in events:
                events_by_day.setdefault((ev.get("commence_time") or "")[:10], []).append(ev)
            
            for m in league_matches:
                db_home = _norm_team_name(m["home"])
                db_away = _norm_team_name(m["away"])
                ev = None
                for cand in events_by_day.get(m["day"], []):
                    if (_norm_team_name(cand.get("home_team","")) == db_home
                        and _norm_team_name(cand.get("away_team","")) == db_away):
                        ev = cand
                        break
                if not ev: continue
                eid = ev.get("id")
                
                # /odds avec markets=btts,totals (Config B)
                r2 = await client.get(
                    f"{ODDS_API_BASE}/sports/{sport_key}/events/{eid}/odds",
                    params={
                        "apiKey": ODDS_API_KEY_BTTS,
                        "regions": "eu",
                        "markets": "btts,totals",
                        "oddsFormat": "decimal",
                    }
                )
                if r2.status_code != 200: continue
                credits += 2  # btts + totals × 1 région
                ev_odds = r2.json()
                
                for bm in ev_odds.get("bookmakers", []):
                    bm_key = (bm.get("key") or "").lower()
                    for mk in bm.get("markets", []):
                        mk_key = mk.get("key")
                        for out in mk.get("outcomes", []):
                            internal = _map_btts_outcome(mk_key, out)
                            if not internal: continue
                            price = out.get("price")
                            if price is None: continue
                            conn = db(); c = conn.cursor()
                            c.execute("""
                                INSERT INTO bookmaker_odds
                                (match_id, bookmaker, market, cote_bookmaker, fetched_at)
                                VALUES (%s, %s, %s, %s, NOW())
                                ON CONFLICT (match_id, bookmaker, market) DO UPDATE SET
                                    cote_bookmaker = EXCLUDED.cote_bookmaker,
                                    fetched_at = EXCLUDED.fetched_at
                            """, (m["id"], bm_key, internal, float(price)))
                            conn.commit(); c.close(); conn.close()
                            total += 1
                await asyncio.sleep(0.2)
    
    print(f"=== Sync BTTS terminé : {total} cotes, ~{credits} crédits ===")


def _map_btts_outcome(market_key: str, outcome: dict):
    """Mappe btts/totals outcomes vers nos clés internes."""
    name = (outcome.get("name") or "").lower().strip()
    point = outcome.get("point")
    
    if market_key == "btts":
        if name == "yes": return "BTTS"
        if name == "no": return "BTTS_NO"
    
    if market_key == "totals" and point is not None:
        line = str(point).replace(".0", "")
        if name == "over": return f"+{line}"
        if name == "under": return f"-{line}"
    
    return None
    
def _map_api_bet_to_market(bet_id: int, bet_name: str, value: str) -> str:
    """Mappe un bet API-Football vers notre clé de marché interne.
    Retourne None si non mappé."""
    name = (bet_name or "").lower()
    val = (value or "").lower().strip()

    # 1X2 (Match Winner) — bet_id classique = 1
    if "match winner" in name or bet_id == 1:
        if val in ("home", "1"): return "1"
        if val in ("draw", "x"): return "X"
        if val in ("away", "2"): return "2"

    # BTTS
    if "both teams score" in name or "btts" in name:
        if val == "yes": return "BTTS"

    # Over/Under 2.5
    if "over/under" in name and "2.5" in val:
        if "over" in val: return "+2.5"
        if "under" in val: return "-2.5"

    # Over/Under 3.5
    if "over/under" in name and "3.5" in val:
        if "under" in val: return "-3.5"

    # Over 1.5
    if "over/under" in name and "1.5" in val:
        if "over" in val: return "+1.5"

    # Double Chance
    if "double chance" in name:
        if val == "home/draw" or val == "1x": return "1X"
        if val == "home/away" or val == "12": return "12"
        if val == "draw/away" or val == "x2": return "X2"

    return None  # non mappé → ignoré

# ===== PIPELINE =====

async def fetch_competition_matches(code: str, date_from: str, date_to: str):
    cache_key = f"fdo:matches:{code}:{date_from}:{date_to}"
    cached = cache_get(cache_key)
    if cached is not None:
        print(f"FD {code}: {len(cached)} matchs en cache")
        return cached

    url = BASE_URL + "/competitions/" + code + "/matches"
    params = {"dateFrom": date_from, "dateTo": date_to}
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            r = await client.get(url, headers=HEADERS, params=params)
            increment_count()
            if r.status_code != 200:
                print("Erreur " + code + " : " + str(r.status_code))
                return []
            matches = r.json().get("matches", [])
            if matches:
                cache_set(cache_key, matches, ttl_hours=6)
            return matches
        except Exception as e:
            print("Exception " + code + " : " + str(e))
            return []

async def _fetch_zafronix_with_etag(url: str, headers: dict, params: dict, competition_name: str) -> list:
    """Fonction générique pour appeler Zafronix avec gestion du cache ETag."""
    if not ZAFRONIX_API_KEY:
        return []

    # On ajoute la clé API aux headers
    headers["X-API-Key"] = ZAFRONIX_API_KEY

    # 👈 On vérifie si on a un ETag en cache pour cette URL
    cached_etag = _ZAFRONIX_ETAG_CACHE.get(url)
    if cached_etag:
        headers["If-None-Match"] = cached_etag

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(url, headers=headers, params=params)

            # 👈 Si 304, les données n'ont pas changé : 0 quota consommé !
            if r.status_code == 304:
                print(f"Zafronix {competition_name} : 304 Not Modified (quota économisé)")
                return []

            if r.status_code != 200:
                print(f"Erreur Zafronix {competition_name} : {r.status_code}")
                return []

            # 👈 On sauvegarde le nouvel ETag pour la prochaine fois
            new_etag = r.headers.get("ETag")
            if new_etag:
                _ZAFRONIX_ETAG_CACHE[url] = new_etag

            data = r.json()
            # Zafronix renvoie parfois les données dans "matches", "data", ou directement
            events = data.get("matches") or data.get("data") or data
            if not isinstance(events, list):
                events = []
                
            return events
    except Exception as e:
        print(f"Exception Zafronix {competition_name} : {e}")
        return []

async def fetch_zafronix_europa_league(season: int, date_from: str, date_to: str):
    url = f"{ZAFRONIX_BASE_URL}/matches"
    params = {"season": season}
    events = await _fetch_zafronix_with_etag(url, {}, params, "Europa League")
    
    filtered = []
    for ev in events:
        ev_date = ev.get("date") or ev.get("utcDate") or ""
        if ev_date and date_from <= ev_date[:10] <= date_to:
            filtered.append(ev)
    print(f"Zafronix EL : {len(events)} matchs recus, {len(filtered)} dans la fenetre")
    return filtered

async def fetch_zafronix_conference_league(season: int, date_from: str, date_to: str):
    url = f"{ZAFRONIX_BASE_URL_UECL}/matches"
    params = {"season": season}
    events = await _fetch_zafronix_with_etag(url, {}, params, "Conference League")
    
    filtered = []
    for ev in events:
        ev_date = ev.get("date") or ev.get("utcDate") or ""
        if ev_date and date_from <= ev_date[:10] <= date_to:
            filtered.append(ev)
    print(f"Zafronix UECL : {len(events)} matchs recus, {len(filtered)} dans la fenetre")
    return filtered

async def fetch_zafronix_mls(season: int, date_from: str, date_to: str):
    url = f"{ZAFRONIX_BASE_URL_MLS}/matches"
    params = {"season": season}
    events = await _fetch_zafronix_with_etag(url, {}, params, "MLS")
    
    filtered = []
    for ev in events:
        ev_date = ev.get("date") or ev.get("utcDate") or ""
        if ev_date and date_from <= ev_date[:10] <= date_to:
            filtered.append(ev)
    print(f"Zafronix MLS : {len(events)} matchs recus, {len(filtered)} dans la fenetre")
    return filtered

async def fetch_zafronix_nations_league(season: int, date_from: str, date_to: str):
    url = f"{ZAFRONIX_NATIONS_LEAGUE_URL}/matches"
    # 👈 Attention : pour la Nations League, le paramètre est "year" (comme vu précédemment)
    params = {"year": season} 
    events = await _fetch_zafronix_with_etag(url, {}, params, "Nations League")
    
    filtered = []
    for ev in events:
        ev_date = ev.get("date") or ev.get("utcDate") or ""
        if ev_date and date_from <= ev_date[:10] <= date_to:
            filtered.append(ev)
    print(f"Zafronix Nations League : {len(events)} matchs recus, {len(filtered)} dans la fenetre")
    return filtered

                
def convert_zafronix_to_internal(events: list, league_code: str, league_name: str) -> list:
    converted = []
    for ev in events:
        try:
            raw_id = ev.get("id", 0)
            if isinstance(raw_id, str):
                import re
                digits = re.findall(r"\d+", raw_id)
                numeric = int(digits[-1]) if digits else 0
            else:
                numeric = int(raw_id) if raw_id else 0
            match_id = 1_000_000_000 + numeric

            status_raw = (ev.get("status") or "").upper()
            if isinstance(status_raw, dict):
                status_raw = (status_raw.get("short") or "").upper()
            if status_raw in ["FINISHED", "FT", "AET", "PEN"]:
                status = "FINISHED"
            elif status_raw in ["LIVE", "IN_PLAY", "1H", "2H", "HT"]:
                status = "IN_PLAY"
            else:
                status = "SCHEDULED"

            home_team = ev.get("homeTeam") or ev.get("home") or {}
            away_team = ev.get("awayTeam") or ev.get("away") or {}

            if isinstance(home_team, str):
                home_name = home_team
                home_crest = None
            else:
                home_name = home_team.get("name") or home_team.get("shortName") or "?"
                home_crest = home_team.get("crest") or home_team.get("logo")

            if isinstance(away_team, str):
                away_name = away_team
                away_crest = None
            else:
                away_name = away_team.get("name") or away_team.get("shortName") or "?"
                away_crest = away_team.get("crest") or away_team.get("logo")

            score = ev.get("score") or {}
            if isinstance(score, dict):
                full_time = score.get("fullTime") or score
                home_goals = full_time.get("home")
                away_goals = full_time.get("away")
            else:
                home_goals = None
                away_goals = None
            
            # ✅ FIX : fallback sur les champs top-level (homeScore/awayScore)
            if home_goals is None:
                home_goals = ev.get("homeScore")
            if away_goals is None:
                away_goals = ev.get("awayScore")
            
            # ✅ FIX : si le score est présent mais status pas FINISHED, forcer
            status_raw_check = (ev.get("status") or "").upper()
            if isinstance(status_raw_check, dict):
                status_raw_check = (status_raw_check.get("short") or "").upper()
            
            if home_goals is not None and away_goals is not None and status_raw_check not in ["FINISHED", "FT", "AET", "PEN"]:
                # Score présent → le match est fini
                status = "FINISHED"
            else:
                if status_raw_check in ["FINISHED", "FT", "AET", "PEN"]:
                    status = "FINISHED"
                elif status_raw_check in ["LIVE", "IN_PLAY", "1H", "2H", "HT"]:
                    status = "IN_PLAY"
                else:
                    status = "SCHEDULED"
            kickoff = ev.get("utcDate") or ev.get("date") or ev.get("dateEvent")
            time_str = (
                ev.get("time")
                or ev.get("strTime")
                or ev.get("startTime")
                or ev.get("kickoffTime")
                or ev.get("eventTime")
            )
            if kickoff and "T" not in kickoff and time_str:
                kickoff = f"{kickoff}T{time_str}"
            if kickoff and "T" not in kickoff:
                kickoff = f"{kickoff}T00:00:00"
            internal_match = {
                "id": match_id,
                "homeTeam": {"name": home_name, "crest": home_crest},
                "awayTeam": {"name": away_name, "crest": away_crest},
                "utcDate": kickoff,
                "status": status,
                "score": {"fullTime": {"home": home_goals, "away": away_goals}},
                "league": {"name": league_name, "country": "International"},
                "_code": league_code,
            }
            converted.append(internal_match)
        except Exception as e:
            print(f"Erreur conversion Zafronix {ev.get('id')}: {e}")
    return converted


# ===== BZZOIRO XG IMPORT =====
_TEAM_ALIASES = {}  # Vide pour l'instant, le fuzzy matching fait le travail

def _normalize_team(name: str) -> str:
    """Normalise un nom d'équipe (retire préfixes, suffixes, accents)."""
    if not name:
        return ""
    n = name.lower().strip()
    
    # Accents
    for a, b in [("é","e"),("è","e"),("ê","e"),("à","a"),("â","a"),
                 ("ô","o"),("û","u"),("ç","c"),("ã","a"),("õ","o"),("ñ","n"),
                 ("ü","u"),("ö","o"),("ä","a")]:
        n = n.replace(a, b)
    
    # Préfixes
    for prefix in ["fc ", "ac ", "as ", "sc ", "cf ", "rc ", "cd ", "ca ",
                   "club ", "deportivo ", "sporting ", "afc ", "ssc ", "ss ", "us ",
                   "clube ", "societade ", "societa ", "futebolclube "]:
        if n.startswith(prefix):
            n = n[len(prefix):]
    
    # Suffixes
    for suffix in [" fc", " ac", " sc", " cf", " rc", " cd", " ca",
                   " ec", " se", " afc", " ssc", " ss", " mg", " sp",
                   " fbc", " scf", " saf", " safp"]:
        if n.endswith(suffix):
            n = n[:-len(suffix)]
    
    return n.replace(" ", "").replace("-", "").replace(".", "").replace("&", "").strip()

import difflib

def _fuzzy_match(name1: str, name2: str) -> float:
    """Retourne un score de similarité (0-1) entre 2 noms normalisés."""
    return difflib.SequenceMatcher(None, name1, name2).ratio()


def _best_match(target_home: str, target_away: str, events: list, threshold: float = 0.75):
    """
    Cherche le meilleur match Bzzoiro pour (home, away) parmi une liste d'events.
    Retourne l'event_id si score >= threshold, sinon None.
    """
    home_norm = _normalize_team(target_home)
    away_norm = _normalize_team(target_away)

    best_score = 0.0
    best_event_id = None

    for ev in events:
        ev_home = _normalize_team(ev.get("home_team", ""))
        ev_away = _normalize_team(ev.get("away_team", ""))

        # Score direct (home=home, away=away) et inverse (home=away, away=home)
        score_direct = (_fuzzy_match(home_norm, ev_home) + _fuzzy_match(away_norm, ev_away)) / 2
        score_inverse = (_fuzzy_match(home_norm, ev_away) + _fuzzy_match(away_norm, ev_home)) / 2

        score = max(score_direct, score_inverse)
        if score > best_score:
            best_score = score
            best_event_id = ev.get("id")

    if best_score >= threshold:
        return best_event_id
    return None



async def fetch_bzzoiro_xg(event_id: int):
    """Récupère les xG d'un match via l'endpoint /stats/."""
    if not BZZOIRO_API_KEY:
        return None, None

    headers = {"Authorization": f"Token {BZZOIRO_API_KEY}"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{BZZOIRO_BASE_URL}/events/{event_id}/stats/", headers=headers)
            if r.status_code != 200:
                print(f"Bzzoiro stats {event_id}: HTTP {r.status_code}")
                return None, None
            data = r.json()

            # Structure : data["stats"]["home"]["xg"]["actual"] et ["away"]["xg"]["actual"]
            stats = data.get("stats", {}) or {}
            home_xg = (stats.get("home") or {}).get("xg", {}).get("actual")
            away_xg = (stats.get("away") or {}).get("xg", {}).get("actual")

            return home_xg, away_xg
    except Exception as e:
        print(f"Exception Bzzoiro stats {event_id}: {e}")
        return None, None

async def daily_pipeline():
    _H2H_CACHE.clear()
    global _PIPELINE_RUNNING
    if _PIPELINE_RUNNING or _HT_SYNC_STATUS.get("running"):
        print("=== Pipeline SKIP : sync en cours ou pipeline déjà lancé ===")
        return
    _PIPELINE_RUNNING = True
    try:
        print(f"=== Pipeline {datetime.now().isoformat()} ===")
        today = date.today()
        date_from = today.isoformat()
        date_to = (today + timedelta(days=DAYS_AHEAD)).isoformat()

        # ✅ CORRECTION : definir season AVANT les appels Zafronix
        season = today.year
        if today.month < 7:
            season -= 1

        all_matches = []

        # === football-data.org ===
        for code in COMPETITIONS:
            matches = await fetch_competition_matches(code, date_from, date_to)
            for m in matches:
                m["_code"] = code
            all_matches.extend(matches)
            await asyncio.sleep(7)

        # === Football-Charts.com (SAU, JPN, KOR) ===
        for code, league_key in FC_LEAGUES.items():
            league_name = {
                "SAU": "Saudi Pro League", "JPN": "J1 League", "KOR": "K League 1",
                "CHA": "Championship", "BL2": "2. Bundesliga", "SB": "Serie B",
                "L2": "Ligue 2", "ED": "Eerste Divisie", "P2": "Liga Portugal 2",
                "J2": "J2 League", "B2": "Brasileirão Série B",
                "LL2": "LaLiga2", "KL2": "K League 2",
                "WSL": "Women's Super League", "WF1": "Premiere Ligue Women",
                "WBL": "Bundesliga Women",
                "EGY": "Egyptian Premier League", "MAR": "Botola Pro",
                "ALG": "Ligue 1 Algeria",
            }.get(code, code)
            try:
                fixtures = await fetch_footballcharts_fixtures(league_key, date_from, date_to)
                converted = convert_footballcharts_to_internal(fixtures, code, league_name)
                all_matches.extend(converted)
                print(f"Football-Charts {code}: {len(converted)} matchs")
                await asyncio.sleep(1)
            except Exception as e:
                print(f"Erreur Football-Charts {code}: {e}")

        # === GOAL API (ARG, CHN) ===
        for code, league_id in GOAL_API_LEAGUES.items():
            league_name = {
                "ARG": "Liga Profesional Argentina",
                "CHN": "Chinese Super League",
            }.get(code, code)
            try:
                fixtures = await fetch_goal_api_fixtures(league_id, date_from, date_to)
                converted = convert_goal_api_to_internal(fixtures, code, league_name)
                all_matches.extend(converted)
                print(f"GOAL API {code}: {len(converted)} matchs")
                await asyncio.sleep(1)
            except Exception as e:
                print(f"Erreur GOAL API {code}: {e}")

        # === Zafronix : EL, UECL, MLS ===
        if ZAFRONIX_API_KEY:
            try:
                zaf_events = await fetch_zafronix_europa_league(season, date_from, date_to)
                converted = convert_zafronix_to_internal(zaf_events, "EL", "Europa League")
                all_matches.extend(converted)
                print(f"Zafronix EL: {len(converted)} matchs")
                await asyncio.sleep(1)
            except Exception as e:
                print(f"Erreur Zafronix EL: {e}")

        if ZAFRONIX_API_KEY:
            try:
                uecl_events = await fetch_zafronix_conference_league(season, date_from, date_to)
                converted = convert_zafronix_to_internal(uecl_events, "UECL", "Conference League")
                all_matches.extend(converted)
                print(f"Zafronix UECL: {len(converted)} matchs")
                await asyncio.sleep(1)
            except Exception as e:
                print(f"Erreur Zafronix UECL: {e}")

                # === Zafronix : Compétitions Internationales ===
        if ZAFRONIX_API_KEY:
            try:
                nl_events = await fetch_zafronix_nations_league(season, date_from, date_to)
                converted = convert_zafronix_to_internal(nl_events, "UNL", "UEFA Nations League")
                all_matches.extend(converted)
                print(f"Zafronix Nations League: {len(converted)} matchs")
                await asyncio.sleep(1)
            except Exception as e:
                print(f"Erreur Zafronix Nations League: {e}")

            
        if ZAFRONIX_API_KEY:
            try:
                mls_season = today.year
                mls_events = await fetch_zafronix_mls(mls_season, date_from, date_to)
                converted = convert_zafronix_to_internal(mls_events, "MLS", "Major League Soccer")
                all_matches.extend(converted)
                print(f"Zafronix MLS: {len(converted)} matchs")
                await asyncio.sleep(1)
            except Exception as e:
                print(f"Erreur Zafronix MLS: {e}")

        # === Stats équipes (football-data.org uniquement) ===
        print("Recuperation des stats d'equipes...")
        for code, league_name in COMPETITIONS.items():
            if code in ["WC", "EC"]:
                continue
            try:
                await fetch_team_stats(code, league_name)
                await asyncio.sleep(12)
            except Exception as e:
                print(f"Erreur stats {code}: {e}")

# === Logos (parallélisé + batch) ===
        print("Recuperation des logos...")

        # 1. Pré-charger TOUS les logos existants en UNE requête
        conn = db(); c = conn.cursor()
        c.execute("SELECT team, logo FROM team_logos")
        existing_logos = {row["team"]: row["logo"] for row in c.fetchall()}
        c.close(); conn.close()
        print(f"{len(existing_logos)} logos déjà en cache DB")

        # 2. Collecter les équipes à traiter (dédupliquées)
        teams_to_fetch = {}
        for m in all_matches:
            try:
                code = m.get("_code", "")
                force = code in ["MLS", "SAU", "JPN", "KOR", "ARG", "CHN"]
                for team in [m["homeTeam"], m["awayTeam"]]:
                    name = team.get("name") or team.get("shortName", "")
                    if not name:
                        continue
                    if name in existing_logos and existing_logos[name]:
                        continue  # déjà en cache
                    if name in teams_to_fetch:
                        continue  # déjà dans la file
                    teams_to_fetch[name] = (team, force)
            except (KeyError, TypeError):
                continue

        print(f"{len(teams_to_fetch)} équipes à résoudre via TheSportsDB")

        # 3. Résoudre en parallèle (10 concurrent max)
        logos = {name: logo for name, logo in existing_logos.items() if logo}
        if teams_to_fetch:
            semaphore = asyncio.Semaphore(10)
            async with httpx.AsyncClient(timeout=4) as shared_client:
                async def worker(name, team, force):
                    async with semaphore:
                        logo = await get_team_logo(
                            team, force_lookup=force,
                            client=shared_client,
                            existing=existing_logos,
                        )
                        return name, logo

                tasks = [
                    worker(name, team, force)
                    for name, (team, force) in teams_to_fetch.items()
                ]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for r in results:
                    if isinstance(r, tuple):
                        name, logo = r
                        if logo:
                            logos[name] = logo

        print(f"{len(logos)} logos récupérés au total")

        # === Insertion en base ===
        conn = db()
        c = conn.cursor()  # 👈 1. On crée le curseur ici
        inserted = 0
        for m in all_matches:
            try:
                code = m.get("_code", "")
                match_id = m["id"]
                league = COMPETITIONS.get(code, ZAFRONIX_LEAGUES.get(code, "Unknown"))
                if code in FC_LEAGUES:
                    league = FC_LEAGUE_DISPLAY_NAMES.get(code, code)  
                if code in GOAL_API_LEAGUES:
                    league = {
                        "ARG": "Liga Profesional Argentina", 
                        "CHN": "Chinese Super League",
                        "AFCON": "Africa Cup of Nations",              # 👈 AJOUTE
                        "AFCON_Q": "Africa Cup of Nations Qualification" # 👈 AJOUTE
                    }.get(code, code)                
                country = m.get("area", {}).get("name", "International")
                home = m["homeTeam"]["name"] or m["homeTeam"].get("shortName", "?")
                away = m["awayTeam"]["name"] or m["awayTeam"].get("shortName", "?")
                kickoff = m.get("utcDate")
                status = m.get("status", "SCHEDULED")
                home_goals = m.get("score", {}).get("fullTime", {}).get("home")
                away_goals = m.get("score", {}).get("fullTime", {}).get("away")
                ht_home = m.get("score", {}).get("halfTime", {}).get("home")
                ht_away = m.get("score", {}).get("halfTime", {}).get("away")

                home_xg, away_xg = calc_expected_goals_v2e(code, home, away)
                pred = predict_all_markets(home_xg, away_xg)
                ext = predict_extended_markets(
                    home_xg, away_xg,
                    pred["home_win"], pred["draw"], pred["away_win"]
                )

                # 👈 2. On utilise c.execute et la syntaxe PostgreSQL
                c.execute(
                    """
                    INSERT INTO matches
                    (id, league, country, home, away, home_logo, away_logo,
                     kickoff, status, home_goals, away_goals,
                     ht_home_goals, ht_away_goals,
                     home_win, draw, away_win, over_15, under_15, over_25, under_25,
                     over_35, under_35, over_45, under_45, btts_yes, btts_no,
                     first_half_goal, handicap_home_1, handicap_away_1,
                     dc_1x, dc_12, dc_x2, dnb_home, dnb_away,
                     over_05, under_05, btts_over_25, btts_under_35,
                     handicap_home_minus1, handicap_away_minus1,
                     handicap_home_plus1, handicap_away_plus1,
                     handicap_home_minus2, handicap_away_minus2,
                     first_half_over_15,
                     exact_scores, home_scores, away_scores,
                     home_xg, away_xg, total_xg, confidence, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        league = EXCLUDED.league, country = EXCLUDED.country,
                        home = EXCLUDED.home, away = EXCLUDED.away,
                        home_logo = EXCLUDED.home_logo, away_logo = EXCLUDED.away_logo,
                        kickoff = EXCLUDED.kickoff, status = EXCLUDED.status,
                        home_goals = EXCLUDED.home_goals, away_goals = EXCLUDED.away_goals,
                        ht_home_goals = COALESCE(EXCLUDED.ht_home_goals, matches.ht_home_goals),
                        ht_away_goals = COALESCE(EXCLUDED.ht_away_goals, matches.ht_away_goals),
                        home_win = EXCLUDED.home_win, draw = EXCLUDED.draw, away_win = EXCLUDED.away_win,
                        confidence = EXCLUDED.confidence, updated_at = EXCLUDED.updated_at
                    """,
                    (
                        match_id, league, country, home, away,
                        logos.get(home, ""), logos.get(away, ""),
                        kickoff, status, home_goals, away_goals,
                        ht_home, ht_away,
                        pred["home_win"], pred["draw"], pred["away_win"],
                        pred["over_15"], pred["under_15"],
                        pred["over_25"], pred["under_25"],
                        pred["over_35"], pred["under_35"],
                        pred["over_45"], pred["under_45"],
                        pred["btts_yes"], pred["btts_no"],
                        pred["first_half_goal"],
                        pred["handicap_home_1"], pred["handicap_away_1"],
                        ext["dc_1x"], ext["dc_12"], ext["dc_x2"],
                        ext["dnb_home"], ext["dnb_away"],
                        ext["over_05"], ext["under_05"],
                        ext["btts_over_25"], ext["btts_under_35"],
                        ext["handicap_home_minus1"], ext["handicap_away_minus1"],
                        ext["handicap_home_plus1"], ext["handicap_away_plus1"],
                        ext["handicap_home_minus2"], ext["handicap_away_minus2"],
                        ext["first_half_over_15"],
                        ext["exact_scores"], ext["home_scores"], ext["away_scores"],
                        pred["home_xg"], pred["away_xg"], pred["total_xg"],
                        pred["confidence"],
                        datetime.now().isoformat(),
                    ),
                )
                inserted += 1
            except Exception as e:
                print("Erreur match " + str(m.get("id")) + ": " + str(e))

        conn.commit()
        c.close()       # 👈 3. On ferme le curseur
        conn.close()    # 👈 4. On ferme la connexion
        print(str(inserted) + " matchs enregistres")
        mark_free_access()
        
 # ✅ Sync backward : mettre à jour les statuts des matchs des 3 derniers jours
        try:
            await sync_recent_days(days_back=3)
        except Exception as e:
            print(f"⚠️ sync_recent_days: {e}")
    finally:
        _PIPELINE_RUNNING = False
        print("=== Pipeline termine ===")

async def sync_recent_days(days_back: int = 3):
    """
    Re-fetch les N derniers jours pour mettre à jour statuts + scores.
    Couvre les 4 sources : FD, FC, Goal API, Zafronix.
    """
    today = date.today()
    date_from = (today - timedelta(days=days_back)).isoformat()
    date_to = today.isoformat()
    
    updated = 0
    total_fetched = 0
    
    print(f"=== Sync recent days : {date_from} → {date_to} ({days_back}j) ===")
    
    # ─── 1. FOOTBALL-DATA ───
    for code in COMPETITIONS:
        try:
            matches = await fetch_competition_matches(code, date_from, date_to)
            total_fetched += len(matches)
            for m in matches:
                status_raw = m.get("status", "SCHEDULED")
                home_goals = m.get("score", {}).get("fullTime", {}).get("home")
                away_goals = m.get("score", {}).get("fullTime", {}).get("away")
                ht_home = m.get("score", {}).get("halfTime", {}).get("home")
                ht_away = m.get("score", {}).get("halfTime", {}).get("away")
                
                if status_raw == "SCHEDULED" and home_goals is None:
                    continue  # rien à update
                
                conn = db(); c = conn.cursor()
                c.execute("""
                    UPDATE matches 
                    SET status = %s,
                        home_goals = COALESCE(%s, home_goals),
                        away_goals = COALESCE(%s, away_goals),
                        ht_home_goals = COALESCE(%s, ht_home_goals),
                        ht_away_goals = COALESCE(%s, ht_away_goals),
                        updated_at = %s
                    WHERE id = %s
                """, (status_raw, home_goals, away_goals, ht_home, ht_away,
                      datetime.now().isoformat(), m["id"]))
                if c.rowcount > 0:
                    updated += 1
                conn.commit(); c.close(); conn.close()
        except Exception as e:
            print(f"  FD sync {code}: {e}")
        await asyncio.sleep(7)  # quota FD

    # ─── 2. FOOTBALL-CHARTS via /results/ (matching triplet) ───
    for code, league_key in FC_LEAGUES.items():
        try:
            results = await fetch_fc_results_for_range(league_key, date_from, date_to)
            fc_updated = 0
            
            for m in results:
                home = m.get("homeTeam") or m.get("home_team") or "?"
                away = m.get("awayTeam") or m.get("away_team") or "?"
                if isinstance(home, dict): home = home.get("name", "?")
                if isinstance(away, dict): away = away.get("name", "?")
                
                kickoff = m.get("kickoff_utc") or m.get("date") or ""
                if not kickoff:
                    continue
                match_date = kickoff[:10]
                
                # Extraction score : string "1:2" ou dict
                hg = ag = None
                score_raw = m.get("score")
                if isinstance(score_raw, str) and ":" in score_raw:
                    parts = score_raw.split(":")
                    if parts[0].strip().isdigit() and parts[1].strip().isdigit():
                        hg = int(parts[0].strip())
                        ag = int(parts[1].strip())
                elif isinstance(score_raw, dict):
                    hg = score_raw.get("home")
                    ag = score_raw.get("away")
                
                if hg is None or ag is None:
                    continue
                
                # Extraction ht_goals (bonus backfill Chantier C)
                ht_h = ht_a = None
                ht_raw = m.get("ht_result")
                if isinstance(ht_raw, str) and ":" in ht_raw:
                    parts = ht_raw.split(":")
                    if parts[0].strip().isdigit() and parts[1].strip().isdigit():
                        ht_h = int(parts[0].strip())
                        ht_a = int(parts[1].strip())
                
                # ✅ Matching par triplet (slug FC inexistant dans /results/)
                conn = db(); c = conn.cursor()
                c.execute("""
                    UPDATE matches 
                    SET status = 'FINISHED',
                        home_goals = %s,
                        away_goals = %s,
                        ht_home_goals = COALESCE(%s, ht_home_goals),
                        ht_away_goals = COALESCE(%s, ht_away_goals),
                        updated_at = %s
                    WHERE SUBSTRING(kickoff, 1, 10) = %s
                      AND LOWER(TRIM(home)) = LOWER(TRIM(%s))
                      AND LOWER(TRIM(away)) = LOWER(TRIM(%s))
                      AND status IN ('SCHEDULED', 'TIMED', 'IN_PLAY', 'PAUSED')
                """, (hg, ag, ht_h, ht_a, datetime.now().isoformat(),
                      match_date, home, away))
                if c.rowcount > 0:
                    updated += 1
                    fc_updated += 1
                conn.commit(); c.close(); conn.close()
            
            if results:
                print(f"  FC sync {code}: {len(results)} results, {fc_updated} updated")
        except Exception as e:
            print(f"FC sync {code}: {e}")
        await asyncio.sleep(1)
    # ─── 3. GOAL API ───
    # ✅ FIX Goal API : vide le cache pour forcer le re-fetch
    try:
        conn = db(); c = conn.cursor()
        c.execute("DELETE FROM api_cache WHERE cache_key LIKE 'goal:fixtures:%'")
        deleted = c.rowcount
        conn.commit(); c.close(); conn.close()
        print(f"  Goal cache vidé : {deleted} entrées")
    except Exception as e:
        print(f"  ⚠️ Goal cache clear: {e}")
    for code, league_id in GOAL_API_LEAGUES.items():
        try:
            fixtures = await fetch_goal_api_fixtures(league_id, date_from, date_to)
            converted = convert_goal_api_to_internal(fixtures, code, code)
            total_fetched += len(converted)
            
            for m in converted:
                status_raw = m.get("status", "SCHEDULED")
                home_goals = m.get("score", {}).get("fullTime", {}).get("home")
                away_goals = m.get("score", {}).get("fullTime", {}).get("away")
                
                conn = db(); c = conn.cursor()
                c.execute("""
                    UPDATE matches 
                    SET status = %s,
                        home_goals = COALESCE(%s, home_goals),
                        away_goals = COALESCE(%s, away_goals),
                        updated_at = %s
                    WHERE id = %s
                """, (status_raw, home_goals, away_goals,
                      datetime.now().isoformat(), m["id"]))
                if c.rowcount > 0:
                    updated += 1
                conn.commit(); c.close(); conn.close()
        except Exception as e:
            print(f"  Goal API sync {code}: {e}")
        await asyncio.sleep(1)
    
    # ─── 4. ZAFRONIX (EL, UECL, MLS, UNL) ───
    if ZAFRONIX_API_KEY:
        season = today.year
        if today.month < 7:
            season -= 1
        
        zaf_sources = [
            (fetch_zafronix_europa_league, "EL", "Europa League"),
            (fetch_zafronix_conference_league, "UECL", "Conference League"),
            (fetch_zafronix_mls, "MLS", "Major League Soccer"),
            (fetch_zafronix_nations_league, "UNL", "UEFA Nations League"),
        ]
        
        for fetch_fn, code, name in zaf_sources:
            try:
                events = await fetch_fn(season, date_from, date_to)
                converted = convert_zafronix_to_internal(events, code, name)
                total_fetched += len(converted)
                
                for m in converted:
                    status_raw = m.get("status", "SCHEDULED")
                    home_goals = m.get("score", {}).get("fullTime", {}).get("home")
                    away_goals = m.get("score", {}).get("fullTime", {}).get("away")
                    
                    conn = db(); c = conn.cursor()
                    c.execute("""
                        UPDATE matches 
                        SET status = %s,
                            home_goals = COALESCE(%s, home_goals),
                            away_goals = COALESCE(%s, away_goals),
                            updated_at = %s
                        WHERE id = %s
                    """, (status_raw, home_goals, away_goals,
                          datetime.now().isoformat(), m["id"]))
                    if c.rowcount > 0:
                        updated += 1
                    conn.commit(); c.close(); conn.close()
            except Exception as e:
                print(f"  Zafronix sync {name}: {e}")
            await asyncio.sleep(1)
    
    print(f"=== Sync recent days terminée : {updated} matchs mis à jour / {total_fetched} fetched ===")




def mark_free_access():
    today = date.today().isoformat()
    conn = db()
    c = conn.cursor()
    c.execute("UPDATE matches SET free_access = 0 WHERE SUBSTRING(kickoff, 1, 10) = %s", (today,))
    c.execute(
        "UPDATE matches SET free_access = 1 WHERE id IN ("
        "SELECT id FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s "
        "AND confidence IS NOT NULL ORDER BY confidence DESC LIMIT %s)",
        (today, FREE_MATCHES_PER_DAY),
    )
    conn.commit()
    c.close()
    conn.close()
    print("Top " + str(FREE_MATCHES_PER_DAY) + " matchs marques comme gratuits")


async def fetch_top_teams(code: str, top_n: int):
    cached = _STANDINGS_CACHE.get(code)
    if cached:
        age = (datetime.now() - cached["timestamp"]).total_seconds()
        if age < 86400:
            return cached["top_teams"]

    url = BASE_URL + "/competitions/" + code + "/standings"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, headers=HEADERS)
            increment_count()
            if r.status_code != 200:
                print("Erreur standings " + code + " : " + str(r.status_code))
                return []
            data = r.json()
            standings = data.get("standings", [])
            for s in standings:
                if s.get("type") == "TOTAL":
                    table = s.get("table", [])
                    top_teams = []
                    for row in table[:top_n]:
                        team_name = row.get("team", {}).get("name", "")
                        if team_name:
                            top_teams.append(team_name)
                    _STANDINGS_CACHE[code] = {
                        "timestamp": datetime.now(),
                        "top_teams": top_teams,
                    }
                    print("Top " + str(top_n) + " " + code + " : " + str(top_teams))
                    return top_teams
    except Exception as e:
        print("Exception standings " + code + " : " + str(e))
    return []


async def fetch_team_stats(code: str, league_name: str):
    # 1. Vérification du cache (avec curseur)
    conn = db()
    c = conn.cursor()
    c.execute(
        "SELECT COUNT(*) as c, MAX(cached_at) as last FROM team_stats WHERE league=%s",
        (league_name,),
    )
    row = c.fetchone()
    c.close()
    conn.close()

    if row and row["c"] > 0 and row["last"]:
        try:
            age = (datetime.now() - datetime.fromisoformat(row["last"])).total_seconds()
            if age < 86400:
                print(f"Stats {league_name} en cache ({row['c']} equipes)")
                return
        except Exception:
            pass

    # 2. Appel API
    url = BASE_URL + "/competitions/" + code + "/standings"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(url, headers=HEADERS)
            increment_count()
            if r.status_code != 200:
                print(f"Erreur standings {code} : {r.status_code}")
                return
            data = r.json()
            standings = data.get("standings", [])
            for s in standings:
                if s.get("type") != "TOTAL":
                    continue
                
                table = s.get("table", [])
                conn = db()
                c = conn.cursor()
                now = datetime.now().isoformat()
                
                # 3. Insertion/Mise à jour dans la base
                for row_team in table:
                    team_name = row_team.get("team", {}).get("name", "")
                    if not team_name:
                        continue
                    
                    # La requête PostgreSQL avec ON CONFLICT pour remplacer INSERT OR REPLACE
                    c.execute("""
                        INSERT INTO team_stats
                        (team, league, matches_played, wins, draws, losses,
                         goals_for, goals_against, goals_for_home, goals_against_home,
                         goals_for_away, goals_against_away, points, form, cached_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (team, league) DO UPDATE SET
                            matches_played = EXCLUDED.matches_played,
                            wins = EXCLUDED.wins,
                            draws = EXCLUDED.draws,
                            losses = EXCLUDED.losses,
                            goals_for = EXCLUDED.goals_for,
                            goals_against = EXCLUDED.goals_against,
                            goals_for_home = EXCLUDED.goals_for_home,
                            goals_against_home = EXCLUDED.goals_against_home,
                            goals_for_away = EXCLUDED.goals_for_away,
                            goals_against_away = EXCLUDED.goals_against_away,
                            points = EXCLUDED.points,
                            form = EXCLUDED.form,
                            cached_at = EXCLUDED.cached_at
                    """, (
                        team_name, league_name,
                        row_team.get("playedGames", 0),
                        row_team.get("won", 0),
                        row_team.get("draw", 0),
                        row_team.get("lost", 0),
                        row_team.get("goalsFor", 0),
                        row_team.get("goalsAgainst", 0),
                        row_team.get("goalsFor", 0) // 2,
                        row_team.get("goalsAgainst", 0) // 2,
                        row_team.get("goalsFor", 0) - row_team.get("goalsFor", 0) // 2,
                        row_team.get("goalsAgainst", 0) - row_team.get("goalsAgainst", 0) // 2,
                        row_team.get("points", 0),
                        row_team.get("form", "") or "",
                        now,
                    ))
                
                conn.commit()
                c.close()
                conn.close()
                print(f"Stats {league_name} : {len(table)} equipes mises a jour")
                return
    except Exception as e:
        print(f"Exception standings {code} : {e}")

# ===== EVALUATION DES PICKS =====

def _evaluate_pick(pick, match):
    market = pick.get("market", "")
    status = match.get("status", "")
    hg = match.get("home_goals")
    ag = match.get("away_goals")
    ht_hg = match.get("ht_home_goals")
    ht_ag = match.get("ht_away_goals")

    if status in ["SCHEDULED", "TIMED"]:
        return {"result": "pending", "reason": "Match pas encore commence", "current_score": None}
    if status in ["IN_PLAY", "PAUSED"]:
        score_txt = str(hg) + "-" + str(ag) if hg is not None and ag is not None else "0-0"
        return {"result": "pending", "reason": "En cours " + score_txt, "current_score": score_txt}
    if status != "FINISHED":
        return {"result": "pending", "reason": "Statut inconnu", "current_score": None}
    if hg is None or ag is None:
        return {"result": "pending", "reason": "Score indisponible", "current_score": None}

    total = hg + ag
    won = False
    reason = ""

    if market == "1":
        won = hg > ag
        reason = str(hg) + "-" + str(ag) + (" victoire dom." if won else " defaite dom.")
    elif market == "X":
        won = hg == ag
        reason = "Score " + str(hg) + "-" + str(ag) + (" nul" if won else " pas nul")
    elif market == "2":
        won = hg < ag
        reason = str(hg) + "-" + str(ag) + (" victoire ext." if won else " defaite ext.")
    elif market == "+0.5":
        won = total > 0
        reason = str(total) + " but(s) au total"
    elif market == "+1.5":
        won = total > 1
        reason = str(total) + " but(s) au total (min 2)"
    elif market == "+2.5":
        won = total > 2
        reason = str(total) + " but(s) au total (min 3)"
    elif market == "+3.5":
        won = total > 3
        reason = str(total) + " but(s) au total (min 4)"
    elif market == "-2.5":
        won = total < 3
        reason = str(total) + " but(s) au total (max 2)"
    elif market == "-3.5":
        won = total < 4
        reason = str(total) + " but(s) au total (max 3)"
    elif market == "-4.5":
        won = total < 5
        reason = str(total) + " but(s) au total (max 4)"
    elif market == "BTTS":
        won = hg > 0 and ag > 0
        reason = "Score " + str(hg) + "-" + str(ag) + (" les 2 marquent" if won else " pas les 2")
    elif market == "1MT":
        if ht_hg is None or ht_ag is None:
            return {"result": "pending", "reason": "Mi-temps indisponible", "current_score": str(hg) + "-" + str(ag)}
        won = (ht_hg + ht_ag) > 0
        reason = "Mi-temps " + str(ht_hg) + "-" + str(ht_ag) + (" but oui" if won else " 0-0")
    elif market == "+1.5 1MT":
        if ht_hg is None or ht_ag is None:
            return {"result": "pending", "reason": "Mi-temps indisponible", "current_score": str(hg) + "-" + str(ag)}
        won = (ht_hg + ht_ag) > 1
        reason = "Mi-temps " + str(ht_hg) + "-" + str(ht_ag) + " (" + str(ht_hg + ht_ag) + " buts)"
    elif market == "1X":
        won = hg >= ag
        reason = "Score " + str(hg) + "-" + str(ag) + (" dom. ou nul" if won else " defaite dom.")
    elif market == "12":
        won = hg != ag
        reason = "Score " + str(hg) + "-" + str(ag) + (" pas nul" if won else " match nul")
    elif market == "X2":
        won = hg <= ag
        reason = "Score " + str(hg) + "-" + str(ag) + (" ext. ou nul" if won else " victoire dom.")
    elif market == "DNB D":
        won = hg > ag
        reason = "Score " + str(hg) + "-" + str(ag)
    elif market == "DNB E":
        won = hg < ag
        reason = "Score " + str(hg) + "-" + str(ag)
    elif market == "H-1 D":
        won = hg - ag >= 2
        reason = "Ecart " + str(hg - ag) + " (min 2)"
    elif market == "H-1 E":
        won = ag - hg >= 2
        reason = "Ecart " + str(ag - hg) + " (min 2)"
    elif market == "H-2 D":
        won = hg - ag >= 3
        reason = "Ecart " + str(hg - ag) + " (min 3)"
    elif market == "H-2 E":
        won = ag - hg >= 3
        reason = "Ecart " + str(ag - hg) + " (min 3)"
    elif market == "H+1 D":
        won = hg - ag >= -1
        reason = "Ecart " + str(hg - ag) + " (min -1)"
    elif market == "H+1 E":
        won = ag - hg >= -1
        reason = "Ecart " + str(ag - hg) + " (min -1)"
    elif market == "Dom. marque":
        won = hg > 0
        reason = "Dom. " + str(hg) + " but(s)"
    elif market == "Ext. marque":
        won = ag > 0
        reason = "Ext. " + str(ag) + " but(s)"
    else:
        return {"result": "pending", "reason": "Marche non evaluable", "current_score": str(hg) + "-" + str(ag)}

    return {
        "result": "won" if won else "lost",
        "reason": reason,
        "current_score": str(hg) + "-" + str(ag),
    }


# ===== TICKETS HELPERS =====

_MARKET_GROUP = {
    "1": "home", "DNB D": "home", "H-1 D": "home", "H+1 D": "home",
    "Dom. marque": "home",
    "X": "draw",
    "1X": "no_away", "X2": "no_home", "12": "no_draw",
    "2": "away", "DNB E": "away", "H-1 E": "away", "H+1 E": "away",
    "Ext. marque": "away",
    "+0.5": "over", "+1.5": "over", "+2.5": "over", "+3.5": "over",
    "-2.5": "under", "-3.5": "under", "-4.5": "under",
    "BTTS": "btts", "BTTS+2.5": "btts", "BTTS-3.5": "btts",
    "1MT": "first_half",
    "WIN_MT_D": "home",
    "WIN_MT_E": "away",}


def _calc_total_cote(picks):
    c = 1.0
    for p in picks:
        c *= p["cote"]
    return round(c, 2)
    
def _team_wins_at_least_one_half(home_xg: float, away_xg: float, max_goals: int = 10):
    """
    Calcule P(équipe domicile gagne au moins une MT) et P(équipe extérieur gagne au moins une MT).
    Suppose que les buts sont indépendants entre MT1 (45%) et MT2 (55%).
    """
    h1 = home_xg * 0.45
    a1 = away_xg * 0.45
    h2 = home_xg * 0.55
    a2 = away_xg * 0.55

    def prob_team_wins(xg_team: float, xg_opp: float) -> float:
        """P(team marque strictement plus que opp sur une MT)."""
        p = 0.0
        for h in range(max_goals + 1):
            for a in range(max_goals + 1):
                if h > a:
                    p += poisson_prob(h, xg_team) * poisson_prob(a, xg_opp)
        return p

    # P(gagne MT1) et P(gagne MT2)
    p_home_h1 = prob_team_wins(h1, a1)
    p_home_h2 = prob_team_wins(h2, a2)
    p_away_h1 = prob_team_wins(a1, h1)
    p_away_h2 = prob_team_wins(a2, h2)

    # P(gagne au moins une MT) = 1 - P(ne gagne aucune MT)
    p_home = 1 - (1 - p_home_h1) * (1 - p_home_h2)
    p_away = 1 - (1 - p_away_h1) * (1 - p_away_h2)

    return round(p_home, 3), round(p_away, 3)

# Cache mémoire pour la forme (évite de recalculer pour la même équipe)
_FORM_CACHE = {}
_H2H_CACHE = {}

def _get_team_form(team_name: str, before_kickoff: str) -> str:
    """Récupère la forme d'une équipe, avec cache mémoire (24h)."""
    key = (team_name, before_kickoff[:10])  # clé = équipe + jour du match
    
    if key in _FORM_CACHE:
        return _FORM_CACHE[key]
    
    try:
        stats = compute_stats_from_history(team_name, before_date=before_kickoff)
        form = stats["form"] if stats else ""
    except Exception:
        form = ""
    
    _FORM_CACHE[key] = form
    return form



def _get_h2h(team_a: str, team_b: str, before_kickoff: str, limit: int = 5) -> dict:
    """Retourne stats H2H complètes : résultats + stats de buts."""
    key = (tuple(sorted([team_a, team_b])), before_kickoff[:10])
    if key in _H2H_CACHE:
        return _H2H_CACHE[key]
    
    try:
        conn = db(); c = conn.cursor()
        c.execute("""
            SELECT home, away, home_goals, away_goals
            FROM matches
            WHERE ((home = %s AND away = %s) OR (home = %s AND away = %s))
              AND status = 'FINISHED' AND home_goals IS NOT NULL
              AND kickoff < %s
            ORDER BY kickoff DESC LIMIT %s
        """, (team_a, team_b, team_b, team_a, before_kickoff, limit))
        rows = c.fetchall(); c.close(); conn.close()
    except Exception:
        rows = []
    
    if not rows:
        result = {"a_wins": 0, "draws": 0, "b_wins": 0, "total": 0,
                  "avg_total_goals": 0, "avg_home_goals": 0, "avg_away_goals": 0,
                  "btts_rate": 0, "over25_rate": 0, "under35_rate": 0}
        _H2H_CACHE[key] = result
        return result
    
    total = len(rows)
    a_wins = draws = b_wins = 0
    total_goals = 0
    a_goals_as_home = 0  # buts de team_a quand il joue à domicile
    b_goals_as_away = 0  # buts de team_b quand il joue à l'extérieur
    btts_c = over25_c = under35_c = 0
    
    for r in rows:
        hg, ag = r["home_goals"], r["away_goals"]
        total_goals += hg + ag
        if hg > 0 and ag > 0: btts_c += 1
        if hg + ag > 2.5: over25_c += 1
        if hg + ag < 3.5: under35_c += 1
        
        if r["home"] == team_a:
            if hg > ag: a_wins += 1
            elif hg == ag: draws += 1
            else: b_wins += 1
            a_goals_as_home += hg
            b_goals_as_away += ag
        else:
            if ag > hg: a_wins += 1
            elif ag == hg: draws += 1
            else: b_wins += 1
            a_goals_as_home += ag   # ✅ team_a (à l'extérieur) = ag
            b_goals_as_away += hg   # ✅ team_b (à domicile) = hg
            
    result = {
        "a_wins": a_wins, "draws": draws, "b_wins": b_wins, "total": total,
        "avg_total_goals": total_goals / total,
        "avg_home_goals": a_goals_as_home / total,  # buts de team_a
        "avg_away_goals": b_goals_as_away / total,  # buts de team_b
        "btts_rate": btts_c / total,
        "over25_rate": over25_c / total,
        "under35_rate": under35_c / total,
    }
    _H2H_CACHE[key] = result
    return result

def _h2h_bonus(h2h, is_home, market):
    """
    Bonus H2H — DÉSACTIVÉ.
    Le signal H2H est désormais intégré dans calc_expected_goals_v2e (blend 30% H2H + 70% xG).
    Conservée comme no-op pour compatibilité avec les appels existants dans _all_picks_for_match.
    """
    return 0

def _all_picks_for_match(m):
    """Un pick par marché, filtres assouplis + garde-fou anti-faux-safes."""

    # ✅ 1. Fonction de cohérence contexte — définie AVANT utilisation
    def _is_pick_consistent_with_context(label, m):
        """Vérifie que le pick n'est pas en contradiction avec le contexte."""
        total_xg = m.get("total_xg") or 0
        home_xg = m.get("home_xg") or 0
        away_xg = m.get("away_xg") or 0

        # Over 2.5 sur match ultra-défensif
        if label == "+2.5" and total_xg < 2.3:
            return False

        # Under 3.5 sur match ultra-offensif
        if label == "-3.5" and total_xg > 3.5:
            return False

        # BTTS sur match où une équipe ne marque pas
        if label == "BTTS":
            if home_xg < 0.8 or away_xg < 0.8:
                return False

        # 1MT sur match trop défensif en 1ère MT
        if label == "1MT":
            first_half_xg = (home_xg * 0.45) + (away_xg * 0.45)
            if first_half_xg < 1.2:
                return False

        # 1X sur match où l'équipe domicile est trop faible
        if label == "1X" and (m.get("home_win") or 0) < 0.35:
            return False

        # X2 sur match où l'équipe extérieur est trop faible
        if label == "X2" and (m.get("away_win") or 0) < 0.35:
            return False

        # WIN_MT : seulement si le match est modérément offensif
        if label in ("WIN_MT_D", "WIN_MT_E"):
            # L'équipe doit avoir un xG décent (>= 1.0) pour gagner une MT
            if label == "WIN_MT_D" and (m.get("home_xg") or 0) < 1.0:
                return False
            if label == "WIN_MT_E" and (m.get("away_xg") or 0) < 1.0:
                return False

        return True

    # ✅ 2. Liste des marchés de base
    markets = [
        ("1", m.get("home_win"), m["home"]),
        ("X", m.get("draw"), "Match nul"),
        ("2", m.get("away_win"), m["away"]),
        ("+0.5", m.get("over_05"), "Over 0.5 but"),
        ("+1.5", m.get("over_15"), "+1.5 buts"),
        ("+2.5", m.get("over_25"), "+2.5 buts"),
        ("+3.5", m.get("over_35"), "+3.5 buts"),
        ("-2.5", m.get("under_25"), "-2.5 buts"),
        ("-3.5", m.get("under_35"), "-3.5 buts"),
        ("-4.5", m.get("under_45"), "-4.5 buts"),
        ("BTTS", m.get("btts_yes"), "Les 2 equipes marquent"),
        ("1MT", m.get("first_half_goal"), "But en 1ere MT"),
        ("1X", m.get("dc_1x"), "Double Chance 1X"),
        ("12", m.get("dc_12"), "Double Chance 12"),
        ("X2", m.get("dc_x2"), "Double Chance X2"),
        ("DNB D", m.get("dnb_home"), "Draw No Bet Domicile"),
        ("DNB E", m.get("dnb_away"), "Draw No Bet Exterieur"),
        ("BTTS+2.5", m.get("btts_over_25"), "BTTS & Over 2.5"),
        ("BTTS-3.5", m.get("btts_under_35"), "BTTS & Under 3.5"),
        ("H-1 D", m.get("handicap_home_minus1"), "Handicap -1 Domicile"),
        ("H-1 E", m.get("handicap_away_minus1"), "Handicap -1 Exterieur"),
        ("H+1 D", m.get("handicap_home_plus1"), "Handicap +1 Domicile"),
        ("H+1 E", m.get("handicap_away_plus1"), "Handicap +1 Exterieur"),
        ("Dom. marque", m.get("home_scores"), "Domicile marque"),
        ("Ext. marque", m.get("away_scores"), "Exterieur marque"),
    ]

    # ✅ 3. Ajout des marchés WIN_MT
    home_xg_val = m.get("home_xg") or 0
    away_xg_val = m.get("away_xg") or 0
    if home_xg_val > 0 and away_xg_val > 0:
        p_home_mt, p_away_mt = _team_wins_at_least_one_half(home_xg_val, away_xg_val)
        markets.append(("WIN_MT_D", p_home_mt, f"{m['home']} gagne au moins une MT"))
        markets.append(("WIN_MT_E", p_away_mt, f"{m['away']} gagne au moins une MT"))

    form_home = _get_team_form(m["home"], m["kickoff"])
    form_away = _get_team_form(m["away"], m["kickoff"])
    h2h = _get_h2h(m["home"], m["away"], m["kickoff"], limit=5)

    # ✅ 4. _form_bonus défini AVANT la boucle principale
    def _form_bonus(form_str, is_home_pick, market):
        if not form_str:
            return 0
        wins = form_str.upper().count('W')
        losses = form_str.upper().count('L')

        if is_home_pick is True:
            if market in ("1", "DNB D", "WIN_MT_D", "Dom. marque"):
                return 0.03 if wins >= 3 else (-0.05 if losses >= 3 else 0)
            if market in ("H-1 D", "H+1 D"):
                return 0.02 if wins >= 3 else (-0.03 if losses >= 3 else 0)

        if is_home_pick is False:
            if market in ("2", "DNB E", "WIN_MT_E", "Ext. marque"):
                return 0.03 if wins >= 3 else (-0.05 if losses >= 3 else 0)
            if market in ("H-1 E", "H+1 E"):
                return 0.02 if wins >= 3 else (-0.03 if losses >= 3 else 0)

        if market in ("BTTS", "+1.5", "+2.5", "1MT"):
            return 0.015 if wins >= 3 else 0
        return 0

    picks = []
    HOME_LABELS = {"1", "DNB D", "WIN_MT_D", "Dom. marque", "H-1 D", "H+1 D"}
    AWAY_LABELS = {"2", "DNB E", "WIN_MT_E", "Ext. marque", "H-1 E", "H+1 E"}

    total_xg_val = m.get("total_xg") or 0
    home_scores_val = m.get("home_scores") or 0
    away_scores_val = m.get("away_scores") or 0
    btts_val = m.get("btts_yes") or 0

    is_offensive = (
        total_xg_val >= 3.0
        or (home_scores_val >= 0.75 and away_scores_val >= 0.75 and btts_val >= 0.55)
    )
    is_defensive = (
        total_xg_val <= 2.3
        and home_scores_val <= 0.70
        and away_scores_val <= 0.70
    )

    # ✅ 5. UNE SEULE boucle qui fait tout
    # ✅ FIX N+1 : précharge TOUTES les cotes du match en 1 requête
    bookmaker_odds_for_match = _get_all_bookmaker_odds_for_match(m["id"])
    
    for label, prob, desc in markets:
        if prob is None:
            continue
        ...
        # ✅ FIX : cote bookmaker depuis le dict (0 requête DB par marché)
        # ✅ Cote bookmaker si dispo (matchs futurs + matchs couverts)
        cote_bookmaker = bookmaker_odds_for_match.get(label)
        if cote_bookmaker is None and label in ("1X", "12", "X2"):
            cote_bookmaker = _derive_dc_odd(bookmaker_odds_for_match, label)        
        # ✅ Dérive BTTS+2.5 / BTTS-3.5 depuis BTTS + totals (Config B)
        if cote_bookmaker is None and label in ("BTTS+2.5", "BTTS-3.5"):
            cote_bookmaker = _derive_btts_composite(bookmaker_odds_for_match, label)
        
        if cote_bookmaker and 1.01 <= cote_bookmaker <= 10.0:
            cote = cote_bookmaker
        else:
            # ✅ Distinction passé/futur pour préserver la calibration
            match_date = (m.get("kickoff") or "")[:10]
            today_str = date.today().isoformat()
            if match_date >= today_str:
                # Match futur → fallback marge 5% (cote réaliste)
                cote = proba_to_bookmaker_odd(prob, margin=0.05)
            else:
                # Match passé (backtest) → cote brute 1/proba (calibration préservée)
                cote = 1.0 / prob
        
        if cote < 1.01 or cote > 10.0:
            continue
        
        if cote < 1.01 or cote > 10.0:
            continue
        if cote < 1.01 or cote > 5.00:
            continue

        # ✅ FIX : value_pct seulement si vraie cote bookmaker
        # (sinon ça n'a pas de sens : la cote fallback contient déjà la marge)
        if cote_bookmaker and cote_bookmaker > 0:
            proba_implicite_bm = 1.0 / cote_bookmaker
            value_pct = round((prob - proba_implicite_bm) * 100, 1)
        else:
            value_pct = None

        # ✅ Filtre de cohérence contexte — maintenant au bon endroit
        if not _is_pick_consistent_with_context(label, m):
            continue

        # Classification home/away/neutre
        if label in HOME_LABELS:
            is_home, form_str = True, form_home
        elif label in AWAY_LABELS:
            is_home, form_str = False, form_away
        else:
            is_home, form_str = None, (form_home + form_away)

        # Bonus/malus
        form_bonus = _form_bonus(form_str, is_home, label)
        h2h_b = _h2h_bonus(h2h, is_home, label)

        profile_bonus = 0
        if is_offensive:
            if label in ("BTTS", "BTTS+2.5"):
                profile_bonus = +0.06
            elif label in ("+2.5", "+3.5"):
                profile_bonus = +0.04
            elif label in ("-2.5", "-3.5", "-4.5"):
                profile_bonus = -0.10
        elif is_defensive:
            if label == "-3.5":
                profile_bonus = +0.02
            elif label == "-2.5":
                profile_bonus = +0.04
            elif label in ("+2.5", "+3.5"):
                profile_bonus = -0.05
            elif label in ("BTTS", "BTTS+2.5"):
                profile_bonus = -0.04

        btts_boost = 0
        if label == "BTTS":
            if home_scores_val >= 0.80 and away_scores_val >= 0.80:
                btts_boost = 0.05

        prob_for_tri = min(0.99, prob + form_bonus + h2h_b + btts_boost + profile_bonus)

        picks.append({
            "match_id": m["id"], "home": m["home"], "away": m["away"],
            "league": m["league"], "kickoff": m["kickoff"],
            "home_logo": m["home_logo"], "away_logo": m["away_logo"],
            "market": label, "description": desc,
            "proba": round(prob, 4),
            "proba_tri": round(prob_for_tri, 4),
            "cote": round(cote, 2),
            "cote_bookmaker": round(cote_bookmaker, 2) if cote_bookmaker else None,  # ✅ nouvelle clé
            "value_pct": value_pct,                                                  # ✅ nouvelle clé
            "group": _MARKET_GROUP.get(label, "other"),
            "confidence": m.get("confidence") or 0.5,
            "is_fallback": m.get("is_fallback", 0),
        })
    return picks

def _build_ticket_optimized(pool, target_cote, min_n, max_n,
                             min_proba=0.50, max_per_market=2,
                             max_per_group=3, max_per_league=None,
                             min_cote=None, max_cote=None,
                             max_fallbacks=0):
    if not pool:
        return []

    filtered = [p for p in pool if p["proba"] >= min_proba]

    # Si max_fallbacks == 0 → exclusion stricte (comportement actuel conservé)
    if max_fallbacks == 0:
        filtered = [p for p in filtered if p.get("is_fallback", 0) == 0]

    if len(filtered) < min_n:
        return []

    best_combo = None
    best_diff = float('inf')

    for n in range(min_n, min(max_n, len(filtered)) + 1):
        ideal_per_pick = target_cote ** (1.0 / n)

        candidates = sorted(
            filtered,
            key=lambda p: (
                p.get("is_fallback", 0),
                p.get("league") != "Champions League",
                abs(p["cote"] - ideal_per_pick),
                -p.get("proba_tri", p.get("proba", 0)),
            )
        )

        combo = []
        used_matches = set()
        market_count = {}
        group_count = {}
        league_count = {}
        for p in candidates:
            if len(combo) >= n:
                break
            if p["match_id"] in used_matches:
                continue
            mk = p["market"]
            if market_count.get(mk, 0) >= max_per_market:
                continue
            gr = p.get("group", "other")
            if group_count.get(gr, 0) >= max_per_group:
                continue
            lg = p.get("league", "?")
            if max_per_league and league_count.get(lg, 0) >= max_per_league:
                continue
            combo.append(p)
            used_matches.add(p["match_id"])
            market_count[mk] = market_count.get(mk, 0) + 1
            group_count[gr] = group_count.get(gr, 0) + 1
            league_count[lg] = league_count.get(lg, 0) + 1

        if len(combo) < min_n:
            continue

        # ✅ FIX : rejeter le combo s'il contient trop de fallbacks
        n_fb = sum(1 for p in combo if p.get("is_fallback", 0) == 1)
        if n_fb > max_fallbacks:
            continue

        cote = _calc_total_cote(combo)
        if max_cote is not None and cote > max_cote:
            continue
        if min_cote is not None and cote < min_cote:
            continue
        diff = abs(cote - target_cote)
        joint = 1.0
        for p in combo:
            joint *= p["proba"]
        score = diff
        if joint < 1.0 / (target_cote * 10):
            score += 1000
        if score < best_diff:
            best_diff = score
            best_combo = combo
    return best_combo or []
                                 
# ===== TICKET SAFE OPTIMISÉ (max joint prob) =====

_SAFE_MARKETS = {
    # Marchés des buts (over + BTTS)
    "+1.5", "+2.5", "-3.5",
    "BTTS",
   # "Dom. marque", "Ext. marque",
    # But en 1ère mi-temps
    "1MT",
    # Doubles chances
    "1X", "12", "X2",
}

def _effective_proba(p):
    """Proba effective pour le tri. Pénalise les fallbacks de 20%."""
    proba = p.get("proba", 0)
    if p.get("is_fallback", 0) == 1:
        proba *= 0.80
    return proba
    
def _build_safe_ticket(all_picks, min_cote=1.50, max_cote=1.60,
                       min_pick_cote=1.10, max_pick_cote=1.80,
                       min_proba_levels=None):
    """
    Safe ticket : maximise la joint_prob sur une fenêtre donnée.
    Pénalise les fallbacks de 20%.
    """
    from itertools import combinations

    if min_proba_levels is None:
        min_proba_levels = [0.72, 0.68, 0.65, 0.62]

    def _eff(p):
        # ✅ FIX : utilise proba (vraie), pas proba_tri
        proba = p.get("proba", 0)
        if p.get("is_fallback", 0) == 1:
            proba *= 0.80
        return proba
    candidates = []
    for min_proba_safe in min_proba_levels:
        temp = [
            p for p in all_picks
            if p["market"] in _SAFE_MARKETS
            and _eff(p) >= min_proba_safe
            and min_pick_cote <= p["cote"] <= max_pick_cote
        ]
        for p in all_picks:
            if (p["market"] in ("1", "2")
                and _eff(p) >= min_proba_safe + 0.06
                and min_pick_cote <= p["cote"] <= max_pick_cote):
                temp.append(p)
        if len(temp) >= 2:
            candidates = temp
            break
        if len(temp) > len(candidates):
            candidates = temp

    if len(candidates) < 1:
        return []

    by_match = {}
    for p in candidates:
        mid = p["match_id"]
        if mid not in by_match or _eff(p) > _eff(by_match[mid]):
            by_match[mid] = p
    candidates = list(by_match.values())

    if len(candidates) < 1:
        return []

    candidates.sort(key=lambda p: -_eff(p))
    candidates = candidates[:25]

    best_combo = None
    best_joint = 0.0

    for n in [3, 2]:
        if n > len(candidates):
            continue
        for combo in combinations(candidates, n):
            total = _calc_total_cote(list(combo))
            if not (min_cote <= total <= max_cote):
                continue
            groups = {}
            ok = True
            for p in combo:
                gr = p.get("group", "other")
                groups[gr] = groups.get(gr, 0) + 1
                if groups[gr] > 2:
                    ok = False
                    break
            if not ok:
                continue
            joint = 1.0
            for p in combo:
                joint *= p["proba"]
            if joint > best_joint:
                best_joint = joint
                best_combo = list(combo)

    return best_combo or []


def _build_safe_ticket_cascade(all_picks):
    """
    Safe en cascade : garantit un ticket chaque jour.
    Cibles : 1.50-1.60 (premium) → 1.35-1.75 (minimal)
    """
    levels = [
        # (min_cote, max_cote, min_pick_cote, max_pick_cote, proba_levels)
        (1.50, 1.60, 1.20, 1.80, [0.72, 0.68, 0.65, 0.62]),  # Niveau 1 : premium
        (1.45, 1.65, 1.18, 1.85, [0.68, 0.64, 0.60, 0.56]),  # Niveau 2 : standard
        (1.40, 1.70, 1.15, 1.90, [0.62, 0.58, 0.54, 0.50]),  # Niveau 3 : light
        (1.35, 1.80, 1.12, 1.95, [0.58, 0.54, 0.50, 0.46]),  # Niveau 4 : minimal
    ]
    
    for idx, (min_cote, max_cote, min_pick_cote, max_pick_cote, proba_levels) in enumerate(levels):
        picks = _build_safe_ticket(
            all_picks,
            min_cote=min_cote,
            max_cote=max_cote,
            min_pick_cote=min_pick_cote,
            max_pick_cote=max_pick_cote,
            min_proba_levels=proba_levels,
        )
        if picks and len(picks) >= 2:
            print(f"Safe niveau {idx+1} : {len(picks)} picks, cote {_calc_total_cote(picks)}")
            return picks
    
    # Fallback ultime : 1 seul pick avec la meilleure proba
        # Fallback ultime : 2 picks les plus probables (jamais 1 seul)
    if all_picks:
        safe_market_picks = [p for p in all_picks if p["market"] in _SAFE_MARKETS]
        if len(safe_market_picks) < 2:
            return []
        sorted_picks = sorted(safe_market_picks, key=lambda p: -_effective_proba(p))
        # 1 pick par match
        selected = []
        used = set()
        for p in sorted_picks:
            if p["match_id"] in used:
                continue
            selected.append(p)
            used.add(p["match_id"])
            if len(selected) >= 2:
                break
        if len(selected) >= 2:
            print(f"Safe fallback : 2 picks, cote {_calc_total_cote(selected)}")
            return selected
    return []
    

def _summarize_ticket(picks):
    if not picks:
        return {
            "total_cote": 1.0,
            "count": 0,
            "joint_prob": 0.0,
            "joint_prob_pct": 0.0,
            "fallback_count": 0,
            "has_fallback": False,
            "picks": [],
        }
    
    total_cote = _calc_total_cote(picks)
    
    joint = 1.0
    for p in picks:
        joint *= p["proba"]
    
    fallback_count = sum(1 for p in picks if p.get("is_fallback", 0) == 1)
    
    return {
        "total_cote": total_cote,
        "count": len(picks),
        "joint_prob": round(joint, 6),
        "joint_prob_pct": round(joint * 100, 2),
        "fallback_count": fallback_count,
        "has_fallback": fallback_count > 0,
        "picks": picks,
    }

def _build_ml_with_cascade(ml_pool):
    """
    ML en cascade : essaie 3 niveaux de plus en plus permissifs.
    - Niveau 1 : 0.60/0 fallback (durci, préféré)
    - Niveau 2 : 0.55/1 fallback (standard)
    - Niveau 3 : 0.50/1 fallback (light, dernier recours)
    """
    levels = [
        # (target, min_cote, max_cote, min_proba, min_n, max_n, max_fb)
        (4.25, 3.0, 5.5, 0.60, 3, 5, 0),   # premium (durci actuel)
        (4.00, 3.0, 6.0, 0.55, 2, 4, 1),   # standard (fallback 1)
        (3.50, 2.5, 6.5, 0.50, 2, 4, 1),   # light
    ]
    for target, min_c, max_c, min_p, min_n, max_n, max_fb in levels:
        picks = _build_ticket_optimized(
            ml_pool,
            target_cote=target, min_n=min_n, max_n=max_n,
            min_proba=min_p,
            max_per_market=2, max_per_group=3, max_per_league=3,
            min_cote=min_c, max_cote=max_c,
            max_fallbacks=max_fb,
        )
        if picks and len(picks) >= min_n:
            return picks
    return []

def _build_risky_with_cascade(risky_pool):
    """
    Risky en cascade : durci au niveau 1, plus permissif si nécessaire.
    - Niveau 1 : target 6.0 / min 0.55 (durci)
    - Niveau 2 : target 5.0 / min 0.50 (standard)
    - Niveau 3 : target 4.0 / min 0.45 (light)
    """
    risky_distinct = len(set(p["match_id"] for p in risky_pool))
    if risky_distinct < 3:
        return []
    effective_min_n = min(3, risky_distinct)

    levels = [
        # (target, min_cote, max_cote, min_proba, min_n, max_n, max_fb)
        (6.0, 3.5, 8.0, 0.55, effective_min_n, 4, 2),   # premium (durci)
        (5.0, 3.0, 9.0, 0.50, effective_min_n, 5, 2),   # standard
        (4.0, 2.5, 10.0, 0.45, effective_min_n, 6, 2),  # light
    ]
    for target, min_c, max_c, min_p, min_n, max_n, max_fb in levels:
        picks = _build_ticket_optimized(
            risky_pool,
            target_cote=target, min_n=min_n, max_n=max_n,
            min_proba=min_p,
            max_per_market=2, max_per_group=3, max_per_league=3,
            min_cote=min_c, max_cote=max_c,
            max_fallbacks=max_fb,
        )
        if picks and len(picks) >= min_n:
            return picks
    return []

def _build_risky_btts(risky_pool):
    """Risky BTTS : cible 2-3, max 3 picks, marchés BTTS/BTTS+2.5/BTTS-3.5."""
    if len(risky_pool) < 2:
        return []
    effective_min_n = min(2, len(risky_pool))
    
    levels = [
        # (target, min_cote, max_cote, min_proba, min_n, max_n, max_fb)
        (2.8, 2.4, 3.2, 0.60, effective_min_n, 3, 0),   # premium
        (2.5, 2.0, 3.5, 0.55, effective_min_n, 3, 1),   # standard
        (2.2, 1.8, 4.0, 0.50, effective_min_n, 3, 1),   # light
    ]
    for target, min_c, max_c, min_p, min_n, max_n, max_fb in levels:
        picks = _build_ticket_optimized(
            risky_pool,
            target_cote=target, min_n=min_n, max_n=max_n,
            min_proba=min_p,
            max_per_market=3,   # 3 picks BTTS/BTTS+2.5/BTTS-3.5 max
            max_per_group=3,    # tous dans groupe "btts"
            max_per_league=2,   # force ≥ 2 ligues différentes
            min_cote=min_c, max_cote=max_c,
            max_fallbacks=max_fb,
        )
        if picks and len(picks) >= min_n:
            return picks
    return []
    
def _build_all_tickets(all_picks, all_picks_raw=None):
    """
    Construit les 4 tickets (Safe, MS, ML, Risky) selon la logique de PRODUCTION.
    ⚠️  Source unique de vérité — utilisée par get_tickets ET les backtests.
    
    all_picks     : picks filtrés par priorité ligues (Safe, MS, ML)
    all_picks_raw : picks NON filtrés (Risky — toutes ligues)
                    Si None → utilise all_picks (compat)
    """
    if all_picks_raw is None:
        print("⚠️ _build_all_tickets: all_picks_raw non fourni, Risky utilise le pool filtré")
        all_picks_raw = list(all_picks)
    # === SAFE ===
    SAFE_MARKETS = {"1X", "12", "X2", "+1.5", "+2.5", "-3.5", "BTTS", "BTTS+2.5"}
    safe_pool = [
        p for p in all_picks
        if p["market"] in SAFE_MARKETS
        and (p.get("value_pct") is None or p["value_pct"] >= 0)
    ]
    safe = _build_safe_ticket_cascade(safe_pool)
    safe_ids = {p["match_id"] for p in safe}
    
    # === MEDIUM SHORT ===
    MS_MARKETS = {"1", "X", "2", "1X", "12", "X2", "+1.5", "+2.5", "-2.5", "-3.5"}
    ms_pool = [
        p for p in all_picks
        if p["match_id"] not in safe_ids
        and p["market"] in MS_MARKETS
        and (p.get("value_pct") is None or p["value_pct"] >= 0)
    ]
    medium_short = _build_ticket_optimized(
        ms_pool,
        target_cote=2.75, min_n=2, max_n=4,
        min_proba=0.65,
        max_per_market=2, max_per_group=2, max_per_league=2,
        min_cote=2.0, max_cote=3.5,
        max_fallbacks=0,
    ) or []
    ms_ids = {p["match_id"] for p in medium_short}
    
    # === MEDIUM LONG (cascade 3 niveaux) ===
    ML_MARKETS = {"-3.5", "BTTS+2.5", "BTTS-3.5", "DNB D", "DNB E",
                  "H-1 D", "H-1 E", "H+1 D", "H+1 E"}
    ml_pool = [
        p for p in all_picks
        if p["match_id"] not in safe_ids
        and p["match_id"] not in ms_ids
        and p["market"] in ML_MARKETS
        and (p.get("value_pct") is None or p["value_pct"] >= 0)
    ]
    medium_long = _build_ml_with_cascade(ml_pool)
    ml_ids = {p["match_id"] for p in medium_long}
    
    # === RISKY BTTS (exclusion granulaire : seulement BTTS déjà utilisés) ===
    # === RISKY BTTS ===
    BTTS_MARKETS = {"BTTS", "BTTS+2.5"}
    btts_used_ids = {
        p["match_id"] for p in (safe + medium_short + medium_long)
        if p["market"] in BTTS_MARKETS
    }
    risky_pool = [
        p for p in all_picks_raw
        if p["market"] in BTTS_MARKETS
        and p["match_id"] not in btts_used_ids
        and (p.get("value_pct") is None or p["value_pct"] >= 0)
    ]
    risky = _build_risky_btts(risky_pool)
    
    return {
        "safe": safe,
        "medium_short": medium_short,
        "medium_long": medium_long,
        "risky": risky,
    }

def _build_weekly_ticket(all_picks):
    """
    Ticket semaine Safe-logic : garde le noyau "top teams" mais filtre les picks
    comme le Safe quotidien (marchés _SAFE_MARKETS, proba effective ≥ 0.60).
    Diversification : 1 pick/match, max 3 par groupe, max 3 par ligue.
    """
    if not all_picks:
        return []
    
    # 1. Filtre marchés Safe uniquement
    safe_picks = [p for p in all_picks if p["market"] in _SAFE_MARKETS]
    
    # 2. Filtre qualité
    safe_picks = [
        p for p in safe_picks
        if _effective_proba(p) >= 0.60
        and 1.20 <= p["cote"] <= 2.00
    ]
    
    if len(safe_picks) < 3:
        return []
    
    # 3. 1 pick par match (le meilleur selon proba_tri + pénalité fallback)
    by_match = {}
    for p in safe_picks:
        mid = p["match_id"]
        score = p.get("proba_tri", p.get("proba", 0))
        if p.get("is_fallback", 0) == 1:
            score *= 0.80
        if mid not in by_match or score > by_match[mid][1]:
            by_match[mid] = (p, score)
    
    candidates = [v[0] for v in by_match.values()]
    
    # 4. Diversification groupe + ligue
    by_group = {}
    by_league = {}
    selected = []
    for p in sorted(candidates, key=lambda x: -_effective_proba(x)):
        gr = p.get("group", "other")
        lg = p.get("league", "?")
        if by_group.get(gr, 0) >= 3:
            continue
        if by_league.get(lg, 0) >= 3:
            continue
        selected.append(p)
        by_group[gr] = by_group.get(gr, 0) + 1
        by_league[lg] = by_league.get(lg, 0) + 1
    
    return selected

def _build_weekly_value_safe(all_picks):
    """
    Ticket semaine Value Safe-logic : cible 15 avec cascade 4 niveaux.
    - Même filtre qualité que le complet (_SAFE_MARKETS, proba ≥ 0.60)
    - Cascade de cibles décroissantes pour garantir un ticket
    - Fallback ultime : top 4 proba si aucune cascade ne passe
    """
    pool = _build_weekly_ticket(all_picks)
    if len(pool) < 3:
        return []
    
    # Cascade 4 niveaux (cible 15 → fallback 8)
    levels = [
        # (target, min_cote, max_cote, min_proba, min_n, max_n)
        (15.0, 8.0,  25.0, 0.60, 3, 5),   # premium  → 3-5 picks, cote ~15
        (12.0, 6.0,  30.0, 0.55, 3, 6),   # standard → 3-6 picks, cote ~12
        (10.0, 5.0,  35.0, 0.50, 3, 7),   # light    → 3-7 picks, cote ~10
        (8.0,  4.0,  40.0, 0.45, 2, 8),   # minimal  → 2-8 picks, cote ~8
    ]
    
    for target, min_cote, max_cote, min_proba, min_n, max_n in levels:
        picks = _build_ticket_optimized(
            pool,
            target_cote=target,
            min_n=min_n, max_n=max_n,
            min_proba=min_proba,
            max_per_market=2,
            max_per_group=3,
            max_per_league=3,
            min_cote=min_cote,
            max_cote=max_cote,
            max_fallbacks=1,
        )
        if picks and len(picks) >= min_n:
            return picks
    
    # Fallback ultime : top 4 picks par proba effective
    if len(pool) >= 4:
        return sorted(pool, key=lambda p: -_effective_proba(p))[:4]
    
    return pool
    
def _check_won_markets(m):
    if m.get("status") != "FINISHED":
        return []
    hg = m.get("home_goals")
    ag = m.get("away_goals")
    if hg is None or ag is None:
        return []
    total = hg + ag
    won = []

    def add(label, desc, prob):
        if prob is None or prob < 0.55:
            return
        won.append({
            "market": label, "description": desc,
            "proba": round(prob, 3),
            "cote": round(1.0 / prob, 2) if prob > 0 else None,
        })

    if hg > ag:
        add("1", m["home"], m.get("home_win", 0))
    elif hg == ag:
        add("X", "Match nul", m.get("draw", 0))
    else:
        add("2", m["away"], m.get("away_win", 0))
    if total > 0.5:
        add("+0.5", "Over 0.5 but", m.get("over_05", 0))
    if total > 1.5:
        add("+1.5", "+1.5 buts", m.get("over_15", 0))
    if total > 2.5:
        add("+2.5", "+2.5 buts", m.get("over_25", 0))
    if total < 3.5:
        add("-3.5", "-3.5 buts", m.get("under_35", 0))
    if total < 4.5:
        add("-4.5", "-4.5 buts", m.get("under_45", 0))
    if hg > 0 and ag > 0:
        add("BTTS", "Les 2 marquent", m.get("btts_yes", 0))
        if total > 2.5:
            add("BTTS+2.5", "BTTS & Over 2.5", m.get("btts_over_25", 0))
        if total < 3.5:
            add("BTTS-3.5", "BTTS & Under 3.5", m.get("btts_under_35", 0))
    if hg >= ag:
        add("1X", "Double Chance 1X", m.get("dc_1x", 0))
    if hg != ag:
        add("12", "Double Chance 12", m.get("dc_12", 0))
    if hg <= ag:
        add("X2", "Double Chance X2", m.get("dc_x2", 0))
    if hg > ag:
        add("DNB D", "Draw No Bet Domicile", m.get("dnb_home", 0))
    elif hg < ag:
        add("DNB E", "Draw No Bet Exterieur", m.get("dnb_away", 0))
    if hg - ag >= 2:
        add("H-1 D", "Handicap -1 Domicile", m.get("handicap_home_minus1", 0))
    if ag - hg >= 2:
        add("H-1 E", "Handicap -1 Exterieur", m.get("handicap_away_minus1", 0))
    if hg - ag >= -1:
        add("H+1 D", "Handicap +1 Domicile", m.get("handicap_home_plus1", 0))
    if ag - hg >= -1:
        add("H+1 E", "Handicap +1 Exterieur", m.get("handicap_away_plus1", 0))
    if hg > 0:
        add("Dom. marque", "Domicile marque", m.get("home_scores", 0))
    if ag > 0:
        add("Ext. marque", "Exterieur marque", m.get("away_scores", 0))
    return won


# ===== ROUTES =====

@app.get("/")
def root():
    return {"status": "ok", "app": "SportIA Predict", "version": "3.0"}


@app.get("/health", name="health_get")
def health_check_get():
    return {"status": "ok"}

@app.head("/health", name="health_head")
def health_check_head():
    return {"status": "ok"}
    
@app.get("/quota")
def quota():
    used = get_today_count()
    return {"used": used, "remaining_today": max(0, 95 - used)}


@app.get("/matches/{day}")
def get_matches(day: str):
    conn = db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s ORDER BY kickoff ASC", (day,)
    )
    rows = c.fetchall()
    c.close()
    conn.close()
    result = []
    for r in rows:
        m = dict(r)
        m["analysis"] = generate_analysis(m)
        result.append(m)
    return result


@app.get("/matches-week")
def matches_week():
    today = date.today()
    week_later = (today + timedelta(days=DAYS_AHEAD)).isoformat()
    conn = db()
    
    # 1. Création du curseur
    c = conn.cursor()
    
    # 2. Requête PostgreSQL : SUBSTRING au lieu de date(), et %s au lieu de ?
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) BETWEEN %s AND %s ORDER BY kickoff ASC",
        (today.isoformat(), week_later),
    )
    
    # 3. On récupère les résultats depuis le curseur
    rows = c.fetchall()
    
    # 4. On ferme le curseur et la connexion
    c.close()
    conn.close()
    
    result = []
    for r in rows:
        m = dict(r)
        m["analysis"] = generate_analysis(m)
        result.append(m)
    return result

@app.get("/predictions/{day}/free")
def get_free_predictions(day: str):
    conn = db()
    
    # 👈 1. Créer le curseur
    c = conn.cursor()
    
    # 👈 2. Utiliser c.execute au lieu de conn.execute
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s AND free_access=1 ORDER BY confidence DESC",
        (day,),
    )
    # 👈 3. Récupérer les résultats depuis le curseur
    rows = c.fetchall()
    
    # 👈 4. Fermer le curseur et la connexion
    c.close()
    conn.close()
    
    result = []
    for r in rows:
        m = dict(r)
        m["analysis"] = generate_analysis(m)
        result.append(m)
    return result

@app.get("/predictions/{day}/premium")
def get_premium_predictions(day: str):
    conn = db()
    
    # 👈 1. Création du curseur
    c = conn.cursor()
    
    # 👈 2. Utilisation du curseur (c.execute)
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s ORDER BY confidence DESC", (day,)
    )
    
    # 👈 3. Récupération des données
    rows = c.fetchall()
    
    # 👈 4. Fermeture
    c.close()
    conn.close()
    
    result = []
    for r in rows:
        m = dict(r)
        m["analysis"] = generate_analysis(m)
        result.append(m)
    return result

def compute_h2h(home_team: str, away_team: str, before_date: str, limit: int = 5):
    """Calcule les 5 dernières confrontations directes avant la date du match."""
    conn = db()
    c = conn.cursor()
    c.execute("""
        SELECT home, away, home_goals, away_goals, kickoff
        FROM matches
        WHERE ((home = %s AND away = %s) OR (home = %s AND away = %s))
          AND status = 'FINISHED'
          AND kickoff < %s
        ORDER BY kickoff DESC
        LIMIT %s
    """, (home_team, away_team, away_team, home_team, before_date, limit))
    rows = c.fetchall()
    c.close()
    conn.close()
    return [dict(r) for r in rows]
    
def compute_standings_at_date(league: str, before_date: str, home_team: str, away_team: str):
    """Calcule le classement de la ligue avant la date du match (uniquement pour la saison en cours)."""
    from datetime import datetime
    
    conn = db()
    c = conn.cursor()
    
    # 1. Déterminer le début de la saison (ex: si le match est en mars 2026, la saison a commencé en juillet 2025)
    dt = datetime.fromisoformat(before_date.replace("Z", "+00:00"))
    if dt.month >= 7:
        season_start = f"{dt.year}-07-01T00:00:00"
    else:
        season_start = f"{dt.year - 1}-07-01T00:00:00"
    
    def get_team_standing(team, target_league=None):
        if not target_league:
            c.execute("""
                SELECT league, COUNT(*) as cnt FROM matches 
                WHERE (home = %s OR away = %s) AND status = 'FINISHED' 
                AND kickoff >= %s AND kickoff < %s
                GROUP BY league ORDER BY cnt DESC LIMIT 1
            """, (team, team, season_start, before_date))
            row = c.fetchone()
            if not row: return None
            target_league = row["league"]
        
        # 👇 On ajoute la condition kickoff >= season_start pour ne prendre que la saison en cours
        c.execute("""
            SELECT home, away, home_goals, away_goals FROM matches
            WHERE league = %s AND status = 'FINISHED' 
            AND kickoff >= %s AND kickoff < %s
        """, (target_league, season_start, before_date))
        matches = c.fetchall()
        
        if not matches: return None
        
        stats = {}
        for m in matches:
            h, a = m["home"], m["away"]
            hg, ag = m["home_goals"], m["away_goals"]
            for t in [h, a]:
                if t not in stats:
                    stats[t] = {"team": t, "played": 0, "gf": 0, "ga": 0, "pts": 0}
            stats[h]["played"] += 1; stats[a]["played"] += 1
            stats[h]["gf"] += hg; stats[h]["ga"] += ag
            stats[a]["gf"] += ag; stats[a]["ga"] += hg
            if hg > ag: stats[h]["pts"] += 3
            elif hg < ag: stats[a]["pts"] += 3
            else: stats[h]["pts"] += 1; stats[a]["pts"] += 1
        
        sorted_teams = sorted(stats.values(), key=lambda x: (-x["pts"], -(x["gf"] - x["ga"]), -x["gf"]))
        for i, t in enumerate(sorted_teams):
            if t["team"] == team:
                t["position"] = i + 1
                t["gd"] = t["gf"] - t["ga"]
                t["league"] = target_league
                return t
        return None
    
    result = []
    cup_names = ["Champions League", "Europa League", "Conference League", "UEFA Champions League", "UEFA Europa League", "UEFA Conference League"]
    
    if league in cup_names:
        for team in [home_team, away_team]:
            s = get_team_standing(team)
            if s: result.append(s)
    else:
        for team in [home_team, away_team]:
            s = get_team_standing(team, target_league=league)
            if s: result.append(s)
    
    c.close()
    conn.close()
    return result

@app.get("/matches/{match_id}/detail")
def match_detail(match_id: int):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT * FROM matches WHERE id=%s", (match_id,))
    row = c.fetchone()
    c.close()
    conn.close()
    
    if not row:
        raise HTTPException(404, "Match introuvable")
    m = dict(row)
    
    if m.get("exact_scores"):
        try:
            m["exact_scores"] = json.loads(m["exact_scores"])
        except Exception:
            m["exact_scores"] = []
            
    m["analysis"] = generate_analysis(m)
    
    # 👇 NOUVEAU : Calcul du H2H et du Classement
    try:
        m["h2h"] = compute_h2h(m["home"], m["away"], m["kickoff"])
        m["standings"] = compute_standings_at_date(m["league"], m["kickoff"], m["home"], m["away"])
    except Exception as e:
        print(f"Erreur calcul stats détaillées : {e}")
        m["h2h"] = []
        m["standings"] = []
        
    return m

@app.get("/leagues")
def get_leagues():
    conn = db()
    
    # 👈 1. Création du curseur
    c = conn.cursor()
    
    # 👈 2. Utilisation du curseur
    c.execute("SELECT DISTINCT league FROM matches")
    rows = c.fetchall()
    
    # 👈 3. Fermeture
    c.close()
    conn.close()
    
    return [r["league"] for r in rows]

def _save_tickets_snapshot(day: str, tickets: dict):
    """Sauvegarde (UPSERT) les tickets d'un jour. Idempotent."""
    conn = db(); c = conn.cursor()
    now = datetime.now().isoformat()
    saved = 0
    try:
        for ticket_type in ["safe", "medium_short", "medium_long", "risky"]:
            t = tickets.get(ticket_type)
            if not t or not t.get("picks"):
                continue
            picks_json = json.dumps(t["picks"], ensure_ascii=False, default=str)
            c.execute("""
                INSERT INTO tickets_history 
                (ticket_date, ticket_type, total_cote, joint_prob, count, fallback_count, picks, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                ON CONFLICT (ticket_date, ticket_type) DO UPDATE SET
                    total_cote = EXCLUDED.total_cote,
                    joint_prob = EXCLUDED.joint_prob,
                    count = EXCLUDED.count,
                    fallback_count = EXCLUDED.fallback_count,
                    picks = EXCLUDED.picks,
                    updated_at = EXCLUDED.updated_at
            """, (
                day, ticket_type,
                t.get("total_cote"), t.get("joint_prob"),
                t.get("count"), t.get("fallback_count", 0),
                picks_json, now, now
            ))
            saved += 1
        conn.commit()
    except Exception as e:
        print(f"⚠️ Erreur save_tickets_snapshot({day}): {e}")
    finally:
        c.close(); conn.close()
    return saved
    
@app.get("/tickets/{day}")
async def get_tickets(day: str):
    try:
        conn = db()
        
        # 👈 CORRECTION ICI : Utilisation du curseur
        c = conn.cursor()
        c.execute(
            "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s "
            "AND status NOT IN ('POSTPONED', 'CANCELLED', 'SUSPENDED', 'AWARDED') "
            "ORDER BY kickoff ASC",
            (day,),
        )
        rows = c.fetchall()
        c.close()
        conn.close()

        if not rows:
            return {"error": "Aucun match pour cette date", "date": day}

        all_picks = []
        for r in rows:
            m = dict(r)
            try:
                all_picks.extend(_all_picks_for_match(m))
            except Exception as e:
                print(f"Erreur picks match {m.get('id')}: {e}")

        if not all_picks:
            return {"error": "Aucun pick disponible", "date": day}

        # ✅ FIX RISKY : snapshot AVANT priorité (toutes ligues pour le Risky)
        all_picks_raw = list(all_picks)

               
        if not all_picks:
            return {"error": "Aucun pick disponible", "date": day}

        # ✅ Snapshot AVANT priorité (Risky = toutes ligues)
        all_picks_raw = list(all_picks)
        all_picks = _split_picks_by_priority(all_picks)

        if not all_picks:
            return {"error": "Aucun pick disponible", "date": day}

        # ✅ Construction des 4 tickets (source unique de vérité)
        tickets = _build_all_tickets(all_picks, all_picks_raw)
        safe = tickets["safe"]
        medium_short = tickets["medium_short"]
        medium_long = tickets["medium_long"]
        risky = tickets["risky"]

        match_map = {dict(r)["id"]: dict(r) for r in rows}
        def enrich(picks):
            for p in picks:
                match = match_map.get(p["match_id"])
                if match:
                    try:
                        ev = _evaluate_pick(p, match)
                        p["result"] = ev["result"]
                        p["reason"] = ev["reason"]
                        p["current_score"] = ev["current_score"]
                        p["match_status"] = match.get("status")
                        p["kickoff"] = match.get("kickoff")
                    except Exception:
                        p["result"] = "pending"
                        p["reason"] = "Erreur evaluation"
                        p["current_score"] = None
                else:
                    p["result"] = "pending"
                    p["reason"] = "Match introuvable"
                    p["current_score"] = None
            return picks

        safe = enrich(safe)
        medium_short = enrich(medium_short)
        medium_long = enrich(medium_long)
        risky = enrich(risky)
        # ✅ Snapshot automatique pour l'historique
        try:
            result_for_save = {
                "safe": {"total_cote": _calc_total_cote(safe), "joint_prob": 1.0 * 1,
                         "count": len(safe), "fallback_count": sum(1 for p in safe if p.get("is_fallback")),
                         "picks": safe},
                "medium_short": {"total_cote": _calc_total_cote(medium_short), "joint_prob": 1.0,
                                  "count": len(medium_short), "fallback_count": sum(1 for p in medium_short if p.get("is_fallback")),
                                  "picks": medium_short},
                "medium_long": {"total_cote": _calc_total_cote(medium_long), "joint_prob": 1.0,
                                 "count": len(medium_long), "fallback_count": sum(1 for p in medium_long if p.get("is_fallback")),
                                 "picks": medium_long},
                "risky": {"total_cote": _calc_total_cote(risky), "joint_prob": 1.0,
                           "count": len(risky), "fallback_count": sum(1 for p in risky if p.get("is_fallback")),
                           "picks": risky},
            }
            # Recalcul joint_prob pour chaque ticket
            for k, t in result_for_save.items():
                if t["picks"]:
                    jp = 1.0
                    for p in t["picks"]:
                        jp *= p.get("proba", 0)
                    t["joint_prob"] = round(jp, 6)
            _save_tickets_snapshot(day, result_for_save)
        except Exception as e:
            print(f"⚠️ Snapshot get_tickets({day}): {e}")
        return {
            "date": day,
            "safe":         {"name": "Ticket Safe", **_summarize_ticket(safe)},            "medium":       {"name": "Ticket Medium Short", **_summarize_ticket(medium_short)},
            "medium_short": {"name": "Ticket Medium Short", **_summarize_ticket(medium_short)},
            "medium_long":  {"name": "Ticket Medium Long",  **_summarize_ticket(medium_long)},
            "risky":        {"name": "Ticket Risky",        **_summarize_ticket(risky)},
        }
    except Exception as e:
        print(f"Erreur get_tickets: {e}")
        import traceback; traceback.print_exc()
        return {
            "error": f"Erreur interne: {str(e)}",
            "date": day,
            "safe":         {"name": "Ticket Safe",         "total_cote": 1.0, "count": 0, "picks": []},
            "medium":       {"name": "Ticket Medium Short", "total_cote": 1.0, "count": 0, "picks": []},
            "medium_short": {"name": "Ticket Medium Short", "total_cote": 1.0, "count": 0, "picks": []},
            "medium_long":  {"name": "Ticket Medium Long",  "total_cote": 1.0, "count": 0, "picks": []},
            "risky":        {"name": "Ticket Risky",        "total_cote": 1.0, "count": 0, "picks": []},
        }

@app.get("/predictions/won/{day}")
def get_won_predictions(day: str):
    conn = db()
    
    # 👈 1. Création du curseur
    c = conn.cursor()
    
    # 👈 2. Utilisation du curseur (c.execute)
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s AND status='FINISHED' ORDER BY kickoff ASC",
        (day,),
    )
    
    # 👈 3. Récupération des données
    rows = c.fetchall()
    
    # 👈 4. Fermeture du curseur et de la connexion
    c.close()
    conn.close()
    
    result = []
    total_won = 0
    for r in rows:
        m = dict(r)
        won = _check_won_markets(m)
        if won:
            total_won += len(won)
            result.append({
                "id": m["id"], "home": m["home"], "away": m["away"],
                "home_logo": m["home_logo"], "away_logo": m["away_logo"],
                "league": m["league"], "kickoff": m["kickoff"],
                "home_goals": m["home_goals"], "away_goals": m["away_goals"],
                "won_markets": won, "count": len(won),
            })
    return {
        "date": day, "total_finished": len(rows),
        "total_won_predictions": total_won, "matches": result,
    }

@app.get("/predictions/won-week")
def get_won_predictions_week():
    today = date.today()
    week_ago = (today - timedelta(days=7)).isoformat()
    conn = db()
    
    # 👈 1. Création du curseur
    c = conn.cursor()
    
    # 👈 2. Requête PostgreSQL (SUBSTRING + %s)
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) BETWEEN %s AND %s "
        "AND status='FINISHED' ORDER BY kickoff DESC",
        (week_ago, today.isoformat()),
    )
    
    # 👈 3. Récupération
    rows = c.fetchall()
    
    # 👈 4. Fermeture
    c.close()
    conn.close()
    
    by_day = {}
    total_won = 0
    for r in rows:
        m = dict(r)
        won = _check_won_markets(m)
        if won:
            total_won += len(won)
            day_key = m["kickoff"][:10]
            by_day.setdefault(day_key, []).append({
                "id": m["id"], "home": m["home"], "away": m["away"],
                "home_logo": m["home_logo"], "away_logo": m["away_logo"],
                "league": m["league"], "kickoff": m["kickoff"],
                "home_goals": m["home_goals"], "away_goals": m["away_goals"],
                "won_markets": won, "count": len(won),
            })
    return {
        "total_won_predictions": total_won,
        "total_finished": len(rows), "days": by_day,
    }

@app.get("/live-scores/{day}")
async def get_live_scores(day: str, refresh: bool = False):
    all_results = []
    for code in COMPETITIONS.keys():
        try:
            url = BASE_URL + "/competitions/" + code + "/matches"
            params = {"dateFrom": day, "dateTo": day}
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get(url, headers=HEADERS, params=params)
                increment_count()
                if r.status_code != 200:
                    continue
                data = r.json()
                for m in data.get("matches", []):
                    status = m.get("status", "")
                    if status in ["IN_PLAY", "PAUSED", "FINISHED", "TIMED", "SCHEDULED"]:
                        all_results.append({
                            "id": m["id"],
                            "home": m["homeTeam"]["name"],
                            "away": m["awayTeam"]["name"],
                            "status": status,
                            "home_score": m.get("score", {}).get("fullTime", {}).get("home"),
                            "away_score": m.get("score", {}).get("fullTime", {}).get("away"),
                            "utc_date": m.get("utcDate"),
                        })
                await asyncio.sleep(6)
        except Exception as e:
            print("Live " + code + ": " + str(e))
    return all_results

@app.get("/tickets-week")
async def get_tickets_week():
    """Ticket semaine : TOUS les matchs des top teams, sans limite."""
    today = date.today()
    week_later = (today + timedelta(days=7)).isoformat()

    # 1. Top teams football-data.org
    top_teams_by_league = {}
    for code, top_n in LEAGUE_TOP_N.items():
        teams = await fetch_top_teams(code, top_n)
        top_teams_by_league[code] = set(teams)

    # 2. Top teams hardcodés pour les nouvelles ligues
    for code, teams in TOP_TEAMS_HARDCODED.items():
        top_teams_by_league[code] = set(teams)

    if not any(top_teams_by_league.values()):
        return {"error": "Standings indisponibles"}

    # 3. Matchs de la semaine
    conn = db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) BETWEEN %s AND %s "
        "ORDER BY kickoff ASC",
        (today.isoformat(), week_later),
    )
    rows = c.fetchall()
    c.close()
    conn.close()

    if not rows:
        return {"error": "Aucun match cette semaine"}

    # 4. Filtrer : match avec au moins une top team
    eligible = []
    league_name_to_code = {name: c for c, name in COMPETITIONS.items()}
    league_name_to_code.update({
        "Saudi Pro League": "SAU",
        "J1 League": "JPN",
        "K League 1": "KOR",
        "Liga Profesional Argentina": "ARG",
        "Major League Soccer": "MLS",
    })
    
    for r in rows:
        m = dict(r)
        status = m.get("status", "")
        if status not in ["SCHEDULED", "TIMED"]:
            continue
            
        league_name = m.get("league", "")
        
        # 👇 LE BLOC MANQUANT EST ICI 👇
        # On inclut TOUTES les coupes d'Europe sans condition de Top Teams
        if league_name in LEAGUES_AUTO_INCLUDE:
            m["_code"] = league_name
            m["_home_top"] = True
            m["_away_top"] = True
            eligible.append(m)
            continue
        # 👆 FIN DU BLOC MANQUANT 👆

        code = league_name_to_code.get(league_name)
        if not code or code not in top_teams_by_league:
            continue
            
        top_teams = top_teams_by_league[code]
        home = m.get("home", "")
        away = m.get("away", "")
        home_top = any(t in home or home in t for t in top_teams)
        away_top = any(t in away or away in t for t in top_teams)
        
        if not home_top and not away_top:
            continue
            
        m["_code"] = code
        m["_home_top"] = home_top
        m["_away_top"] = away_top
        eligible.append(m)

    if not eligible:
        return {"error": "Aucun match avec equipe top cette semaine"}

    # 5. Collecter TOUS les picks des matchs éligibles
    all_picks = []
    for m in eligible:
        try:
            picks = _all_picks_for_match(m)
            for p in picks:
                p["_code"] = m.get("_code")
            all_picks.extend(picks)
        except Exception as e:
            print(f"Erreur picks match {m.get('id')}: {e}")

    if not all_picks:
        return {"error": "Aucun pick trouve"}

    # 6. Filtrer par confiance (garder les meilleurs picks)
    best_picks = [p for p in all_picks if p.get("confidence", 0) >= 0.60]
    if len(best_picks) < 10:
        # Fallback progressif si pas assez de picks
        best_picks = [p for p in all_picks if p.get("confidence", 0) >= 0.60]
    if len(best_picks) < 5:
        best_picks = all_picks

    print(f"Ticket semaine : {len(best_picks)} picks retenus "
          f"(seuil confidence applique)")

    # 7. Construire le ticket (Safe-logic filtré)
    selected = _build_weekly_ticket(best_picks)
    
    if not selected:
        return {
            "week_start": today.isoformat(),
            "week_end": week_later,
            "total_eligible_matches": len(eligible),
            "total_picks": 0,
            "message": "Aucun pick Safe-logic cette semaine (proba < 0.60)",
            "picks": [],
        }
    
    # 8. Enrichir avec évaluation
    match_map = {m["id"]: m for m in eligible}
    for p in selected:
        match = match_map.get(p["match_id"])
        if match:
            try:
                ev = _evaluate_pick(p, match)
                p["result"] = ev["result"]
                p["reason"] = ev["reason"]
                p["current_score"] = ev["current_score"]
                p["match_status"] = match.get("status")
            except Exception:
                p["result"] = "pending"
                p["reason"] = "Erreur evaluation"
                p["current_score"] = None
        else:
            p["result"] = "pending"
            p["reason"] = "Match introuvable"
            p["current_score"] = None
    
    # 9. Statistiques enrichies
    joint = 1.0
    for p in selected:
        joint *= p["proba"]
    
    markets_used = {}
    leagues_used = {}
    fallback_count = 0
    for p in selected:
        mk = p.get("market", "?")
        markets_used[mk] = markets_used.get(mk, 0) + 1
        lg = p.get("league", "?")
        leagues_used[lg] = leagues_used.get(lg, 0) + 1
        if p.get("is_fallback", 0) == 1:
            fallback_count += 1
    
    return {
        "week_start": today.isoformat(),
        "week_end": week_later,
        "total_eligible_matches": len(eligible),
        "total_picks": len(selected),
        "total_cote": _calc_total_cote(selected),
        "joint_prob_pct": round(joint * 100, 4),
        "fallback_count": fallback_count,
        "logic": "safe-weekly (top teams + _SAFE_MARKETS + proba ≥ 0.60)",
        "picks": selected,
        "markets_used": markets_used,
        "leagues_used": leagues_used,
        "top_teams": {code: list(teams) for code, teams in top_teams_by_league.items()},
    }

@app.get("/tickets-week-value")
async def get_tickets_week_value():
    """Ticket semaine 'Value' : 10-15 meilleurs picks, cote cible ~300."""
    today = date.today()
    week_later = (today + timedelta(days=7)).isoformat()

    # 1. Récupération des Top Teams (comme pour le ticket complet)
    top_teams_by_league = {}
    for code, top_n in LEAGUE_TOP_N.items():
        teams = await fetch_top_teams(code, top_n)
        top_teams_by_league[code] = set(teams)
    for code, teams in TOP_TEAMS_HARDCODED.items():
        top_teams_by_league[code] = set(teams)

    # 2. Récupération des matchs de la semaine
    conn = db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) BETWEEN %s AND %s "
        "AND (is_fallback = 0 OR is_fallback IS NULL) "
        "ORDER BY kickoff ASC",
        (today.isoformat(), week_later),
    )
    rows = c.fetchall()
    c.close()
    conn.close()

    if not rows:
        return {"error": "Aucun match cette semaine"}

    # 3. Filtrage des matchs éligibles (Top Teams + Coupes d'Europe)
    eligible = []
    league_name_to_code = {name: c for c, name in COMPETITIONS.items()}
    league_name_to_code.update({
        "Saudi Pro League": "SAU", "J1 League": "JPN", "K League 1": "KOR",
        "Liga Profesional Argentina": "ARG", "Major League Soccer": "MLS",
    })

    for r in rows:
        m = dict(r)
        if m.get("status") not in ["SCHEDULED", "TIMED"]:
            continue
        league_name = m.get("league", "")
        
        if league_name in LEAGUES_AUTO_INCLUDE:
            m["_code"] = league_name
            eligible.append(m)
            continue
            
        code = league_name_to_code.get(league_name)
        if not code or code not in top_teams_by_league:
            continue
        top_teams = top_teams_by_league[code]
        home = m.get("home", "")
        away = m.get("away", "")
        if not (any(t in home or home in t for t in top_teams) or any(t in away or away in t for t in top_teams)):
            continue
            
        m["_code"] = code
        eligible.append(m)

    if not eligible:
        return {"error": "Aucun match avec equipe top cette semaine"}

    # 4. Collecte et dédoublonnage de TOUS les picks possibles
    all_picks = []
    seen_picks = set()
    for m in eligible:
        try:
            picks = _all_picks_for_match(m)
            for p in picks:
                # Clé unique pour éviter les doublons dus aux redémarrages de l'API
                key = (p["home"].lower(), p["away"].lower(), p["kickoff"][:10], p["market"])
                if key not in seen_picks:
                    seen_picks.add(key)
                    all_picks.append(p)
        except Exception as e:
            print(f"Erreur picks match {m.get('id')}: {e}")

        # 5. Construction du ticket "Value Safe-logic" (cible 15)
    value_selected = _build_weekly_value_safe(all_picks)
    
    if not value_selected:
        return {
            "week_start": today.isoformat(),
            "week_end": week_later,
            "total_picks": 0,
            "message": "Aucun pick Safe-logic cette semaine",
            "picks": [],
        }
    
    # 6. Enrichissement
    match_map = {m["id"]: m for m in eligible}
    for p in value_selected:
        match = match_map.get(p["match_id"])
        if match:
            try:
                ev = _evaluate_pick(p, match)
                p["result"] = ev["result"]
                p["reason"] = ev["reason"]
                p["current_score"] = ev["current_score"]
                p["match_status"] = match.get("status")
            except Exception:
                p["result"] = "pending"
                p["reason"] = ""
                p["current_score"] = None
    
    # 7. Statistiques enrichies
    joint = 1.0
    fallback_count = 0
    for p in value_selected:
        joint *= p["proba"]
        if p.get("is_fallback", 0) == 1:
            fallback_count += 1
    
    markets_used = {}
    for p in value_selected:
        mk = p.get("market", "?")
        markets_used[mk] = markets_used.get(mk, 0) + 1
    
    return {
        "week_start": today.isoformat(),
        "week_end": week_later,
        "total_picks": len(value_selected),
        "total_cote": _calc_total_cote(value_selected),
        "joint_prob_pct": round(joint * 100, 2),
        "fallback_count": fallback_count,
        "logic": "safe-weekly-value (cascade 4 niveaux, cible 15)",
        "picks": value_selected,
        "markets_used": markets_used,
    }
@app.post("/admin/import-history")
async def import_history(background_tasks: BackgroundTasks):
    """Télécharge l'historique (2024-2025) et l'insère dans PostgreSQL en arrière-plan."""
    background_tasks.add_task(run_history_import)
    return {"status": "started", "message": "L'importation tourne en arrière-plan. Vérifie les logs Render."}

async def run_history_import():
    print("=== DÉBUT DE L'IMPORTATION HISTORIQUE ===")
    
    # On va chercher la saison 2024-2025 (ou 2025 si tu préfères)
    seasons = [2024, 2025, 2026] 
    total_inserted = 0

    for season in seasons:
        for code, name in COMPETITIONS.items():
            # On ignore la Ligue des Champions pour l'historique pour gagner du temps
            if code == "CL":
                continue
                
            print(f"Téléchargement de l'historique : {name} ({season})...")
            date_from = f"{season}-07-01"
            date_to = f"{season+1}-06-30"
            
            url = BASE_URL + "/competitions/" + code + "/matches"
            params = {"dateFrom": date_from, "dateTo": date_to, "status": "FINISHED"}
            
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    r = await client.get(url, headers=HEADERS, params=params)
                    if r.status_code != 200:
                        print(f"Erreur {code} : HTTP {r.status_code}")
                        continue
                    
                    matches = r.json().get("matches", [])
                    print(f"  -> {len(matches)} matchs trouvés.")
                    
                    if not matches:
                        continue

                    conn = db()
                    c = conn.cursor()
                    
                    for m in matches:
                        try:
                            home = m["homeTeam"]["name"]
                            away = m["awayTeam"]["name"]
                            hg = m["score"]["fullTime"]["home"]
                            ag = m["score"]["fullTime"]["away"]
                            
                            if hg is None or ag is None:
                                continue

                            # On insère avec le statut FINISHED
                            ht_h = m.get("score", {}).get("halfTime", {}).get("home")
                            ht_a = m.get("score", {}).get("halfTime", {}).get("away")
                            c.execute("""
                                INSERT INTO matches 
                                (id, league, country, home, away, kickoff, status, 
                                 home_goals, away_goals, ht_home_goals, ht_away_goals, 
                                 source_primary, updated_at)
                                VALUES (%s, %s, %s, %s, %s, %s, 'FINISHED', %s, %s, %s, %s, 'football-data', NOW())
                                ON CONFLICT (id) DO UPDATE SET
                                    ht_home_goals = COALESCE(EXCLUDED.ht_home_goals, matches.ht_home_goals),
                                    ht_away_goals = COALESCE(EXCLUDED.ht_away_goals, matches.ht_away_goals),
                                    source_primary = COALESCE(matches.source_primary, EXCLUDED.source_primary)
                            """, (
                                m["id"], name, m.get("area", {}).get("name", "International"),
                                home, away, m["utcDate"], hg, ag, ht_h, ht_a
                            ))
                            total_inserted += 1
                        except Exception as e:
                            pass
                    
                    conn.commit()
                    c.close()
                    conn.close()
                    
            except Exception as e:
                print(f"Exception {code} : {e}")
            
            # Pause pour respecter la limite de 10 requêtes/minute de football-data.org
            await asyncio.sleep(7)

    print(f"=== IMPORTATION TERMINÉE : {total_inserted} matchs ajoutés en base ===")

@app.post("/refresh")
async def manual_refresh():
    await daily_pipeline()
    return {"status": "refreshed", "days_ahead": DAYS_AHEAD}

@app.post("/admin/clean-upcoming")
async def clean_upcoming():
    try:
        conn = db()
        c = conn.cursor()
        # 👈 On supprime UNIQUEMENT les matchs qui ne sont pas encore terminés
        c.execute("DELETE FROM matches WHERE status IN ('SCHEDULED', 'TIMED', 'IN_PLAY', 'PAUSED')")
        deleted = c.rowcount
        conn.commit()
        c.close()
        conn.close()
        return {"status": "success", "message": f"{deleted} matchs à venir ont été supprimés. Les matchs FINISHED sont intacts."}
    except Exception as e:
        return {"status": "error", "message": str(e)}

# ===== CHATBOT IA =====
class PickExplainRequest(BaseModel):
    match_id: int
    current_market: str
    user_question: str = "Pourquoi ce pick a-t-il été choisi ?"

@app.post("/api/pick/explain")
async def explain_pick(req: PickExplainRequest):
    try: # 👈 TRY PRINCIPAL (ouvert ici)
        # 1. Récupérer le match en base
        conn = db()
        c = conn.cursor()
        c.execute("SELECT * FROM matches WHERE id=%s", (req.match_id,))
        row = c.fetchone()
        c.close()
        conn.close()

        if not row:
            return {"error": "Match non trouvé"}

        m = dict(row)
        
        # 2. Préparer le contexte pour l'IA
        context = f"""
        Match: {m['home']} vs {m['away']} ({m['league']})
        Buts attendus (xG): {m['home_xg']} pour {m['home']}, {m['away_xg']} pour {m['away']}
        Probabilités 1X2: {m['home_win']*100:.1f}% / {m['draw']*100:.1f}% / {m['away_win']*100:.1f}%
        Le pari actuel est: {req.current_market}
        """

        system_prompt = """Tu es un analyste sportif expert. Ton but est d'expliquer de manière pédagogue et concise pourquoi un modèle mathématique a choisi un pari.
        L'utilisateur peut te demander une alternative plus sûre. Si c'est le cas, tu dois proposer un autre marché parmi ceux disponibles.
        Tu dois impérativement répondre en JSON avec le format suivant :
        {
            "explanation": "Ton explication ici...",
            "alternative_market": "Le code du marché (ex: 1X) ou null",
            "alternative_description": "Description (ex: Double Chance 1X) ou null",
            "alternative_proba": 0.75
        }"""

        user_prompt = f"Contexte du match : {context}\n\nQuestion de l'utilisateur : {req.user_question}"

        # 3. Appel à l'IA avec Fallback (Gemini -> Groq)
        GEMINI_API_KEY = os.getenv("LLM_API_KEY")
        GROQ_API_KEY = os.getenv("GROQ_API_KEY") 
        
        ai_text = None
        last_error = ""

        # --- TENTATIVE 1 : GEMINI 3.8 FLASH ---
        try:
            print("🤖 Tentative avec Gemini 3.8 Flash...")
            url_gemini = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
            headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
            payload = {
                "contents": [{"role": "user", "parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]}],
                "generationConfig": {"responseMimeType": "application/json"}
            }
            async with httpx.AsyncClient(timeout=15) as client:
                res = await client.post(url_gemini, headers=headers, json=payload)
                res_data = res.json()
                if "candidates" in res_data:
                    ai_text = res_data['candidates'][0]['content']['parts'][0]['text']
                else:
                    last_error = f"Gemini: {res_data.get('error', {}).get('message', 'Erreur inconnue')}"
        except Exception as e:
            last_error = f"Gemini Exception: {str(e)}"

        # --- TENTATIVE 2 : GROQ (FALLBACK) ---
        if not ai_text and GROQ_API_KEY:
            try:
                print("🤖 Échec Gemini, tentative avec Groq...")
                url_groq = "https://api.groq.com/openai/v1/chat/completions"
                headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
                payload = {
                    "model": "openai/gpt-oss-120b",
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ]
                }
                async with httpx.AsyncClient(timeout=15) as client:
                    res = await client.post(url_groq, headers=headers, json=payload)
                    res_data = res.json()
                    if "choices" in res_data:
                        ai_text = res_data['choices'][0]['message']['content']
                    else:
                        last_error += f" | Groq: {res_data.get('error', {}).get('message', 'Erreur inconnue')}"
            except Exception as e:
                last_error += f" | Groq Exception: {str(e)}"

        # --- VÉRIFICATION FINALE ---
        if not ai_text:
            print(f"🚨 Échec total de l'IA. Erreurs : {last_error}")
            return {"error": "L'IA est momentanément indisponible. Veuillez réessayer."}

        # Nettoyage et parsing du JSON
        ai_text = ai_text.replace("```json", "").replace("```", "").strip()
        ai_json = json.loads(ai_text)
        
        return ai_json

    except Exception as e: # 👈 C'EST CE BLOC QUI MANQUAIT À LA FIN
        print(f"Erreur générale IA : {e}")
        return {"error": "Une erreur interne est survenue lors de l'analyse."}

# ===== IMPORTATION HISTORIQUE (LIGUES SPÉCIFIQUES) =====

# Clés et saisons exactes vérifiées via /api/v1/leagues/
FC_LEAGUES_TO_IMPORT = {
    # --- Asie ---
    "JPN": {"key": "japan1", "seasons": ["2026", "2025"]},
    "KOR": {"key": "korea1", "seasons": ["2026", "2025"]},
    "CHN": {"key": "china", "seasons": ["2026", "2025"]},
    "SAU": {"key": "saudi1", "seasons": ["2026-2027", "2025-2026"]},
    
    # --- Amériques ---
    #"BRA": {"key": "brazil1", "seasons": ["2026", "2025"]},
    "MLS": {"key": "usa1", "seasons": ["2026", "2025"]},
    # ... existant (JPN, KOR, CHN, SAU, BRA, MLS) ...
    # --- D2 tier 1 ---
    "CHA": {"key": "cha",        "seasons": ["2026-2027", "2025-2026"]},
    "BL2": {"key": "germany2",   "seasons": ["2026-2027", "2025-2026"]},
    "SB":  {"key": "italy2",     "seasons": ["2026-2027", "2025-2026"]},
    "L2":  {"key": "france2",    "seasons": ["2026-2027", "2025-2026"]},
    "ED":  {"key": "holland2",   "seasons": ["2026-2027", "2025-2026"]},
    "P2":  {"key": "portugal2",  "seasons": ["2026-2027", "2025-2026"]},
    "B2":  {"key": "brazil2",    "seasons": ["2026", "2025"]},
    "J2":  {"key": "japan2",     "seasons": ["2025", "2024"]},  # ⚠️ 2026 indispo
    # --- D2 bonus ---
    "LL2": {"key": "spain2",     "seasons": ["2026-2027", "2025-2026"]},
    "KL2": {"key": "korea2",     "seasons": ["2026", "2025"]},
    # --- Féminines ---
    "WSL": {"key": "wengland1",  "seasons": ["2026-2027", "2025-2026"]},
    "WF1": {"key": "wfrance1",   "seasons": ["2026-2027", "2025-2026"]},
    "WBL": {"key": "wgermany1",  "seasons": ["2026-2027", "2025-2026"]},
    # --- Afrique ---
    "EGY": {"key": "egypt",      "seasons": ["2026-2027", "2025-2026"]},
    "MAR": {"key": "morocco",    "seasons": ["2026-2027", "2025-2026"]},
    "ALG": {"key": "algir1",     "seasons": ["2026-2027", "2025-2026"]},
}

FC_LEAGUE_DISPLAY_NAMES = {
    "SAU": "Saudi Pro League", "JPN": "J1 League", "KOR": "K League 1",
    "CHA": "Championship", "BL2": "2. Bundesliga", "SB": "Serie B",
    "L2": "Ligue 2", "ED": "Eerste Divisie", "P2": "Liga Portugal 2",
    "J2": "J2 League", "B2": "Brasileirão Série B",
    "LL2": "LaLiga2", "KL2": "K League 2",
    "WSL": "Women's Super League", "WF1": "Premiere Ligue Women",
    "WBL": "Bundesliga Women",
    "EGY": "Egyptian Premier League", "MAR": "Botola Pro",
    "ALG": "Ligue 1 Algeria",
}

# ===== MAPPING NOM DE LIGUE EN BASE → CODE (pour le backtest) =====
LEAGUE_NAME_TO_CODE = {v: k for k, v in COMPETITIONS.items()}
LEAGUE_NAME_TO_CODE.update({v: k for k, v in ZAFRONIX_LEAGUES.items()})
LEAGUE_NAME_TO_CODE.update({v: k for k, v in FC_LEAGUE_DISPLAY_NAMES.items()})
# Alias manuels (noms en base qui diffèrent du dict)
LEAGUE_NAME_TO_CODE.update({
    "Campeonato Brasileiro": "BSA",
    "Brasileirão Série B": "B2",
    "Liga Profesional Argentina": "ARG",
    "Chinese Super League": "CHN",
    "Major League Soccer": "MLS",
    "Africa Cup of Nations": "AFCON",
    "Africa Cup of Nations Qualification": "AFCON_Q",
    "UEFA Nations League": "UNL",
    "Europa League": "EL",
    "Conference League": "UECL",
    "Champions League": "CL",
})

@app.post("/admin/import-history-fc")
async def import_history_fc(background_tasks: BackgroundTasks):
    """Importe l'historique des ligues spécifiques via Football-Charts."""
    background_tasks.add_task(run_fc_history_import)
    return {"status": "started", "message": "L'importation tourne en arrière-plan. Vérifie les logs Render."}

async def run_fc_history_import():
    print("=== DÉBUT DE L'IMPORTATION HISTORIQUE (FOOTBALL-CHARTS) ===")
    total_inserted = 0
    
    # 👇 LA BOUCLE EST CORRIGÉE ICI
    for code, league_info in FC_LEAGUES_TO_IMPORT.items():
        league_key = league_info["key"]
        seasons_to_try = league_info["seasons"]
        
        for season in seasons_to_try:
            print(f"Téléchargement de l'historique : {league_key} ({season})...")
            
            url = f"{FC_BASE_URL}/leagues/{league_key}/results/"
            params = {"season": season}
            headers = {}
            if FC_API_KEY:
                headers["Authorization"] = f"Bearer {FC_API_KEY}"

            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    r = await client.get(url, headers=headers, params=params)
                    if r.status_code != 200:
                        print(f"  -> Erreur HTTP {r.status_code} pour {league_key} ({season})")
                        continue
                    
                    data = r.json()
                    # La réponse peut être une liste directe ou un objet avec "matches"
                    matches = data if isinstance(data, list) else data.get("matches", [])
                    if not matches:
                        print(f"  -> Aucun match trouvé pour {league_key} ({season})")
                        continue

                    print(f"  -> {len(matches)} matchs trouvés.")
                    
                    conn = db()
                    c = conn.cursor()
                    
                    for m in matches:
                        try:
                            # Extraction des champs
                            home = m.get("home_team") or m.get("homeTeam") or "?"
                            away = m.get("away_team") or m.get("awayTeam") or "?"
                            
                            # Gestion des scores "2:1" ou "2-1"
                            ft = m.get("ft_result") or m.get("score", {})
                            hg = None
                            ag = None
                            
                            if isinstance(ft, dict):
                                hg = ft.get("home") or ft.get("home_goals")
                                ag = ft.get("away") or ft.get("away_goals")
                            else:
                                # L'API renvoie souvent le score avec deux-points (ex: "2:1")
                                score_str = str(ft).replace("-", ":").strip()
                                parts = score_str.split(":")
                                if len(parts) >= 2:
                                    if parts[0].strip().isdigit() and parts[1].strip().isdigit():
                                        hg = int(parts[0].strip())
                                        ag = int(parts[1].strip())

                            if hg is None or ag is None:
                                continue

                            kickoff = m.get("match_date") or m.get("date") or m.get("kickoff_utc")
                            if not kickoff:
                                continue
                            if isinstance(kickoff, str) and "T" not in kickoff:
                                kickoff = kickoff + "T00:00:00"

                            # ID unique pour éviter les doublons
                            slug = m.get("slug") or f"{league_key}-{home}-{away}-{kickoff[:10]}"
                            hash_obj = hashlib.md5(str(slug).encode())
                            numeric_hash = int(hash_obj.hexdigest(), 16) % (10**10)
                            match_id = 4_000_000_000 + numeric_hash

                            # Insertion dans PostgreSQL
                            display_name = FC_LEAGUE_DISPLAY_NAMES.get(code)
                            if not display_name:
                                print(f"⚠️ Code {code} absent de FC_LEAGUE_DISPLAY_NAMES — SKIP")
                                continue
                            c.execute("""
                                INSERT INTO matches 
                                (id, league, country, home, away, kickoff, status, home_goals, away_goals, updated_at)
                                VALUES (%s, %s, %s, %s, %s, %s, 'FINISHED', %s, %s, NOW())
                                ON CONFLICT (id) DO NOTHING
                            """, (
                                match_id, display_name, "International", 
                                home, away, kickoff, hg, ag
                            ))
                            total_inserted += 1
                        except Exception as e:
                            print(f"    Erreur sur le match {m.get('id')}: {e}")
                    
                    conn.commit()
                    c.close()
                    conn.close()
                    
            except Exception as e:
                print(f"  -> Exception pour {league_key} ({season}): {e}")
            
            # Pause pour respecter le quota (200 req/jour)
            await asyncio.sleep(5)

    print(f"=== IMPORTATION TERMINÉE : {total_inserted} matchs ajoutés en base ===")

@app.post("/admin/fix-league-names")
async def fix_league_names():
    try:
        conn = db()
        c = conn.cursor()
        
        # Dictionnaire de correspondance (clé API -> Nom Propre)
        mapping = {
            # Anciennes
            "japan1": "J1 League", "korea1": "K League 1",
            "china": "Chinese Super League", "saudi1": "Saudi Pro League",
            "brazil1": "Campeonato Brasileiro", "usa1": "Major League Soccer",
            # Nouvelles D2
            "cha": "Championship", "germany2": "2. Bundesliga",
            "italy2": "Serie B", "france2": "Ligue 2",
            "holland2": "Eerste Divisie", "portugal2": "Liga Portugal 2",
            "japan2": "J2 League", "brazil2": "Brasileirão Série B",
            "spain2": "LaLiga2", "korea2": "K League 2",
            # Féminines
            "wengland1": "Women's Super League",
            "wfrance1": "Premiere Ligue Women",
            "wgermany1": "Bundesliga Women",
            # Afrique
            "egypt": "Egyptian Premier League", "morocco": "Botola Pro",
            "algir1": "Ligue 1 Algeria",
        }
        
        total_updated = 0
        for key, name in mapping.items():
            c.execute("UPDATE matches SET league = %s WHERE league = %s", (name, key))
            total_updated += c.rowcount
            c.execute("UPDATE matches SET league = %s WHERE league = %s", (name, key.upper()))
            total_updated += c.rowcount
            
        conn.commit()
        c.close()
        conn.close()
        return {"status": "success", "message": f"{total_updated} matchs mis à jour avec les bons noms de ligues."}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/admin/cache-status")
def cache_status():
    conn = db()
    c = conn.cursor()
    c.execute("""
        SELECT cache_key, cached_at, expires_at,
               LENGTH(data) as size_bytes,
               (expires_at > NOW()) as valid
        FROM api_cache
        ORDER BY cached_at DESC
    """)
    rows = c.fetchall()
    c.close()
    conn.close()
    return {"count": len(rows), "entries": [dict(r) for r in rows]}


@app.post("/admin/clear-cache")
def clear_cache(prefix: str = ""):
    conn = db()
    c = conn.cursor()
    if prefix:
        c.execute("DELETE FROM api_cache WHERE cache_key LIKE %s", (prefix + "%",))
    else:
        c.execute("DELETE FROM api_cache")
    deleted = c.rowcount
    conn.commit()
    c.close()
    conn.close()
    return {"status": "success", "deleted": deleted, "prefix": prefix or "(all)"}

@app.get("/admin/safe-backtest")
def safe_backtest(days: int = 14):
    """
    Backteste UNIQUEMENT le ticket Safe sur N jours.
    Utilise la MÊME cascade que la production.
    Filtre : matchs FINISHED avec score, non-fallback.
    """
    today = date.today()
    total_days = 0
    days_with_matches = 0
    days_with_safe = 0
    safes_won = 0
    safes_lost = 0
    joint_probs = []
    cotes = []
    details = []

    for i in range(1, days + 1):
        day_str = (today - timedelta(days=i)).isoformat()
        total_days += 1

        conn = db()
        c = conn.cursor()
        c.execute(
            "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s "
            "AND status = 'FINISHED' "
            "AND home_goals IS NOT NULL "
            "AND away_goals IS NOT NULL "
            "AND (is_fallback = 0 OR is_fallback IS NULL)",
            (day_str,),
        )
        rows = c.fetchall()
        c.close()
        conn.close()

        if not rows:
            details.append({"date": day_str, "status": "no_matches"})
            continue
        days_with_matches += 1

        all_picks = []
        for r in rows:
            m = dict(r)
            try:
                all_picks.extend(_all_picks_for_match(m))
            except Exception:
                continue

        if len(all_picks) < 2:
            details.append({"date": day_str, "status": "no_picks"})
            continue

        all_picks = _split_picks_by_priority(all_picks)

        # ✅ Cascade (identique à la prod)
        safe = _build_safe_ticket_cascade(all_picks)

        if not safe:
            details.append({"date": day_str, "status": "no_safe"})
            continue

        safe_cote = _calc_total_cote(safe)
        joint = 1.0
        for p in safe:
            joint *= p["proba"]
        joint_probs.append(joint)
        cotes.append(safe_cote)

        match_map = {dict(r)["id"]: dict(r) for r in rows}
        pick_results = []
        all_won = True
        has_unknown = False

        for p in safe:
            match = match_map.get(p["match_id"])
            if not match:
                has_unknown = True
                pick_results.append({
                    "match": f"{p['home']} vs {p['away']}",
                    "market": p["market"], "result": "unknown",
                    "reason": "Match introuvable",
                })
                continue
            ev = _evaluate_pick(p, match)
            if ev["result"] == "pending":
                has_unknown = True
                pick_results.append({
                    "match": f"{p['home']} vs {p['away']}",
                    "market": p["market"], "result": "unknown",
                    "reason": ev["reason"],
                })
                continue
            if ev["result"] != "won":
                all_won = False
            pick_results.append({
                "match": f"{p['home']} vs {p['away']}",
                "market": p["market"], "proba": p["proba"], "cote": p["cote"],
                "result": ev["result"], "score": ev["current_score"],
            })

        if has_unknown:
            details.append({
                "date": day_str, "status": "unknown",
                "safe_cote": safe_cote, "joint_prob": round(joint, 4),
                "picks": pick_results,
            })
            continue

        days_with_safe += 1
        if all_won:
            safes_won += 1
        else:
            safes_lost += 1

        details.append({
            "date": day_str,
            "status": "won" if all_won else "lost",
            "safe_cote": safe_cote,
            "joint_prob": round(joint, 4),
            "picks": pick_results,
        })

    taux_reel = (safes_won / days_with_safe) if days_with_safe > 0 else 0
    joint_moy = (sum(joint_probs) / len(joint_probs)) if joint_probs else 0
    cote_moy = (sum(cotes) / len(cotes)) if cotes else 0
    ecart = (taux_reel - joint_moy) * 100

    if abs(ecart) < 10:
        calibration = "OK"
    elif ecart < 0:
        calibration = "SURESTIME"
    else:
        calibration = "SOUSESTIME"

    return {
        "period_days": days,
        "days_analyzed": total_days,
        "days_with_matches": days_with_matches,
        "days_with_safe": days_with_safe,
        "safes_won": safes_won,
        "safes_lost": safes_lost,
        "taux_reel_pct": round(taux_reel * 100, 2),
        "joint_prob_moy_pct": round(joint_moy * 100, 2),
        "cote_moy": round(cote_moy, 2),
        "ecart_pct": round(ecart, 2),
        "calibration": calibration,
        "logic": "production-aligned (cascade 4 niveaux)",
        "details": details,
    }
    
@app.get("/admin/tickets-backtest")
def tickets_backtest(days: int = 30):
    """
    Backteste les 4 tickets sur N jours avec la MÊME logique qu'en production.
    ⚠️  Utilise _build_all_tickets → aligné sur get_tickets.
    """
    today = date.today()
    results = {
        "safe":         {"wins": 0, "losses": 0, "unknown": 0, "joints": [], "cotes": []},
        "medium_short": {"wins": 0, "losses": 0, "unknown": 0, "joints": [], "cotes": []},
        "medium_long":  {"wins": 0, "losses": 0, "unknown": 0, "joints": [], "cotes": []},
        "risky":        {"wins": 0, "losses": 0, "unknown": 0, "joints": [], "cotes": []},
    }
    days_with_data = 0
    day_details = []

    for i in range(1, days + 1):
        day_str = (today - timedelta(days=i)).isoformat()

        conn = db()
        c = conn.cursor()
        c.execute(
            "SELECT * FROM matches WHERE SUBSTRING(kickoff, 1, 10) = %s "
            "AND status = 'FINISHED' "
            "AND home_goals IS NOT NULL "
            "AND away_goals IS NOT NULL",
            (day_str,),
        )
        rows = c.fetchall()
        c.close()
        conn.close()

        if not rows:
            continue
        days_with_data += 1

        all_picks = []
        for r in rows:
            m = dict(r)
            try:
                all_picks.extend(_all_picks_for_match(m))
            except Exception:
                continue

        if len(all_picks) < 2:
            continue

        # ✅ Snapshot AVANT priorité (comme en prod)
        all_picks_raw = list(all_picks)
        all_picks_priority = _split_picks_by_priority(all_picks)

        if not all_picks_priority:
            continue

        # ✅ MÊME fonction que la prod
        tickets = _build_all_tickets(all_picks_priority, all_picks_raw)
        safe = tickets["safe"]
        medium_short = tickets["medium_short"]
        medium_long = tickets["medium_long"]
        risky = tickets["risky"]

        match_map = {dict(r)["id"]: dict(r) for r in rows}

        def evaluate_ticket(picks, ticket_name):
            if not picks:
                return
            joint = 1.0
            for p in picks:
                joint *= p["proba"]
            results[ticket_name]["joints"].append(joint)
            results[ticket_name]["cotes"].append(_calc_total_cote(picks))

            all_won = True
            has_unknown = False
            for p in picks:
                match = match_map.get(p["match_id"])
                if not match:
                    has_unknown = True
                    continue
                ev = _evaluate_pick(p, match)
                if ev["result"] == "pending":
                    has_unknown = True
                    continue
                if ev["result"] != "won":
                    all_won = False

            if has_unknown:
                results[ticket_name]["unknown"] += 1
            elif all_won:
                results[ticket_name]["wins"] += 1
            else:
                results[ticket_name]["losses"] += 1

        evaluate_ticket(safe, "safe")
        evaluate_ticket(medium_short, "medium_short")
        evaluate_ticket(medium_long, "medium_long")
        evaluate_ticket(risky, "risky")

        day_details.append({
            "date": day_str,
            "safe_count": len(safe),
            "safe_cote": _calc_total_cote(safe) if safe else 0,
            "ms_count": len(medium_short),
            "ms_cote": _calc_total_cote(medium_short) if medium_short else 0,
            "ml_count": len(medium_long),
            "ml_cote": _calc_total_cote(medium_long) if medium_long else 0,
            "risky_count": len(risky),
            "risky_cote": _calc_total_cote(risky) if risky else 0,
        })

    output = {}
    for name, r in results.items():
        total = r["wins"] + r["losses"]
        taux_reel = (r["wins"] / total) if total > 0 else 0
        joint_moy = (sum(r["joints"]) / len(r["joints"])) if r["joints"] else 0
        cote_moy = (sum(r["cotes"]) / len(r["cotes"])) if r["cotes"] else 0
        ecart = (taux_reel - joint_moy) * 100

        if abs(ecart) < 10:
            cal = "OK"
        elif ecart < 0:
            cal = "SURESTIME"
        else:
            cal = "SOUSESTIME"

        output[name] = {
            "wins": r["wins"],
            "losses": r["losses"],
            "unknown": r["unknown"],
            "total_evaluable": total,
            "taux_reel_pct": round(taux_reel * 100, 2),
            "joint_prob_moy_pct": round(joint_moy * 100, 2),
            "cote_moy": round(cote_moy, 2),
            "ecart_pct": round(ecart, 2),
            "calibration": cal,
        }

    return {
        "period_days": days,
        "days_with_data": days_with_data,
        "logic": "production-aligned (_build_all_tickets)",
        "tickets": output,
        "daily_breakdown": day_details,
    }
    
# ===== RE-PRÉDICTION HISTORIQUE (AS-OF) =====
# ===== STATUT IMPORT XG BZZOIRO (niveau module, obligatoire) =====
_BZZOIRO_STATUS = {
    "running": False, "done": 0, "total": 0,
    "updated": 0, "not_found": 0, "errors": 0,
    "started_at": None, "finished_at": None,
}

_REPREDICT_STATUS = {"running": False, "done": 0, "total": 0, "errors": 0, "started_at": None}


@app.post("/admin/repredict-history")
async def repredict_history(background_tasks: BackgroundTasks, limit: int = 0):
    """Recalcule les prédictions sur les matchs FINISHED sans probas, en mode as-of."""
    if _REPREDICT_STATUS.get("running"):
        return {"status": "already_running", "progress": _REPREDICT_STATUS}
    background_tasks.add_task(run_repredict_history, limit)
    return {"status": "started", "message": "Vérifie les logs Render et GET /admin/repredict-status"}


@app.post("/admin/fetch-odds")
async def admin_fetch_odds(day: str = None):
    target = day or date.today().isoformat()
    n = await fetch_and_store_odds(target)
    return {"date": target, "odds_stored": n}

@app.get("/admin/repredict-status")
def repredict_status():
    return _REPREDICT_STATUS

@app.post("/admin/flag-scheduled-fallbacks")
async def flag_scheduled_fallbacks(background_tasks: BackgroundTasks):
    background_tasks.add_task(run_flag_scheduled_fallbacks)
    return {"status": "started", "message": "Marquage des fallbacks SCHEDULED en cours"}


async def run_flag_scheduled_fallbacks():
    conn = db(); c = conn.cursor()
    c.execute(
        "SELECT id, league, home, away, kickoff FROM matches "
        "WHERE status IN ('SCHEDULED', 'TIMED')"
    )
    rows = c.fetchall()
    c.close(); conn.close()

    print(f"=== Marquage fallbacks de {len(rows)} matchs SCHEDULED ===")
    updated = 0
    for r in rows:
        try:
            hs = compute_stats_from_history(r["home"], before_date=r["kickoff"])
            as_ = compute_stats_from_history(r["away"], before_date=r["kickoff"])
            is_fb = 1 if (
                not hs or not as_
                or hs["matches_played"] < 3
                or as_["matches_played"] < 3
            ) else 0

            conn = db(); c = conn.cursor()
            c.execute("UPDATE matches SET is_fallback = %s WHERE id = %s",
                      (is_fb, r["id"]))
            conn.commit(); c.close(); conn.close()
            updated += 1
        except Exception as e:
            print(f"Erreur {r.get('id')}: {e}")

    print(f"=== {updated} matchs SCHEDULED marqués ===")

async def flag_scheduled_fallbacks_job():
    """Wrapper pour le scheduler. S'exécute après chaque daily_pipeline."""
    try:
        print("=== Marquage automatique des fallbacks SCHEDULED ===")
        await run_flag_scheduled_fallbacks()
    except Exception as e:
        print(f"Erreur flag_scheduled_fallbacks_job: {e}")

async def run_repredict_history(limit: int = 0):
    global _REPREDICT_STATUS
    _REPREDICT_STATUS = {
        "running": True, "done": 0, "total": 0, "errors": 0,
        "started_at": datetime.now().isoformat(),
    }
    
    conn = db()
    c = conn.cursor()
    q = ("SELECT id, league, home, away, kickoff FROM matches "
         "WHERE status = 'FINISHED' "
         "AND home_goals IS NOT NULL AND away_goals IS NOT NULL "
         "AND home_win IS NULL "
         "ORDER BY kickoff ASC")
    if limit > 0:
        q += f" LIMIT {int(limit)}"
    c.execute(q)
    rows = c.fetchall()
    c.close()
    conn.close()

    _REPREDICT_STATUS["total"] = len(rows)
    print(f"=== Re-prédiction as-of de {len(rows)} matchs ===")

    for idx, r in enumerate(rows):
        try:
            league_name = r["league"] or ""
            code = LEAGUE_NAME_TO_CODE.get(league_name, "")
            before_date = r["kickoff"]

            hs = compute_stats_from_history(r["home"], before_date=before_date)
            as_ = compute_stats_from_history(r["away"], before_date=before_date)
            is_fallback = 1 if (
                not hs or not as_
                or hs["matches_played"] < 3
                or as_["matches_played"] < 3
            ) else 0
            hx, ax = calc_expected_goals_v2e(code, r["home"], r["away"], before_date=before_date)
            pred = predict_all_markets(hx, ax)
            ext = predict_extended_markets(
                hx, ax,
                pred["home_win"], pred["draw"], pred["away_win"]
            )

            conn = db()
            c = conn.cursor()
            c.execute("""
                UPDATE matches SET
                    home_win=%s, draw=%s, away_win=%s,
                    over_15=%s, under_15=%s, over_25=%s, under_25=%s,
                    over_35=%s, under_35=%s, over_45=%s, under_45=%s,
                    btts_yes=%s, btts_no=%s, first_half_goal=%s,
                    handicap_home_1=%s, handicap_away_1=%s,
                    dc_1x=%s, dc_12=%s, dc_x2=%s, dnb_home=%s, dnb_away=%s,
                    over_05=%s, under_05=%s, btts_over_25=%s, btts_under_35=%s,
                    handicap_home_minus1=%s, handicap_away_minus1=%s,
                    handicap_home_plus1=%s, handicap_away_plus1=%s,
                    handicap_home_minus2=%s, handicap_away_minus2=%s,
                    first_half_over_15=%s, exact_scores=%s,
                    home_scores=%s, away_scores=%s,
                    home_xg=%s, away_xg=%s, total_xg=%s, confidence=%s, is_fallback=%s,
                    updated_at = NOW()::text
                WHERE id=%s
            """, (
                pred["home_win"], pred["draw"], pred["away_win"],
                pred["over_15"], pred["under_15"], pred["over_25"], pred["under_25"],
                pred["over_35"], pred["under_35"], pred["over_45"], pred["under_45"],
                pred["btts_yes"], pred["btts_no"], pred["first_half_goal"],
                pred["handicap_home_1"], pred["handicap_away_1"],
                ext["dc_1x"], ext["dc_12"], ext["dc_x2"], ext["dnb_home"], ext["dnb_away"],
                ext["over_05"], ext["under_05"], ext["btts_over_25"], ext["btts_under_35"],
                ext["handicap_home_minus1"], ext["handicap_away_minus1"],
                ext["handicap_home_plus1"], ext["handicap_away_plus1"],
                ext["handicap_home_minus2"], ext["handicap_away_minus2"],
                ext["first_half_over_15"], ext["exact_scores"],
                ext["home_scores"], ext["away_scores"],
                pred["home_xg"], pred["away_xg"], pred["total_xg"], pred["confidence"], int(is_fallback),
                r["id"],
            ))
            rows_updated = c.rowcount
            conn.commit()
            c.close()
            conn.close()

            if rows_updated > 0:
                _REPREDICT_STATUS["done"] += 1
            else:
                _REPREDICT_STATUS["errors"] += 1
                if _REPREDICT_STATUS["errors"] <= 10:
                    print(f"UPDATE 0 ligne pour id={r['id']} ({r['home']} vs {r['away']})")

            if (idx + 1) % 500 == 0:
                print(f"  {idx + 1}/{len(rows)} matchs traités...")
        except Exception as e:
            _REPREDICT_STATUS["errors"] += 1
            if _REPREDICT_STATUS["errors"] <= 10:
                print(f"Erreur match {r.get('id')}: {e}")

    _REPREDICT_STATUS["running"] = False
    _REPREDICT_STATUS["finished_at"] = datetime.now().isoformat()
    print(f"=== Re-prédiction terminée : {_REPREDICT_STATUS['done']} OK, {_REPREDICT_STATUS['errors']} erreurs ===")

@app.post("/admin/import-bzzoiro-xg")
async def import_bzzoiro_xg(background_tasks: BackgroundTasks, limit: int = 200):
    background_tasks.add_task(run_import_bzzoiro_xg, limit)
    return {"status": "started", "message": f"Import xG Bzzoiro pour {limit} matchs"}

@app.get("/admin/bzzoiro-status")
def bzzoiro_status():
    st = globals().get("_BZZOIRO_STATUS")
    if st is None:
        return {"ok": False, "error": "_BZZOIRO_STATUS non initialisé"}
    return {"ok": True, "status": st}

async def run_import_bzzoiro_xg(limit: int = 200):
    global _BZZOIRO_STATUS
    _BZZOIRO_STATUS = {"running": True, "done": 0, "total": 0, "updated": 0, "not_found": 0, "errors": 0}

    try:
        conn = db(); c = conn.cursor()
        c.execute("""
            SELECT id, home, away, kickoff, league,
                   SUBSTRING(kickoff, 1, 10) as match_date
            FROM matches
            WHERE status = 'FINISHED'
              AND home_goals IS NOT NULL
              AND xg_home_real IS NULL
            ORDER BY kickoff DESC
            LIMIT %s
        """, (limit,))
        rows = c.fetchall()
        c.close(); conn.close()

        _BZZOIRO_STATUS["total"] = len(rows)
        print(f"=== Import xG Bzzoiro pour {len(rows)} matchs ===")

        if not rows:
            return

        from collections import defaultdict
        from datetime import datetime, timedelta
        by_date = defaultdict(list)
        for r in rows:
            by_date[r["match_date"]].append(r)

        print(f"   {len(by_date)} dates distinctes à traiter")

        headers = {"Authorization": f"Token {BZZOIRO_API_KEY}"}

        # ✅ FIX : fetch J-1, J, J+1 pour couvrir le décalage UTC
        async with httpx.AsyncClient(timeout=20) as client:
            for date_str, date_rows in sorted(by_date.items(), reverse=True):
                try:
                    # Calcul des 3 dates autour
                    d = datetime.strptime(date_str, "%Y-%m-%d").date()
                    d_minus = (d - timedelta(days=1)).isoformat()
                    d_plus  = (d + timedelta(days=1)).isoformat()

                    r = await client.get(
                        f"{BZZOIRO_BASE_URL}/events/",
                        headers=headers,
                        params={"date_from": d_minus, "date_to": d_plus, "limit": 500}
                    )
                    if r.status_code != 200:
                        print(f"   {date_str}: HTTP {r.status_code}")
                        _BZZOIRO_STATUS["done"] += len(date_rows)
                        continue

                    events = r.json().get("results", [])
                    print(f"   {date_str}: {len(events)} events Bzzoiro (±1j), {len(date_rows)} matchs à matcher")

                    for row in date_rows:
                        # ✅ threshold 0.75 → 0.70 (plus permissif)
                        event_id = _best_match(row["home"], row["away"], events, threshold=0.70)
                        if not event_id:
                            _BZZOIRO_STATUS["not_found"] += 1
                            _BZZOIRO_STATUS["done"] += 1
                            continue

                        home_xg, away_xg = await fetch_bzzoiro_xg(event_id)
                        if home_xg is None or away_xg is None:
                            _BZZOIRO_STATUS["not_found"] += 1
                            _BZZOIRO_STATUS["done"] += 1
                            continue

                        conn = db(); c = conn.cursor()
                        c.execute(
                            "UPDATE matches SET xg_home_real = %s, xg_away_real = %s, source_primary = 'bzzoiro' WHERE id = %s",
                            (round(float(home_xg), 3), round(float(away_xg), 3), row["id"])
                        )
                        conn.commit(); c.close(); conn.close()

                        _BZZOIRO_STATUS["updated"] += 1
                        _BZZOIRO_STATUS["done"] += 1
                        await asyncio.sleep(0.1)

                    print(f"   {date_str}: OK={_BZZOIRO_STATUS['updated']} not_found={_BZZOIRO_STATUS['not_found']}")
                    await asyncio.sleep(0.3)

                except Exception as e:
                    print(f"   Erreur date {date_str}: {e}")
                    _BZZOIRO_STATUS["errors"] += 1

        print(f"=== Import terminé: OK={_BZZOIRO_STATUS['updated']} not_found={_BZZOIRO_STATUS['not_found']} errors={_BZZOIRO_STATUS['errors']} ===")

    except Exception as e:
        print(f"=== CRASH import Bzzoiro: {e} ===")
        import traceback
        traceback.print_exc()
    finally:
        _BZZOIRO_STATUS["running"] = False

# ===== SYNC HT_GOALS (backfill half-time scores) =====

_HT_SYNC_STATUS = {"running": False, "done": 0, "total": 0, "updated": 0, "not_found": 0, "errors": 0}

# ===== ENRICH UECL TIMES (via Bzzoiro) =====

_UEWL_ENRICH_STATUS = {"running": False, "updated": 0, "not_found": 0}

@app.post("/admin/enrich-uecl-times")
async def enrich_uecl_times(background_tasks: BackgroundTasks):
    """Enrichit les 36 matchs Conference League à 00:00 via Bzzoiro."""
    if _UEWL_ENRICH_STATUS.get("running"):
        return {"status": "already_running", "progress": _UEWL_ENRICH_STATUS}
    background_tasks.add_task(run_enrich_uecl_times)
    return {"status": "started"}

@app.get("/admin/enrich-uecl-status")
def enrich_uecl_status():
    return _UEWL_ENRICH_STATUS


async def run_enrich_uecl_times():
    global _UEWL_ENRICH_STATUS
    _UEWL_ENRICH_STATUS = {"running": True, "updated": 0, "not_found": 0}

    try:
        # 1. Récupère les 36 matchs UECL à 00:00
        conn = db(); c = conn.cursor()
        c.execute("""
            SELECT id, home, away, SUBSTRING(kickoff, 1, 10) as match_date
            FROM matches
            WHERE status IN ('SCHEDULED', 'TIMED')
              AND league = 'Conference League'
              AND kickoff LIKE '%T00:00:00'
              AND id >= 1000000000 AND id < 2000000000
        """)
        rows = c.fetchall()
        c.close(); conn.close()

        print(f"=== Enrich UECL : {len(rows)} matchs à enrichir ===")
        if not rows:
            return

        # 2. Group par date
        from collections import defaultdict
        by_date = defaultdict(list)
        for r in rows:
            by_date[r["match_date"]].append(r)

        headers = {"Authorization": f"Token {BZZOIRO_API_KEY}"}

        async with httpx.AsyncClient(timeout=20) as client:
            for d, date_rows in sorted(by_date.items(), reverse=True):
                from datetime import datetime as dt
                d_obj = dt.strptime(d, "%Y-%m-%d").date()

                # ±1j pour couvrir fuseau UTC
                r = await client.get(
                    f"{BZZOIRO_BASE_URL}/events/",
                    headers=headers,
                    params={
                        "date_from": (d_obj - timedelta(days=1)).isoformat(),
                        "date_to": (d_obj + timedelta(days=1)).isoformat(),
                        "limit": 300
                    }
                )
                if r.status_code != 200:
                    print(f"   {d}: Bzzoiro HTTP {r.status_code}")
                    continue

                events = r.json().get("results", [])
                print(f"   {d}: {len(events)} events Bzzoiro pour {len(date_rows)} matchs UECL")

                for row in date_rows:
                    home_norm = _normalize_team(row["home"])
                    away_norm = _normalize_team(row["away"])
                    best_score = 0.0
                    best_ev = None
                    for ev in events:
                        ev_home = _normalize_team(ev.get("home_team", ""))
                        ev_away = _normalize_team(ev.get("away_team", ""))
                        score = (_fuzzy_match(home_norm, ev_home) + _fuzzy_match(away_norm, ev_away)) / 2
                        if score > best_score:
                            best_score = score
                            best_ev = ev

                    if not best_ev or best_score < 0.75:
                        _UEWL_ENRICH_STATUS["not_found"] += 1
                        continue

                    ev_start = (best_ev.get("start_time") 
                                or best_ev.get("date") 
                                or best_ev.get("utc_date"))
                    if not ev_start or "T" not in str(ev_start):
                        _UEWL_ENRICH_STATUS["not_found"] += 1
                        continue

                    conn = db(); c = conn.cursor()
                    c.execute("UPDATE matches SET kickoff = %s WHERE id = %s", 
                              (ev_start, row["id"]))
                    conn.commit(); c.close(); conn.close()
                    _UEWL_ENRICH_STATUS["updated"] += 1
                    await asyncio.sleep(0.1)

                await asyncio.sleep(0.3)

        print(f"=== Enrich UECL terminée : updated={_UEWL_ENRICH_STATUS['updated']}, "
              f"not_found={_UEWL_ENRICH_STATUS['not_found']} ===")

    except Exception as e:
        print(f"=== CRASH enrich_uecl_times: {e} ===")
        import traceback; traceback.print_exc()
    finally:
        _UEWL_ENRICH_STATUS["running"] = False

@app.post("/admin/sync-ht-goals")
async def sync_ht_goals(background_tasks: BackgroundTasks, days: int = 60):
    """Backfill des ht_goals pour les matchs FINISHED qui n'en ont pas, via API FD."""
    if _HT_SYNC_STATUS.get("running"):
        return {"status": "already_running", "progress": _HT_SYNC_STATUS}
    background_tasks.add_task(run_sync_ht_goals, days)
    return {"status": "started", "message": f"Sync ht_goals sur {days} jours"}

@app.get("/admin/sync-ht-status")
def sync_ht_status():
    return _HT_SYNC_STATUS

@app.post("/admin/snapshot-tickets")
async def admin_snapshot_tickets(background_tasks: BackgroundTasks, days: int = 7):
    """Capture les tickets pour les N derniers jours (rattrapage)."""
    background_tasks.add_task(run_snapshot_tickets, days)
    return {"status": "started", "days": days}


async def run_snapshot_tickets(days: int = 7):
    today = date.today()
    for i in range(1, days + 1):
        day_str = (today - timedelta(days=i)).isoformat()
        try:
            # On appelle get_tickets (qui snapshot auto)
            result = await get_tickets(day_str)
            if result and not result.get("error"):
                n = sum(1 for k in ["safe", "medium_short", "medium_long", "risky"]
                        if result.get(k, {}).get("count", 0) > 0)
                print(f"  {day_str}: {n} tickets snapshottés")
            else:
                print(f"  {day_str}: {result.get('error', 'inconnu')}")
        except Exception as e:
            print(f"  {day_str}: erreur {e}")

@app.get("/tickets-history/{day}")
def get_tickets_history(day: str):
    """Retourne les tickets snapshottés d'un jour avec évaluation à jour."""
    conn = db(); c = conn.cursor()
    c.execute("""
        SELECT * FROM tickets_history
        WHERE ticket_date = %s
        ORDER BY ticket_type
    """, (day,))
    rows = c.fetchall()
    c.close(); conn.close()
    
    if not rows:
        return {"error": "Aucun ticket enregistré pour cette date", "date": day}
    
    # Récupère les matchs pour évaluer les picks
    match_ids = set()
    tickets_data = {}
    for r in rows:
        picks = r["picks"] if isinstance(r["picks"], list) else json.loads(r["picks"])
        tickets_data[r["ticket_type"]] = {
            "total_cote": r["total_cote"],
            "joint_prob": r["joint_prob"],
            "count": r["count"],
            "fallback_count": r["fallback_count"],
            "picks": picks,
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        for p in picks:
            match_ids.add(p.get("match_id"))
    
    # Charge les matchs actuels
    match_map = {}
    if match_ids:
        conn = db(); c = conn.cursor()
        c.execute("SELECT * FROM matches WHERE id = ANY(%s)", (list(match_ids),))
        for row in c.fetchall():
            match_map[row["id"]] = dict(row)
        c.close(); conn.close()
    
    # Évalue chaque ticket à la volée
    for ticket_type, t in tickets_data.items():
        won_count = 0
        lost_count = 0
        pending_count = 0
        evaluated_picks = []
        for p in t["picks"]:
            m = match_map.get(p.get("match_id"))
            if not m:
                ev = {"result": "pending", "reason": "Match introuvable", "current_score": None}
            else:
                ev = _evaluate_pick(p, m)
            
            p_eval = dict(p)
            p_eval["result"] = ev["result"]
            p_eval["reason"] = ev["reason"]
            p_eval["current_score"] = ev["current_score"]
            evaluated_picks.append(p_eval)
            
            if ev["result"] == "won":
                won_count += 1
            elif ev["result"] == "lost":
                lost_count += 1
            else:
                pending_count += 1
        
        # Résultat global
        if lost_count > 0:
            result = "lost"
        elif pending_count > 0:
            result = "pending"
        elif won_count == len(t["picks"]) and len(t["picks"]) > 0:
            result = "won"
        else:
            result = "pending"
        
        t["result"] = result
        t["won_count"] = won_count
        t["lost_count"] = lost_count
        t["pending_count"] = pending_count
        t["picks"] = evaluated_picks
    
    return {
        "date": day,
        "tickets": tickets_data,
        "summary": {
            "safe": tickets_data.get("safe", {}).get("result", "absent"),
            "medium_short": tickets_data.get("medium_short", {}).get("result", "absent"),
            "medium_long": tickets_data.get("medium_long", {}).get("result", "absent"),
            "risky": tickets_data.get("risky", {}).get("result", "absent"),
        }
    }

@app.get("/tickets-stats")
def get_tickets_stats(from_date: str = None, to_date: str = None, ticket_type: str = None):
    """
    Statistiques agrégées sur une période.
    Ex: GET /tickets-stats?from_date=2026-12-01&to_date=2026-12-15
    """
    if not from_date:
        from_date = (date.today() - timedelta(days=30)).isoformat()
    if not to_date:
        to_date = date.today().isoformat()
    
    conn = db(); c = conn.cursor()
    query = """
        SELECT * FROM tickets_history
        WHERE ticket_date BETWEEN %s AND %s
    """
    params = [from_date, to_date]
    if ticket_type:
        query += " AND ticket_type = %s"
        params.append(ticket_type)
    query += " ORDER BY ticket_date DESC, ticket_type"
    
    c.execute(query, tuple(params))
    rows = c.fetchall()
    c.close(); conn.close()
    
    if not rows:
        return {"error": "Aucun ticket trouvé sur cette période", "period": {"from": from_date, "to": to_date}}
    
    # Charge tous les matchs nécessaires
    match_ids = set()
    for r in rows:
        picks = r["picks"] if isinstance(r["picks"], list) else json.loads(r["picks"])
        for p in picks:
            match_ids.add(p.get("match_id"))
    
    match_map = {}
    if match_ids:
        conn = db(); c = conn.cursor()
        c.execute("SELECT * FROM matches WHERE id = ANY(%s)", (list(match_ids),))
        for row in c.fetchall():
            match_map[row["id"]] = dict(row)
        c.close(); conn.close()
    
    # Stats par type
    stats = {}
    for r in rows:
        tt = r["ticket_type"]
        if tt not in stats:
            stats[tt] = {"total": 0, "won": 0, "lost": 0, "pending": 0,
                         "joint_probs": [], "cotes": [], "details": []}
        
        picks = r["picks"] if isinstance(r["picks"], list) else json.loads(r["picks"])
        
        won_c = lost_c = pending_c = 0
        for p in picks:
            m = match_map.get(p.get("match_id"))
            if not m:
                pending_c += 1
                continue
            ev = _evaluate_pick(p, m)
            if ev["result"] == "won":
                won_c += 1
            elif ev["result"] == "lost":
                lost_c += 1
            else:
                pending_c += 1
        
        if lost_c > 0:
            result = "lost"
            stats[tt]["lost"] += 1
        elif pending_c > 0:
            result = "pending"
            stats[tt]["pending"] += 1
        elif won_c == len(picks) and len(picks) > 0:
            result = "won"
            stats[tt]["won"] += 1
        else:
            result = "pending"
            stats[tt]["pending"] += 1
        
        stats[tt]["total"] += 1
        if r["joint_prob"]:
            stats[tt]["joint_probs"].append(r["joint_prob"])
        if r["total_cote"]:
            stats[tt]["cotes"].append(r["total_cote"])
        stats[tt]["details"].append({
            "date": r["ticket_date"],
            "result": result,
            "total_cote": r["total_cote"],
            "count": r["count"],
            "fallback_count": r["fallback_count"],
        })
    
    # Calcule les taux
    output = {}
    for tt, s in stats.items():
        evaluable = s["won"] + s["lost"]
        taux_reel = (s["won"] / evaluable * 100) if evaluable > 0 else 0
        joint_moy = (sum(s["joint_probs"]) / len(s["joint_probs"]) * 100) if s["joint_probs"] else 0
        cote_moy = (sum(s["cotes"]) / len(s["cotes"])) if s["cotes"] else 0
        
        output[tt] = {
            "total": s["total"],
            "won": s["won"],
            "lost": s["lost"],
            "pending": s["pending"],
            "evaluable": evaluable,
            "taux_reel_pct": round(taux_reel, 2),
            "joint_prob_moy_pct": round(joint_moy, 2),
            "cote_moy": round(cote_moy, 2),
            "ecart_pct": round(taux_reel - joint_moy, 2),
            "details": sorted(s["details"], key=lambda x: x["date"], reverse=True),
        }
    
    return {
        "period": {"from": from_date, "to": to_date},
        "ticket_type_filter": ticket_type or "all",
        "stats": output,
    }


async def run_sync_ht_goals(days: int = 60):
    global _HT_SYNC_STATUS
    # ✅ Guard : empêche le sync si le pipeline tourne
    if _PIPELINE_RUNNING:
        print("=== Sync ht_goals SKIP : pipeline en cours ===")
        _HT_SYNC_STATUS = {"running": False, "error": "pipeline_running"}
        return
    _HT_SYNC_STATUS = {"running": True, "done": 0, "total": 0, "updated": 0, "not_found": 0, "errors": 0}

    try:
        # 1. Compter les matchs à backfiller
        since = (date.today() - timedelta(days=days)).isoformat()
        conn = db(); c = conn.cursor()
        c.execute("""
            SELECT COUNT(*) as nb FROM matches
            WHERE status = 'FINISHED'
              AND home_goals IS NOT NULL
              AND ht_home_goals IS NULL
              AND SUBSTRING(kickoff, 1, 10) >= %s
              AND id < 1000000
        """, (since,))
        total = c.fetchone()["nb"]
        c.close(); conn.close()

        _HT_SYNC_STATUS["total"] = total
        print(f"=== Sync ht_goals : {total} matchs FD à backfiller sur {days}j ===")

        if total == 0:
            return

        # 2. Fetch par compétition (groupé par code FD)
        for code in COMPETITIONS:
            if code in ["WC", "EC"]:
                continue  # pas de matchs tous les jours

            url = BASE_URL + "/competitions/" + code + "/matches"
            params = {"dateFrom": since, "dateTo": date.today().isoformat(), "status": "FINISHED"}

            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    r = await client.get(url, headers=HEADERS, params=params)
                    increment_count()

                    if r.status_code != 200:
                        print(f"  {code}: HTTP {r.status_code}")
                        continue

                    matches = r.json().get("matches", [])
                    print(f"  {code}: {len(matches)} matchs FD FINISHED")

                    conn = db(); c = conn.cursor()
                    for m in matches:
                        try:
                            ht_h = m.get("score", {}).get("halfTime", {}).get("home")
                            ht_a = m.get("score", {}).get("halfTime", {}).get("away")

                            if ht_h is None or ht_a is None:
                                _HT_SYNC_STATUS["not_found"] += 1
                                _HT_SYNC_STATUS["done"] += 1
                                continue

                            c.execute("""
                                UPDATE matches
                                SET ht_home_goals = %s, ht_away_goals = %s
                                WHERE id = %s
                                  AND ht_home_goals IS NULL
                            """, (ht_h, ht_a, m["id"]))

                            if c.rowcount > 0:
                                _HT_SYNC_STATUS["updated"] += 1
                            else:
                                _HT_SYNC_STATUS["not_found"] += 1
                            _HT_SYNC_STATUS["done"] += 1
                        except Exception as e:
                            _HT_SYNC_STATUS["errors"] += 1
                            print(f"    Erreur match {m.get('id')}: {e}")

                    conn.commit(); c.close(); conn.close()

            except Exception as e:
                print(f"  Erreur {code}: {e}")
                _HT_SYNC_STATUS["errors"] += 1

            await asyncio.sleep(7)  # quota FD 10 req/min

        print(f"=== Sync ht_goals terminée : "
              f"updated={_HT_SYNC_STATUS['updated']} "
              f"not_found={_HT_SYNC_STATUS['not_found']} "
              f"errors={_HT_SYNC_STATUS['errors']} ===")

    except Exception as e:
        print(f"=== CRASH sync_ht_goals: {e} ===")
        import traceback
        traceback.print_exc()
    finally:
        _HT_SYNC_STATUS["running"] = False

@app.get("/debug/raw-payloads")
async def debug_raw_payloads():
    """Affiche les payloads bruts (1 sample) par source pour diagnostiquer les dates/heures."""
    out = {}
    
    # --- Zafronix MLS ---
    try:
        headers = {"X-API-Key": ZAFRONIX_API_KEY}
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{ZAFRONIX_BASE_URL_MLS}/matches", headers=headers, params={"season": 2025})
            data = r.json()
            events = data if isinstance(data, list) else (data.get("matches") or data.get("data") or [])
            out["zafronix_mls"] = {
                "status_code": r.status_code,
                "sample_keys": list(events[0].keys()) if events else [],
                "sample_date_fields": {
                    k: events[0].get(k) for k in ["utcDate", "kickoffUtc", "date", "dateEvent", 
                                                    "time", "strTime", "startTime", "kickoffTime", 
                                                    "eventTime", "kickoff_time"]
                } if events else {}
            }
    except Exception as e:
        out["zafronix_mls"] = {"error": str(e)}
    
    # --- Goal API ARG ---
    try:
        headers = {"Authorization": f"Bearer {GOAL_API_KEY}"}
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{GOAL_API_BASE_URL}/leagues/{GOAL_API_LEAGUES['ARG']}/fixtures",
                                  headers=headers, params={"limit": 1})
            data = r.json()
            fixtures = data.get("data", [])
            if isinstance(fixtures, dict):
                fixtures = fixtures.get("fixtures", [])
            out["goal_api_arg"] = {
                "status_code": r.status_code,
                "sample_keys": list(fixtures[0].keys()) if fixtures else [],
                "sample_date_fields": {
                    k: fixtures[0].get(k) for k in ["kickoffUtc", "kickoffUtcDate", "matchDate",
                                                     "startTime", "kickoffTime", "time"]
                } if fixtures else {}
            }
    except Exception as e:
        out["goal_api_arg"] = {"error": str(e)}
    
    return out

@app.get("/debug/fc-leagues")
async def debug_fc_leagues():
    headers = {"Authorization": f"Bearer {FC_API_KEY}"}
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{FC_BASE_URL}/leagues/", headers=headers)
        return r.json()

@app.post("/admin/sync-recent-days")
async def admin_sync_recent_days(background_tasks: BackgroundTasks, days: int = 3):
    """Force le sync backward (utile pour rattrapage manuel)."""
    background_tasks.add_task(sync_recent_days, days)
    return {"status": "started", "days_back": days}

@app.post("/admin/sync-odds")
async def admin_sync_odds(background_tasks: BackgroundTasks, days_ahead: int = 3, force: bool = True):
    background_tasks.add_task(sync_bookmaker_odds, days_ahead, 48, force)
    return {"status": "started", "days_ahead": days_ahead, "force": force}

@app.post("/admin/sync-btts-odds")
async def admin_sync_btts_odds(background_tasks: BackgroundTasks, days_ahead: int = 3, force: bool = True):
    background_tasks.add_task(sync_btts_odds, days_ahead, 48, force)
    return {"status": "started", "days_ahead": days_ahead, "force": force}
    
@app.get("/debug/uecl-vs-bzzoiro")
async def debug_uecl_vs_bzzoiro():
    """Compare les 36 matchs UECL à 00:00 avec ce que Bzzoiro retourne."""
    out = {"uecl_matches": [], "bzzoiro_events": [], "matching_scores": []}
    
    # 1. Récupère les matchs UECL
    conn = db(); c = conn.cursor()
    c.execute("""
        SELECT id, home, away, SUBSTRING(kickoff, 1, 10) as match_date
        FROM matches
        WHERE status IN ('SCHEDULED', 'TIMED')
          AND league = 'Conference League'
          AND kickoff LIKE '%T00:00:00'
          AND id >= 1000000000 AND id < 2000000000
        ORDER BY kickoff ASC
        LIMIT 5
    """)
    rows = c.fetchall()
    c.close(); conn.close()
    
    out["uecl_matches"] = [dict(r) for r in rows]
    if not rows:
        return out
    
    # 2. Fetch Bzzoiro pour la 1ère date
    first_date = rows[0]["match_date"]
    from datetime import datetime as dt
    d_obj = dt.strptime(first_date, "%Y-%m-%d").date()
    
    headers = {"Authorization": f"Token {BZZOIRO_API_KEY}"}
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(
            f"{BZZOIRO_BASE_URL}/events/",
            headers=headers,
            params={
                "date_from": (d_obj - timedelta(days=2)).isoformat(),
                "date_to": (d_obj + timedelta(days=2)).isoformat(),
                "limit": 500
            }
        )
        if r.status_code != 200:
            return {"error": f"Bzzoiro HTTP {r.status_code}"}
        
        events = r.json().get("results", [])
        
        # Filtre les events UECL
        uecl_events = [e for e in events if "conference" in (e.get("competition") or e.get("league") or "").lower()]
        out["bzzoiro_events"] = [
            {
                "id": e.get("id"),
                "home_team": e.get("home_team"),
                "away_team": e.get("away_team"),
                "date": e.get("date"),
                "start_time": e.get("start_time"),
                "competition": e.get("competition") or e.get("league")
            }
            for e in (uecl_events if uecl_events else events[:10])
        ]
    
    # 3. Calcule les scores de fuzzy matching pour chaque match
    for row in rows:
        home_norm = _normalize_team(row["home"])
        away_norm = _normalize_team(row["away"])
        best_score = 0.0
        best_match = None
        for ev in events:
            ev_home = _normalize_team(ev.get("home_team", ""))
            ev_away = _normalize_team(ev.get("away_team", ""))
            score = (_fuzzy_match(home_norm, ev_home) + _fuzzy_match(away_norm, ev_away)) / 2
            if score > best_score:
                best_score = score
                best_match = {
                    "bzzoiro_home": ev.get("home_team"),
                    "bzzoiro_away": ev.get("away_team"),
                    "start_time": ev.get("start_time"),
                    "date": ev.get("date")
                }
        out["matching_scores"].append({
            "uecl": f"{row['home']} vs {row['away']}",
            "best_score": round(best_score, 3),
            "best_match": best_match
        })
    
    return out

@app.get("/debug/fc-results-test")
async def debug_fc_results_test(league_key: str = "saudi1"):
    """Teste /results/ endpoint avec différents formats de season."""
    today = date.today()
    year = today.year
    if today.month < 7:
        year -= 1
    
    url = f"{FC_BASE_URL}/leagues/{league_key}/results/"
    headers = {"Authorization": f"Bearer {FC_API_KEY}"} if FC_API_KEY else {}
    
    results = {}
    for label, season in [("int", year), ("str_year", str(year)), ("str_range", f"{year}-{year+1}")]:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get(url, headers=headers, params={"season": season})
                data = r.json() if r.status_code == 200 else {}
                matches = data if isinstance(data, list) else (data.get("matches") or [])
                results[label] = {
                    "status": r.status_code,
                    "season_sent": season,
                    "count": len(matches),
                    "sample": matches[:2] if matches else []
                }
        except Exception as e:
            results[label] = {"error": str(e)}
    return results
