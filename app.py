import csv
import io
import json
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="skinfluenced | rule-based care",
    page_icon="✨",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# Malaysia Time (UTC+8) & Local Fallback Path
MYT = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
HISTORY_FILE = BASE_DIR / "testing_history.json"


def get_secret(name, default=None):
    try:
        return st.secrets[name]
    except Exception:
        return default


def get_admin_passcode():
    return get_secret("ADMIN_PASSCODE", "12345678")


def _supabase_config():
    url = (get_secret("SUPABASE_URL", "") or "").strip().rstrip("/")
    key = (get_secret("SUPABASE_KEY", "") or "").strip()
    return url, key


def _supabase_headers(key, extra=None):
    headers = {
        "apikey": key,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "skinfluenced-server/1.0",
    }
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    if extra:
        headers.update(extra)
    return headers


def load_test_history():
    url, key = _supabase_config()
    if url and key:
        endpoint = f"{url}/rest/v1/testing_history?select=*&order=id.asc"
        req = urllib.request.Request(endpoint, headers=_supabase_headers(key), method="GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
                st.session_state["db_status"] = ("Supabase Cloud DB", None)
                return rows if isinstance(rows, list) else []
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            st.session_state["db_status"] = ("Supabase Error", f"HTTP {exc.code}: {detail or exc.reason}")
            return []
        except Exception as exc:
            st.session_state["db_status"] = ("Supabase Error", str(exc))
            return []

    st.session_state["db_status"] = ("Local JSON", None)
    if not HISTORY_FILE.exists():
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def clear_test_history():
    url, key = _supabase_config()
    if url and key:
        endpoint = f"{url}/rest/v1/testing_history?id=gt.0"
        req = urllib.request.Request(endpoint, headers=_supabase_headers(key), method="DELETE")
        try:
            with urllib.request.urlopen(req, timeout=10):
                st.session_state["db_status"] = ("Supabase Cloud DB", None)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            st.session_state["db_status"] = ("Supabase Error", f"HTTP {exc.code}: {detail or exc.reason}")
        except Exception as exc:
            st.session_state["db_status"] = ("Supabase Error", str(exc))
        return

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump([], f, indent=2, ensure_ascii=False)


def log_test_submission(user_data, inferred_facts, fired_rules):
    concern = user_data.get("concern", "")
    concern_subtype = (
        user_data.get("internal_type", "—")
        if concern in ("Acne", "Dark Circles")
        else "—"
    )
    clean_name = (user_data.get("user_name") or "").strip() or "Anonymous"
    entry = {
        "user_name": clean_name,
        "timestamp": datetime.now(MYT).strftime("%Y-%m-%d %H:%M:%S"),
        "age_group": user_data.get("age_group", ""),
        "skin_type": user_data.get("skin_type", ""),
        "skin_subtype": user_data.get("skin_subtype", ""),
        "sensitivity": user_data.get("sensitivity", ""),
        "concern": concern,
        "concern_subtype": concern_subtype,
        "primary_active": f"{inferred_facts.get('primary_active', 'Salicylic Acid')} ({inferred_facts.get('primary_conc', '0.5%')})",
        "rules_fired": ", ".join(r["id"] for r in fired_rules) if fired_rules else "None",
        "rules_count": len(fired_rules),
    }

    url, key = _supabase_config()
    if url and key:
        endpoint = f"{url}/rest/v1/testing_history"
        data = json.dumps(entry).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=data,
            headers=_supabase_headers(key, {"Prefer": "return=minimal"}),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                st.session_state["db_status"] = ("Supabase Cloud DB", None)
                return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            st.session_state["db_status"] = ("Supabase Error", f"HTTP {exc.code}: {detail or exc.reason}")
            return
        except Exception as exc:
            st.session_state["db_status"] = ("Supabase Error", str(exc))
            return

    # Local fallback
    records = load_test_history()
    entry["test_id"] = len(records) + 1
    records.append(entry)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)


# Initialize Session State
if "page" not in st.session_state:
    st.session_state.page = "consultation"
if "admin_authenticated" not in st.session_state:
    st.session_state.admin_authenticated = False
if "consult_version" not in st.session_state:
    st.session_state.consult_version = 0
if "reset_consultation" not in st.session_state:
    st.session_state.reset_consultation = False
if "plan_visit_id" not in st.session_state:
    st.session_state.plan_visit_id = 0
if "scroll_plan_top" not in st.session_state:
    st.session_state.scroll_plan_top = False
if "user_data" not in st.session_state:
    st.session_state.user_data = {
        "user_name": "",
        "age_group": "14-18",
        "skin_type": "Dry",
        "skin_subtype": "Normal to Dry",
        "sensitivity": "Yes",
        "concern": "Acne",
        "internal_type": "Comedonal"
    }

# ---------------------------------------------------------------------------------
# PART 1: DEFTEMPLATE DEFINITIONS (Data Schema Representation)
# ---------------------------------------------------------------------------------
# (deftemplate user-profile (slot name) (slot age-group) (slot skin-type) (slot skin-subtype) (slot sensitivity))
# (deftemplate user-concern (slot primary) (slot internal-type))
# (deftemplate formulation-plan (multislot actives) (multislot concentrations) (multislot exclusions))

# ---------------------------------------------------------------------------------
# PART 2: DEFFACTS (Static Knowledge Base Facts & Domain Lookups)
# ---------------------------------------------------------------------------------
WHY_EXPLANATION_TEXT = "Age and sensitivity help match the right rules and flag potent actives. Each ingredient has its own limit; ≤5% is not a universal safety threshold."

SUBTYPE_INFO = {
    "Acne": [
        ("Comedonal", "Blackheads and whiteheads — non-inflamed clogged pores caused by trapped oil and dead skin cells."),
        ("Inflammatory", "Red, swollen bumps (papules) or white pus-filled pimples (pustules) near the skin surface."),
        ("Cystic", "Deep, painful, fluid-filled lumps beneath the skin that often need dermatologist guidance."),
        ("Nodular", "Hard, firm, deep-seated bumps under the skin that last longer and carry higher scarring risk."),
    ],
    "Dark Circles": [
        ("Pigmented", "Brown or dark-grey under-eye tones caused by excess melanin buildup in the skin."),
        ("Vascular", "Bluish, purple, or pinkish shadows caused by visible blood vessels and thin under-eye skin."),
    ],
}

# ---------------------------------------------------------------------------------
# PART 3: DEFRULE (30 Forward-Chaining Production Rules)
# ---------------------------------------------------------------------------------
RULES = [
    {
        "id": "RULE_01",
        "conditions": {"concern": "Acne", "internal_type": "Comedonal", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Salicylic Acid", "primary_conc": "0.5%", "primary_role": "Unclog pores",
            "balance_active": "Zinc PCA", "balance_conc": "0.5%", "balance_role": "Control sebum"
        },
        "explanation": "Comedonal acne requires lipid-soluble acids to penetrate pores, but sensitive skin demands low-strength Salicylic Acid (0.5%) paired with anti-inflammatory Zinc PCA."
    },
    {
        "id": "RULE_02",
        "conditions": {"concern": "Acne", "internal_type": "Inflammatory", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Benzoyl Peroxide", "primary_conc": "2.5%", "primary_role": "Kill bacteria",
            "balance_active": "Niacinamide", "balance_conc": "2.0%", "balance_role": "Reduce inflammation"
        },
        "explanation": "Inflammatory papules/pustules require antimicrobial action (Benzoyl Peroxide) supported by Niacinamide to soothe tissue redness."
    },
    {
        "id": "RULE_03",
        "conditions": {"concern": "Acne", "internal_type": "Cystic"},
        "conclusions": {
            "target_active": "Benzoyl Peroxide or Azelaic Acid", "target_conc": "2.5%", "target_role": "Primary Active",
            "clinical_flag": True
        },
        "explanation": "Cystic lesions originate deep in the dermis; topical Benzoyl Peroxide or Azelaic Acid are used as surface support alongside medical clinical guidance."
    },
    {
        "id": "RULE_04",
        "conditions": {"concern": "Acne", "internal_type": "Nodular", "skin_type": "Oily"},
        "conclusions": {
            "balance_active": "Zinc PCA", "balance_conc": "1.0%", "balance_role": "Sebum control",
            "primary_active": "Salicylic Acid", "primary_conc": "1.0%", "primary_role": "Pore clearing",
            "clinical_flag": True
        },
        "explanation": "Severe nodular acne on oily skin requires pore clearing and sebum control while undergoing dermatological review."
    },
    {
        "id": "RULE_05",
        "conditions": {"age_group": "14-18", "skin_subtype": "Normal to Dry", "sensitivity": "Yes", "concern": "Acne", "internal_type": "Comedonal"},
        "conclusions": {
            "primary_active": "Salicylic Acid", "primary_conc": "0.5%", "primary_role": "Pore-focused active",
            "balance_active": "Zinc PCA", "balance_conc": "0.5%", "balance_role": "Oil-balance support",
            "target_active": "Benzoyl Peroxide", "target_conc": "2.5%", "target_role": "Acne-focused active",
            "avoid_actives": ["Retinol avoided due to Age 14–18 & Sensitivity = Yes."]
        },
        "explanation": "Teenage skin with a compromised barrier requires conservative active limits: Salicylic Acid capped at 0.5%, Zinc PCA at 0.5%, and low-dose Benzoyl Peroxide (2.5%). Retinol is strictly excluded."
    },
    {
        "id": "RULE_06",
        "conditions": {"concern": "Acne", "sensitivity": "No"},
        "conclusions": {"cap_note": "Higher concentrations of Salicylic Acid (up to 2%) or Benzoyl Peroxide (up to 5%) permitted."},
        "explanation": "Without barrier reactivity, clinical efficacy is maximized with standard over-the-counter active concentrations."
    },
    {
        "id": "RULE_07",
        "conditions": {"concern": "Dark Circles", "internal_type": "Pigmented"},
        "conclusions": {"primary_active": "Vitamin C + Niacinamide", "primary_conc": "5.0%", "primary_role": "Brightening + pigmentation reduction"},
        "explanation": "Brown/grey periorbital circles stem from melanin accumulation; Vitamin C and Niacinamide inhibit tyrosinase activity."
    },
    {
        "id": "RULE_08",
        "conditions": {"concern": "Dark Circles", "internal_type": "Vascular"},
        "conclusions": {"primary_active": "Caffeine + Vitamin K", "primary_conc": "3.0%", "primary_role": "Circulation + puffiness reduction"},
        "explanation": "Blue/purple under-eye shadows are caused by pooled blood and thin skin; Caffeine acts as a vasoconstrictor."
    },
    {
        "id": "RULE_09",
        "conditions": {"age_group": "14-18", "skin_subtype": "Normal to Dry", "sensitivity": "Yes", "concern": "Dark Circles", "internal_type": "Pigmented"},
        "conclusions": {
            "primary_active": "Hyaluronic Acid", "primary_conc": "3.0%", "primary_role": "Hydration base",
            "balance_active": "Caffeine", "balance_conc": "2.0%", "balance_role": "Puffiness relief",
            "target_active": "Vitamin C", "target_conc": "0.5%", "target_role": "Gentle brightening"
        },
        "explanation": "Young reactive eye areas require low 0.5% Vitamin C with high hydration to brighten without stinging."
    },
    {
        "id": "RULE_10",
        "conditions": {"concern": "Dark Spots"},
        "conclusions": {"primary_active": "Alpha Arbutin or Kojic Acid", "primary_conc": "2.0%", "primary_role": "Tyrosinase inhibition"},
        "explanation": "Localized hyperpigmentation is treated by interrupting excess melanin synthesis."
    },
    {
        "id": "RULE_11",
        "conditions": {"concern": "Hyperpigmentation"},
        "conclusions": {"primary_active": "Tranexamic Acid or Alpha Arbutin", "primary_conc": "3.0%", "primary_role": "Pigment dispersion"},
        "explanation": "Tranexamic acid combined with Arbutin provides multi-pathway brightening for stubborn post-inflammatory discoloration."
    },
    {
        "id": "RULE_12",
        "conditions": {"concern": "Hyperpigmentation", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Alpha Arbutin + Niacinamide", "primary_conc": "2.0%", "primary_role": "Gentle brightening",
            "avoid_actives": ["High-concentration Retinol (>0.3%) avoided."]
        },
        "explanation": "Strong exfoliants can trigger post-inflammatory hyperpigmentation (PIH) in reactive skin; non-irritating tyrosinase inhibitors are preferred."
    },
    {
        "id": "RULE_13",
        "conditions": {"concern": "Dullness"},
        "conclusions": {"primary_active": "Lactic Acid or Glycolic Acid", "primary_conc": "5.0%", "primary_role": "Gentle exfoliation + brightening"},
        "explanation": "Superficial dead corneocyte buildup is shed using Alpha Hydroxy Acids (AHAs), revealing radiant underlying skin."
    },
    {
        "id": "RULE_14",
        "conditions": {"concern": "Dullness", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Lactic Acid or Green Tea Extract", "primary_conc": "2.5%", "primary_role": "Surface renewal",
            "avoid_actives": ["High-concentration Glycolic Acid avoided."]
        },
        "explanation": "Lactic acid has a larger molecular size than Glycolic Acid, penetrating slower to prevent epidermal stinging."
    },
    {
        "id": "RULE_15",
        "conditions": {"concern": "Open Pores"},
        "conclusions": {"primary_active": "Salicylic Acid or Clay", "primary_conc": "1.5%", "primary_role": "Pore clearing + oil absorption"},
        "explanation": "Open pores look enlarged when impacted by sebum and oxidized debris; BHA dissolves pore linings."
    },
    {
        "id": "RULE_16",
        "conditions": {"concern": "Whiteheads / Blackheads"},
        "conclusions": {"primary_active": "Salicylic Acid + Willow Bark", "primary_conc": "1.5%", "primary_role": "Exfoliation + pore clearing"},
        "explanation": "Combination AHA/BHA exfoliates both the surface stratum corneum and inside the sebaceous duct."
    },
    {
        "id": "RULE_17",
        "conditions": {"concern": "Open Pores", "skin_type": "Oily"},
        "conclusions": {
            "primary_active": "Kaolin Clay", "primary_conc": "5.0%", "primary_role": "Oil absorption",
            "balance_active": "Niacinamide", "balance_conc": "4.0%", "balance_role": "Sebum regulation"
        },
        "explanation": "Clay pulls surplus surface lipids while Niacinamide downregulates excessive sebaceous gland excretion."
    },
    {
        "id": "RULE_18",
        "conditions": {"concern": "Redness"},
        "conclusions": {"primary_active": "Centella Asiatica + Chamomile", "primary_conc": "3.0%", "primary_role": "Soothing / barrier repair"},
        "explanation": "Skin flush and capillary fragility are calmed using triterpenes from Centella and bisabolol from chamomile."
    },
    {
        "id": "RULE_19",
        "conditions": {"concern": "Redness", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Centella Asiatica + Chamomile", "primary_conc": "3.0%", "primary_role": "Calming barrier repair",
            "avoid_actives": ["High-percentage Niacinamide (>5%) avoided."]
        },
        "explanation": "High-dose Niacinamide can trigger prostaglandin flushing; pure botanical barrier isolates are prioritized."
    },
    {
        "id": "RULE_20",
        "conditions": {"concern": "Sun Tan"},
        "conclusions": {"primary_active": "Alpha Arbutin + Aloe Vera", "primary_conc": "2.0%", "primary_role": "Brightening + soothing"},
        "explanation": "Soothes UV-induced thermal stress while gently fading baseline tanning melanin production."
    },
    {
        "id": "RULE_21",
        "conditions": {"concern": "Sun Tan", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Aloe Vera + Alpha Arbutin", "primary_conc": "1.0%", "primary_role": "Gentle soothing",
            "avoid_actives": ["High-concentration Vitamin C (>10%) avoided."]
        },
        "explanation": "Low pH Vitamin C serums burn sun-compromised skin; soothing aloe with gentle arbutin is required."
    },
    {
        "id": "RULE_22",
        "conditions": {"concern": "Wrinkles", "age_group": "14-18"},
        "conclusions": {
            "primary_active": "Niacinamide + Hyaluronic Acid", "primary_conc": "2.0%", "primary_role": "Moisture barrier plump",
            "avoid_actives": ["Retinol avoided due to Age 14–18."]
        },
        "explanation": "Teens do not require cellular-altering retinoids; moisture barrier replenishment and UV prevention are the correct approach."
    },
    {
        "id": "RULE_23",
        "conditions": {"concern": "Wrinkles", "age_group": ["25-36", "37-45", "45+"]},
        "conclusions": {"primary_active": "Encapsulated Retinol or Peptides", "primary_conc": "0.3%", "primary_role": "Collagen transcription"},
        "explanation": "Natural collagen synthesis drops after age 25; retinoids and peptides stimulate fibroblast collagen transcription."
    },
    {
        "id": "RULE_24",
        "conditions": {"concern": "Wrinkles", "sensitivity": "Yes"},
        "conclusions": {
            "primary_active": "Signal Peptides + Hyaluronic Acid", "primary_conc": "3.0%", "primary_role": "Collagen rebuild",
            "avoid_actives": ["Pure Retinol / Tretinoin avoided."]
        },
        "explanation": "Peptides provide collagen rebuilding signaling without the transepidermal water loss and peeling caused by retinoids."
    },
    {
        "id": "RULE_25",
        "conditions": {"concern": "Acne", "sensitivity": "Yes"},
        "conclusions": {"cap_note": "Cap Salicylic Acid at ≤0.5-2.0% and Benzoyl Peroxide at ≤2.5-5.0%."},
        "explanation": "Clinical studies show 2.5% Benzoyl Peroxide provides identical bactericidal efficacy as 10%, but with a fraction of the barrier peeling."
    },
    {
        "id": "RULE_27",
        "conditions": {"skin_type": "Dry"},
        "conclusions": {
            "cleanser": "Gentle Non-Stripping Cream/Hydrating Gel Cleanser",
            "moisturizer": "Ceramide NP/AP/EOP + Hyaluronic Acid Cream",
            "avoid_actives": ["Clay-based drying masks avoided."]
        },
        "explanation": "Dry skin has defective intercellular lipid lamellae; occlusive ceramides and physiological lipids are mandatory."
    },
    {
        "id": "RULE_28",
        "conditions": {"skin_type": "Oily"},
        "conclusions": {
            "cleanser": "Balancing Gel Foaming Cleanser",
            "moisturizer": "Oil-Free Lightweight Water-Gel",
            "balance_active": "Zinc PCA", "balance_conc": "0.5%", "balance_role": "Sebum regulation"
        },
        "explanation": "Sebaceous hyperactivity is counteracted by Zinc salts and lightweight non-comedogenic moisture."
    },
    {
        "id": "RULE_29",
        "conditions": {"skin_type": "Combination", "skin_subtype": "T-Zone Oily Cheeks Dry"},
        "conclusions": {"zonal_strategy": "Use Salicylic Acid on T-zone; use Hyaluronic Acid on cheeks."},
        "explanation": "Zonal sebum distribution requires lipid regulation along the forehead/nose and humectant replenishment along the cheeks."
    },
    {
        "id": "RULE_30",
        "conditions": {"age_group": "14-18"},
        "conclusions": {"age_cap": "Cap Retinol at ≤0.3%; prioritize Salicylic Acid / Benzoyl Peroxide for breakouts."},
        "explanation": "Adolescent skin is thinner and recovers moisture faster, rendering high-strength chemical peels unnecessary."
    },
    {
        "id": "RULE_31",
        "conditions": {"age_group": "45+", "concern": "Wrinkles"},
        "conclusions": {"primary_active": "Palmitoyl Peptides + Retinol", "primary_conc": "0.5%", "primary_role": "Dense dermal recovery"},
        "explanation": "Menopausal/post-menopausal skin exhibits reduced epidermal thickness; dense peptides and lipid-soluble CoQ10 preserve barrier elasticity."
    }
]

# ---------------------------------------------------------------------------------
# INFERENCE ENGINE: FORWARD CHAINING
# ---------------------------------------------------------------------------------
def forward_chaining(known_facts, rule_base):
    inferred_facts = dict(known_facts)
    fired_rules = []
    has_changed = True

    while has_changed:
        has_changed = False
        for rule in rule_base:
            if rule["id"] in [r["id"] for r in fired_rules]:
                continue

            match = True
            for key, val in rule["conditions"].items():
                fact_val = inferred_facts.get(key)
                if isinstance(val, list):
                    if fact_val not in val:
                        match = False
                        break
                elif fact_val != val:
                    match = False
                    break

            if match:
                inferred_facts.update(rule["conclusions"])
                fired_rules.append(rule)
                has_changed = True

    return inferred_facts, fired_rules


# ---------------------------------------------------------------------------------
# CSS STYLING OVERRIDES (EXPANDABLE 3-STEP CARDS + DESIGN SYSTEM)
# ---------------------------------------------------------------------------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

html, body, [class*="css"], .stApp {
    font-family: 'Plus Jakarta Sans', -apple-system, sans-serif !important;
    background-color: #FAF8F5 !important;
    color: #1C2421 !important;
}

/* SMOOTH SCROLLING FOR STEP JUMPS */
html {
    scroll-behavior: smooth;
}
.scroll-anchor {
    scroll-margin-top: 108px;
}

/* TOP NAVBAR */
.nav-wrap-border {
    border-bottom: 1px solid #EFECE6;
    padding-bottom: 12px;
    margin-bottom: 24px;
}
.nav-brand {
    font-size: 24px;
    font-weight: 800;
    color: #284E3A;
    letter-spacing: -0.5px;
    line-height: 2.2;
}
.nav-pill {
    border: 1px solid #E5E0D8;
    padding: 7px 16px;
    border-radius: 9999px;
    font-size: 12px;
    color: #6C726E;
    background: #FFFFFF;
    text-align: center;
    display: inline-block;
    margin-top: 4px;
    white-space: nowrap;
}
.st-key-nav_consult div.stButton > button,
.st-key-nav_plan div.stButton > button,
.st-key-nav_lib div.stButton > button {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 8px 6px !important;
    margin: 0 !important;
    font-size: 14.5px !important;
    font-weight: 500 !important;
    color: #6C726E !important;
    border-radius: 0 !important;
    white-space: nowrap !important;
    width: auto !important;
    transition: all 0.15s ease !important;
}
.st-key-nav_consult div.stButton > button:hover,
.st-key-nav_plan div.stButton > button:hover,
.st-key-nav_lib div.stButton > button:hover {
    color: #284E3A !important;
    background: transparent !important;
}
.st-key-nav_consult div.stButton > button[kind="primary"],
.st-key-nav_plan div.stButton > button[kind="primary"],
.st-key-nav_lib div.stButton > button[kind="primary"] {
    color: #284E3A !important;
    font-weight: 700 !important;
    border-bottom: 2.5px solid #284E3A !important;
    background: transparent !important;
    border-radius: 0 !important;
    box-shadow: none !important;
    padding: 8px 6px !important;
    white-space: nowrap !important;
    transform: none !important;
}

/* DISCREET TOP-RIGHT ADMIN PILL BUTTON */
.st-key-nav_admin div.stButton > button {
    border: 1px solid #E5E0D8 !important;
    padding: 6px 14px !important;
    border-radius: 9999px !important;
    font-size: 12px !important;
    font-weight: 600 !important;
    color: #6C726E !important;
    background: #FFFFFF !important;
    white-space: nowrap !important;
    margin-top: 3px !important;
    box-shadow: none !important;
    transition: all 0.15s ease !important;
}
.st-key-nav_admin div.stButton > button:hover {
    border-color: #284E3A !important;
    color: #284E3A !important;
    background: #F4F8F5 !important;
}
.st-key-nav_admin div.stButton > button[kind="primary"] {
    border: 1.5px solid #284E3A !important;
    background: #EAF4EE !important;
    color: #284E3A !important;
    font-weight: 700 !important;
    padding: 6px 14px !important;
    border-radius: 9999px !important;
    box-shadow: none !important;
    transform: none !important;
}

/* BACK & ADMIN LOCK PILL BUTTONS */
.st-key-back_to_consult button,
.st-key-lock_admin_view div.stButton > button {
    background-color: #FFFFFF !important;
    border: 1.5px solid #E2DCD1 !important;
    border-radius: 9999px !important;
    padding: 7px 20px !important;
    font-size: 13.5px !important;
    font-weight: 600 !important;
    color: #284E3A !important;
    box-shadow: 0 1px 4px rgba(0,0,0,0.04) !important;
    transition: all 0.2s ease !important;
    display: inline-flex !important;
    align-items: center !important;
    margin-bottom: 14px !important;
}
.st-key-back_to_consult button:hover,
.st-key-lock_admin_view div.stButton > button:hover {
    background-color: #F4F8F5 !important;
    border-color: #284E3A !important;
    color: #284E3A !important;
}
.st-key-back_to_consult button:hover {
    transform: translateX(-3px);
}
.st-key-back_to_consult button p,
.st-key-back_to_consult button span,
.st-key-lock_admin_view div.stButton > button p {
    color: #284E3A !important;
    font-weight: 600 !important;
}

/* RADIO PILL BUTTONS */
div[role="radiogroup"] > label > div:first-child {
    display: none !important;
}
div[role="radiogroup"] {
    display: flex !important;
    flex-wrap: wrap !important;
    gap: 12px !important;
}
div[role="radiogroup"] > label {
    background-color: #FFFFFF !important;
    border: 1.5px solid #EBE5DB !important;
    border-radius: 9999px !important;
    padding: 10px 24px !important;
    cursor: pointer !important;
    transition: all 0.15s ease-in-out !important;
    margin: 0 !important;
    box-shadow: 0 1px 4px rgba(0,0,0,0.03) !important;
}
div[role="radiogroup"] > label p,
div[role="radiogroup"] > label span,
div[role="radiogroup"] > label div {
    color: #1C2421 !important;
    font-size: 13.5px !important;
    font-weight: 600 !important;
    opacity: 1 !important;
}
div[role="radiogroup"] > label:hover {
    border-color: #284E3A !important;
    background-color: #F4F8F5 !important;
}
div[role="radiogroup"] > label:has(input:checked) {
    background-color: #284E3A !important;
    border-color: #284E3A !important;
    box-shadow: 0 4px 12px rgba(40, 78, 58, 0.25) !important;
}
div[role="radiogroup"] > label:has(input:checked) p,
div[role="radiogroup"] > label:has(input:checked) span,
div[role="radiogroup"] > label:has(input:checked) div {
    color: #FFFFFF !important;
    font-weight: 700 !important;
}
div[role="radiogroup"] > label:has(input:checked)::after {
    content: " ✓";
    margin-left: 8px;
    font-weight: 800;
    color: #FFFFFF;
}

/* FIXED ROBUST TOGGLE STYLING */
.st-key-reacts_easily_toggle,
div[data-testid="stCheckbox"]:has(input[role="switch"]) {
    margin: 12px 0 16px 0 !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"],
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"] {
    display: inline-flex !important;
    align-items: center !important;
    gap: 14px !important;
    cursor: pointer !important;
    width: auto !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"] > div:first-of-type,
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"] > div:first-of-type {
    width: 48px !important;
    min-width: 48px !important;
    height: 26px !important;
    border-radius: 9999px !important;
    padding: 0 3px !important;
    margin: 0 !important;
    display: flex !important;
    align-items: center !important;
    box-sizing: border-box !important;
    transition: all 0.2s ease-in-out !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"]:not(:has(input:checked)) > div:first-of-type,
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"]:not(:has(input:checked)) > div:first-of-type {
    background-color: #DDE5E0 !important;
    border: 1.5px solid #8FA89B !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"]:has(input:checked) > div:first-of-type,
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"]:has(input:checked) > div:first-of-type {
    background-color: #FF6F59 !important;
    border: 1.5px solid #FF6F59 !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"] > div:first-of-type > div,
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"] > div:first-of-type > div {
    width: 18px !important;
    height: 18px !important;
    border-radius: 50% !important;
    background-color: #FFFFFF !important;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.28) !important;
    transition: transform 0.2s ease-in-out !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"]:not(:has(input:checked)) > div:first-of-type > div,
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"]:not(:has(input:checked)) > div:first-of-type > div {
    transform: translateX(0px) !important;
}
.st-key-reacts_easily_toggle label[data-baseweb="checkbox"]:has(input:checked) > div:first-of-type > div,
div[data-testid="stCheckbox"]:has(input[role="switch"]) label[data-baseweb="checkbox"]:has(input:checked) > div:first-of-type > div {
    transform: translateX(21px) !important;
}
.st-key-reacts_easily_toggle [data-testid="stWidgetLabel"],
.st-key-reacts_easily_toggle [data-testid="stWidgetLabel"] p,
.st-key-reacts_easily_toggle [data-testid="stWidgetLabel"] span,
div[data-testid="stCheckbox"]:has(input[role="switch"]) [data-testid="stWidgetLabel"] p {
    color: #1C2421 !important;
    -webkit-text-fill-color: #1C2421 !important;
    font-size: 14.5px !important;
    font-weight: 700 !important;
    opacity: 1 !important;
    margin: 0 !important;
}

/* DARK-MODE SAFE TEXT INPUTS, SELECTBOX & CHECKBOXES */
div[data-testid="stTextInput"] label p,
div[data-testid="stSelectbox"] label p,
div[data-testid="stCheckbox"] label p {
    color: #1C2421 !important;
    -webkit-text-fill-color: #1C2421 !important;
    font-weight: 600 !important;
}
div[data-testid="stTextInput"] [data-baseweb="input"],
div[data-testid="stSelectbox"] [data-baseweb="select"] > div {
    background-color: #FFFFFF !important;
    border: 1.5px solid #EBE5DB !important;
    border-radius: 14px !important;
    box-shadow: 0 1px 4px rgba(0,0,0,0.03) !important;
    color: #1C2421 !important;
}
div[data-testid="stSelectbox"] [data-baseweb="select"] span,
div[data-testid="stSelectbox"] [data-baseweb="select"] div {
    color: #1C2421 !important;
}
div[data-testid="stTextInput"] [data-baseweb="input"]:focus-within {
    border-color: #284E3A !important;
}
div[data-testid="stTextInput"] input {
    background-color: #FFFFFF !important;
    color: #1C2421 !important;
    -webkit-text-fill-color: #1C2421 !important;
    font-size: 14px !important;
    font-weight: 500 !important;
}
div[data-testid="stTextInput"] input::placeholder {
    color: #8C928E !important;
    -webkit-text-fill-color: #8C928E !important;
    opacity: 1 !important;
}

/* SUBTYPE INFO GUIDE CARD */
.subtype-guide-card {
    background-color: #FFFFFF;
    border: 1px solid #EBE5DB;
    border-radius: 18px;
    padding: 16px 18px;
    margin: 10px 0 8px 0;
    box-shadow: 0 1px 4px rgba(0,0,0,0.02);
}
.subtype-guide-title {
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.5px;
    color: #284E3A;
    text-transform: uppercase;
    margin-bottom: 10px;
}
.subtype-guide-item {
    background-color: #FAF8F5;
    border-left: 3px solid transparent;
    border-radius: 12px;
    padding: 9px 12px;
    margin-bottom: 6px;
    font-size: 12.5px;
    color: #4B524E;
    line-height: 1.45;
}
.subtype-guide-item:last-child {
    margin-bottom: 0;
}
.subtype-guide-item.selected {
    background-color: #EAF4EE;
    border-left: 3px solid #284E3A;
    color: #1C2421;
}
.subtype-badge {
    display: inline-block;
    background-color: #284E3A;
    color: #FFFFFF;
    font-size: 10px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 9999px;
    margin-left: 6px;
    vertical-align: middle;
}

/* SENSITIVITY BANNER */
.barrier-alert-card {
    background-color: #FFF2D6;
    border-radius: 18px;
    padding: 14px 20px;
    display: flex;
    align-items: center;
    gap: 14px;
    margin: 14px 0 16px 0;
}
.shield-icon-svg {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
}
.barrier-alert-text {
    font-size: 13.5px;
    font-weight: 600;
    color: #7A3F05;
    line-height: 1.45;
}

/* PURPLE ACCORDION */
details.custom-accordion summary::-webkit-details-marker {
    display: none !important;
}
details.custom-accordion summary {
    list-style: none !important;
    outline: none !important;
    cursor: pointer;
}
.accordion-header {
    background-color: #EDE8F8;
    border-radius: 18px;
    padding: 12px 20px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    transition: all 0.2s ease;
}
.accordion-header:hover {
    background-color: #E6E0F4;
}
.accordion-left {
    display: flex;
    align-items: center;
    gap: 14px;
}
.circle-btn-icon {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    background-color: #FFFFFF;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: 15px;
    color: #284E3A;
    box-shadow: 0 1px 3px rgba(0,0,0,0.06);
    flex-shrink: 0;
}
.accordion-title-text {
    font-size: 14px;
    font-weight: 700;
    color: #1A382B;
}
.accordion-right-toggle {
    font-weight: 700;
    font-size: 16px;
    color: #1A382B;
}
details.custom-accordion[open] .circle-btn-icon::after { content: "−"; line-height: 1; }
details.custom-accordion[open] .accordion-right-toggle::after { content: "−"; }
details.custom-accordion:not([open]) .circle-btn-icon::after { content: "?"; font-size: 12.5px; }
details.custom-accordion:not([open]) .accordion-right-toggle::after { content: "+"; }

.accordion-body-card {
    background-color: #EDE8F8;
    border-radius: 18px;
    padding: 16px 22px;
    margin-top: 8px;
    font-size: 13.5px;
    color: #4A4458;
    line-height: 1.55;
}

/* PRIMARY SUBMIT BUTTON */
div.stButton > button[kind="primary"] {
    background-color: #FF6F59 !important;
    color: #FFFFFF !important;
    border: none !important;
    border-radius: 9999px !important;
    padding: 14px 38px !important;
    font-size: 15px !important;
    font-weight: 700 !important;
    box-shadow: 0 6px 18px rgba(255, 111, 89, 0.3) !important;
    transition: all 0.2s ease !important;
}
div.stButton > button[kind="primary"]:hover {
    background-color: #F85A42 !important;
    transform: translateY(-2px);
}

/* CLICKABLE STICKY MINT PROGRESS BAR */
div[data-testid="stElementContainer"]:has(.step-progress-bar),
div.element-container:has(.step-progress-bar) {
    position: sticky !important;
    top: 12px !important;
    z-index: 99 !important;
}
.step-progress-bar {
    background-color: #E2ECE5;
    border-radius: 16px;
    padding: 14px 24px 16px 24px;
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 24px;
    margin-bottom: 28px;
    box-shadow: 0 6px 18px rgba(40, 78, 58, 0.08);
}
.step-progress-bar a.step-item {
    text-decoration: none !important;
    display: flex;
    flex-direction: column;
    gap: 8px;
    cursor: pointer !important;
}
.step-label {
    font-size: 12.5px;
    font-weight: 600;
    color: #557262;
    transition: color 0.2s ease;
}
.step-progress-bar a.step-item:hover .step-label {
    color: #284E3A !important;
}
.step-item.active .step-label {
    font-weight: 800;
    color: #1C2421;
}
.step-line {
    height: 3px;
    background-color: #C0D6C9;
    border-radius: 2px;
    width: 100%;
    transition: background-color 0.2s ease;
}
.step-item.active .step-line {
    background-color: #284E3A;
}

/* HIDE ZERO-HEIGHT SCRIPT CONTAINER GAP */
div[data-testid="stElementContainer"]:has(iframe[height="0"]),
div.element-container:has(iframe[height="0"]) {
    height: 0 !important;
    min-height: 0 !important;
    margin: -16px 0 0 0 !important;
    padding: 0 !important;
    overflow: hidden !important;
}

/* RIGHT COLUMN CARDS */
.info-card-green {
    background: #EAF4EE;
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 20px;
}
.info-card-white {
    background: #FFFFFF;
    border: 1px solid #EFECE6;
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 20px;
}
.info-card-purple {
    background: #EDE8F8;
    border-radius: 24px;
    padding: 28px 24px;
}
.face-grid {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    text-align: center;
    margin-top: 16px;
}
.face-item {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
}
.face-label {
    font-size: 12px;
    font-weight: 600;
    color: #4A4458;
}

/* SCREEN 2 STYLING */
.profile-hero {
    background: #EAF4EE;
    border-radius: 20px;
    padding: 24px 28px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 20px;
}
.profile-hero-title {
    font-size: 24px;
    font-weight: 800;
    color: #284E3A;
    margin: 0 0 6px 0;
}
.profile-hero-meta {
    font-size: 13px;
    color: #557262;
    font-weight: 600;
}
.friendly-derm-card {
    background-color: #FFF2D6;
    border: 1.5px solid #F5C767;
    border-radius: 18px;
    padding: 16px 22px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    margin-bottom: 30px;
}
.active-card {
    background: #FFFFFF;
    border: 1px solid #ECE8E1;
    border-radius: 18px;
    padding: 22px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.02);
}
.active-step-label {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.8px;
    color: #6C726E;
}
.active-name {
    font-size: 18px;
    font-weight: 800;
    color: #1C2421;
    margin: 6px 0 2px 0;
}
.active-percentage {
    font-size: 32px;
    font-weight: 800;
    color: #284E3A;
}
.active-role {
    font-size: 12.5px;
    color: #6C726E;
    margin-top: 4px;
}
.active-bar {
    height: 4px;
    border-radius: 2px;
    background: #2D6A4F;
    margin: 14px 0 8px 0;
}
.active-footer-meta {
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    color: #8C928E;
    font-weight: 600;
}
.barrier-soothing-container {
    background: #EAF4EE;
    border-radius: 16px;
    padding: 16px 20px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin: 20px 0 12px 0;
}
.chip {
    display: inline-block;
    padding: 5px 14px;
    border-radius: 9999px;
    font-size: 11.5px;
    font-weight: 700;
    margin-left: 6px;
}
.chip-purple { background: #E6DFF6; color: #4B3A70; }
.chip-yellow { background: #FEF3C7; color: #92400E; }
.chip-white { background: #FFFFFF; color: #374151; }
.not-included-banner {
    background: #FFF9ED;
    border-left: 4px solid #FF6F59;
    border-radius: 10px;
    padding: 10px 16px;
    font-size: 12.5px;
    color: #7A5310;
    margin-bottom: 30px;
}

/* ADMIN TESTING HISTORY METRIC CARDS */
.history-kpi-card {
    background: #FFFFFF;
    border: 1px solid #ECE8E1;
    border-radius: 20px;
    padding: 20px 22px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.02);
    margin-bottom: 18px;
}
.history-kpi-card.highlight {
    background: #EAF4EE;
    border-color: #CFE2D6;
}
.history-kpi-label {
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.6px;
    color: #557262;
    text-transform: uppercase;
}
.history-kpi-value {
    font-size: 30px;
    font-weight: 800;
    color: #284E3A;
    margin: 6px 0 2px 0;
    line-height: 1.15;
}
.history-kpi-sub {
    font-size: 12px;
    color: #6C726E;
    font-weight: 500;
}

/* INTERACTIVE EXPANDABLE 3-STEP FOUNDATION CARDS */
details.foundation-expand-card {
    background: #FFFFFF;
    border: 1px solid #ECE8E1;
    border-radius: 18px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.02);
    transition: all 0.2s ease-in-out;
    overflow: hidden;
}
details.foundation-expand-card[open] {
    border-color: #284E3A;
    box-shadow: 0 4px 14px rgba(40, 78, 58, 0.08);
}
details.foundation-expand-card summary::-webkit-details-marker {
    display: none !important;
}
details.foundation-expand-card summary {
    list-style: none !important;
    outline: none !important;
    cursor: pointer;
    padding: 18px 20px;
    display: flex;
    align-items: center;
    gap: 14px;
    position: relative;
}
.foundation-header-text {
    flex: 1;
}
.step-circle {
    background: #EAF4EE;
    color: #284E3A;
    font-weight: 800;
    width: 34px;
    height: 34px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12.5px;
    flex-shrink: 0;
}
.expand-caret {
    font-size: 13px;
    color: #6C726E;
    transition: transform 0.2s ease;
}
details.foundation-expand-card[open] .expand-caret {
    transform: rotate(180deg);
    color: #284E3A;
}
.foundation-detail-body {
    padding: 0 20px 18px 20px;
    font-size: 12.5px;
    color: #4A4458;
    line-height: 1.5;
    background-color: #FAFAF8;
    border-top: 1px solid #F0ECE4;
}
.detail-heading {
    font-weight: 700;
    color: #284E3A;
    font-size: 11.5px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin: 12px 0 4px 0 !important;
}
.detail-text {
    font-size: 12.5px;
    color: #4B524E;
    margin: 0 !important;
    line-height: 1.45;
}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------------
# INTERACTIVE TOP NAVIGATION BAR (3 USER TABS + DISCREET TOP-RIGHT ADMIN PILL)
# ---------------------------------------------------------------------------------
nav_col1, nav_col2, nav_col3, nav_col4, nav_col5, nav_col6 = st.columns([2.3, 1.15, 1.2, 1.5, 1.35, 0.95], gap="small")

with nav_col1:
    st.markdown('<div class="nav-brand">skinfluenced</div>', unsafe_allow_html=True)

with nav_col2:
    is_active = (st.session_state.page == "consultation")
    if st.button("Consultation", key="nav_consult", type="primary" if is_active else "secondary"):
        st.session_state.page = "consultation"
        st.rerun()

with nav_col3:
    is_active = (st.session_state.page == "plan")
    if st.button("My skin plan", key="nav_plan", type="primary" if is_active else "secondary"):
        st.session_state.plan_visit_id += 1
        st.session_state.scroll_plan_top = True
        st.session_state.page = "plan"
        st.rerun()

with nav_col4:
    is_active = (st.session_state.page == "library")
    if st.button("Ingredient library", key="nav_lib", type="primary" if is_active else "secondary"):
        st.session_state.page = "library"
        st.rerun()

with nav_col5:
    st.markdown('<div class="nav-pill">Private by design</div>', unsafe_allow_html=True)

with nav_col6:
    is_admin_page = (st.session_state.page == "admin")
    if st.button("🔒 Admin", key="nav_admin", type="primary" if is_admin_page else "secondary"):
        st.session_state.page = "admin"
        st.rerun()

st.markdown('<div class="nav-wrap-border"></div>', unsafe_allow_html=True)


# =================================================================================
# SCREEN 1: CONSULTATION
# =================================================================================
if st.session_state.page == "consultation":
    # Reset Consultation inputs cleanly after a submitted consultation
    if st.session_state.get("reset_consultation", False):
        st.session_state.consult_version += 1
        st.session_state.reacts_easily_toggle = False
        st.session_state.reset_consultation = False

    v = st.session_state.consult_version

    st.caption("A LITTLE SCIENCE. A LOT OF YOU.")
    st.markdown("<h1 style='font-size: 38px; font-weight: 800; margin-top: 0;'>Good skin starts with understanding.</h1>", unsafe_allow_html=True)
    st.markdown("<p style='color: #6C726E; font-size: 15px; margin-bottom: 24px;'>Tell us what makes your skin, yours. We'll connect the dots with transparent, rule-based care.</p>", unsafe_allow_html=True)

    # Clickable Segmented Progress Bar (defaults to Step 01; dynamically updated on scroll/click)
    st.markdown("""
    <div class="step-progress-bar">
        <a href="#section-1" class="step-item active" data-target="section-1">
            <span class="step-label">01 Profile & age</span>
            <div class="step-line"></div>
        </a>
        <a href="#section-2" class="step-item" data-target="section-2">
            <span class="step-label">02 Skin attributes</span>
            <div class="step-line"></div>
        </a>
        <a href="#section-3" class="step-item" data-target="section-3">
            <span class="step-label">03 Specific concerns</span>
            <div class="step-line"></div>
        </a>
    </div>
    """, unsafe_allow_html=True)

    col1, col2 = st.columns([2.1, 1], gap="large")

    with col1:
        st.markdown('<div id="section-1" class="scroll-anchor"></div>', unsafe_allow_html=True)
        st.markdown("#### 01 / Profile & age")
        user_name = st.text_input(
            "Your name",
            value="",
            placeholder="Enter your name (e.g., Aisyah)",
            key=f"user_name_input_{v}"
        )
        st.caption("Age group")
        age_group = st.radio(
            "Age group",
            ["14-18", "19-24", "25-36", "37-45", "45+"],
            horizontal=True,
            label_visibility="collapsed",
            index=None,
            key=f"age_group_{v}"
        )

        st.markdown("<br>", unsafe_allow_html=True)

        st.markdown('<div id="section-2" class="scroll-anchor"></div>', unsafe_allow_html=True)
        st.markdown("#### 02 / Your skin attributes")
        st.caption("Skin type")
        skin_type = st.radio(
            "Skin type",
            ["Dry", "Normal", "Combination", "Oily"],
            horizontal=True,
            label_visibility="collapsed",
            index=None,
            key=f"skin_type_{v}"
        )

        st.caption("Skin subtype")
        skin_subtype = st.radio(
            "Skin subtype",
            ["Extreme Dry", "Normal to Dry", "T-Zone Oily Cheeks Dry", "Extreme Oily"],
            horizontal=True,
            label_visibility="collapsed",
            index=None,
            key=f"skin_subtype_{v}"
        )

        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown("##### Does your skin react easily?")

        if "reacts_easily_toggle" not in st.session_state:
            st.session_state.reacts_easily_toggle = False

        current_state = st.session_state.reacts_easily_toggle
        toggle_label = "Yes · Alert Glow" if current_state else "No · Gentle Glow"
        reacts_easily = st.toggle(toggle_label, key="reacts_easily_toggle")

        if reacts_easily:
            st.markdown("""
            <div class="barrier-alert-card">
                <div class="shield-icon-svg">
                    <svg width="22" height="26" viewBox="0 0 24 28" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M12 2L3 6V13C3 19.5 6.8 25.6 12 27C17.2 25.6 21 19.5 21 13V6L12 2Z" stroke="#284E3A" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
                        <circle cx="9" cy="12" r="1.2" fill="#284E3A"/>
                        <circle cx="15" cy="12" r="1.2" fill="#284E3A"/>
                        <path d="M9.5 16C10.2 17.2 11 17.5 12 17.5C13 17.5 13.8 17.2 14.5 16" stroke="#284E3A" stroke-width="1.8" stroke-linecap="round"/>
                    </svg>
                </div>
                <div class="barrier-alert-text">
                    Sensitive Barrier Detected: Concentration caps automatically applied (≤5%)!
                </div>
            </div>
            """, unsafe_allow_html=True)

        accordion_html = (
            '<details class="custom-accordion" open>'
            '<summary class="accordion-header">'
            '<div class="accordion-left">'
            '<div class="circle-btn-icon"></div>'
            '<span class="accordion-title-text">Why We Ask This?</span>'
            '</div>'
            '<span class="accordion-right-toggle"></span>'
            '</summary>'
            '<div class="accordion-body-card">'
            + WHY_EXPLANATION_TEXT +
            '</div>'
            '</details>'
        )
        st.markdown(accordion_html, unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)

        st.markdown('<div id="section-3" class="scroll-anchor"></div>', unsafe_allow_html=True)
        st.markdown("#### 03 / What would you like to work on?")
        st.caption("Primary concerns - Select one")
        concern = st.radio(
            "Primary concerns",
            ["Acne", "Hyperpigmentation", "Dark Circles", "Open Pores", "Redness", "Wrinkles"],
            horizontal=True,
            label_visibility="collapsed",
            index=None,
            key=f"concern_{v}"
        )

        internal_type = None
        if concern == "Acne":
            internal_type = st.selectbox(
                "Acne subtype",
                ["Comedonal", "Inflammatory", "Cystic", "Nodular"],
                index=None,
                placeholder="Choose an acne subtype...",
                key=f"acne_subtype_{v}"
            )
        elif concern == "Dark Circles":
            internal_type = st.selectbox(
                "Dark circles type",
                ["Pigmented", "Vascular"],
                index=None,
                placeholder="Choose a dark circles type...",
                key=f"dc_subtype_{v}"
            )

        if concern in SUBTYPE_INFO:
            items_html = ""
            for label, desc in SUBTYPE_INFO[concern]:
                is_sel = (label == internal_type)
                sel_cls = " selected" if is_sel else ""
                badge = '<span class="subtype-badge">Selected</span>' if is_sel else ""
                items_html += (
                    f'<div class="subtype-guide-item{sel_cls}">'
                    f'<b style="color:#284E3A;">{label}</b>{badge}<br>{desc}'
                    f'</div>'
                )
            guide_html = (
                f'<div class="subtype-guide-card">'
                f'<div class="subtype-guide-title">What do these {concern.lower()} subtypes mean?</div>'
                f'{items_html}'
                f'</div>'
            )
            st.markdown(guide_html, unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)

        submit = st.button("View my skin plan →", type="primary")
        if submit:
            if not age_group or not skin_type or not skin_subtype or not concern:
                st.warning("Please select your age group, skin type, skin subtype, and primary concern before viewing your skin plan.")
            elif concern in ("Acne", "Dark Circles") and not internal_type:
                st.warning(f"Please choose a {concern.lower()} subtype before viewing your skin plan.")
            else:
                new_user_data = {
                    "user_name": user_name.strip() or "Anonymous",
                    "age_group": age_group,
                    "skin_type": skin_type,
                    "skin_subtype": skin_subtype,
                    "sensitivity": "Yes" if reacts_easily else "No",
                    "concern": concern,
                    "internal_type": internal_type or "Comedonal"
                }
                st.session_state.user_data = new_user_data

                # Save completed consultation test to Supabase (or local JSON fallback)
                inferred_facts, fired_rules = forward_chaining(new_user_data, RULES)
                log_test_submission(new_user_data, inferred_facts, fired_rules)

                # Clear Consultation page for next test while keeping My Skin Plan intact
                st.session_state.reset_consultation = True
                st.session_state.plan_visit_id += 1
                st.session_state.scroll_plan_top = True
                st.session_state.page = "plan"
                st.rerun()

    with col2:
        st.markdown("""
        <div class="info-card-green">
            <span style="font-size: 11px; font-weight: 800; color: #2D6A4F; letter-spacing: 0.5px;">PERSONAL, NOT ONE-SIZE-FITS-ALL</span>
            <h2 style="font-size: 26px; font-weight: 800; color: #284E3A; margin-top: 8px;">Your skin has a story. We're here to listen.</h2>
            <p style="font-size: 13px; color: #3E5A4D; line-height: 1.5;">No guessing games. Your answers are matched to clear rules, so you can understand every recommendation.</p>
            <div style="display: flex; justify-content: space-between; align-items: baseline; margin-top: 24px;">
                <span style="font-size: 20px; font-weight: 800; color: #284E3A;">3 steps</span>
                <span style="font-size: 12px; color: #557262;">About 2 minutes<br>No photos needed</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

        st.markdown("""
        <div class="info-card-white">
            <h3 style="font-size: 20px; font-weight: 800; color: #1C2421; margin: 0 0 10px 0;">Care, with clarity.</h3>
            <p style="font-size: 13.5px; color: #4B524E; line-height: 1.5; margin-bottom: 24px;">
                See the "why" behind every ingredient, including sensitivity limits and anything we leave out.
            </p>
            <p style="font-size: 12px; color: #2D6A4F; font-weight: 600; margin: 0 0 4px 0;">Educational decision support.</p>
            <p style="font-size: 12px; color: #2D6A4F; font-weight: 600; margin: 0;">Not a medical diagnosis or prescription.</p>
        </div>
        """, unsafe_allow_html=True)

        faces_html = (
            '<div class="info-card-purple">'
            '<h3 style="font-size: 18px; font-weight: 800; color: #1C2421; margin: 0 0 16px 0;">Four skin types. Zero judgment.</h3>'
            '<div class="face-grid">'
            '<div class="face-item">'
            '<svg width="58" height="66" viewBox="0 0 58 66" fill="none">'
            '<ellipse cx="29" cy="33" rx="26" ry="30" stroke="#284E3A" stroke-width="2.2" fill="#FFFFFF"/>'
            '<path d="M19 28C21 26 23 26 25 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M33 28C35 26 37 26 39 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M29 34V37" stroke="#284E3A" stroke-width="1.8" stroke-linecap="round"/>'
            '<path d="M23 44C26 47 32 47 35 44" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<ellipse cx="16" cy="38" rx="4" ry="2.5" fill="#CBB6E5"/>'
            '<ellipse cx="42" cy="38" rx="4" ry="2.5" fill="#CBB6E5"/>'
            '</svg>'
            '<span class="face-label">Dry</span>'
            '</div>'
            '<div class="face-item">'
            '<svg width="58" height="66" viewBox="0 0 58 66" fill="none">'
            '<ellipse cx="29" cy="33" rx="26" ry="30" stroke="#284E3A" stroke-width="2.2" fill="#FFFFFF"/>'
            '<path d="M19 28C21 26 23 26 25 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M33 28C35 26 37 26 39 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M29 34V37" stroke="#284E3A" stroke-width="1.8" stroke-linecap="round"/>'
            '<path d="M24 44C26.5 46.5 31.5 46.5 34 44" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<ellipse cx="16" cy="38" rx="3.5" ry="2" fill="#FBBFAD"/>'
            '<ellipse cx="42" cy="38" rx="3.5" ry="2" fill="#FBBFAD"/>'
            '<path d="M48 18L49 21L52 22L49 23L48 26L47 23L44 22L47 21L48 18Z" fill="#F97E67"/>'
            '</svg>'
            '<span class="face-label">Normal</span>'
            '</div>'
            '<div class="face-item">'
            '<svg width="58" height="66" viewBox="0 0 58 66" fill="none">'
            '<ellipse cx="29" cy="33" rx="26" ry="30" stroke="#284E3A" stroke-width="2.2" fill="#FFFFFF"/>'
            '<path d="M16 18H42V24H33V40H25V24H16V18Z" fill="#FDE68A" opacity="0.65"/>'
            '<ellipse cx="15" cy="38" rx="4.5" ry="3.5" fill="#A7F3D0" opacity="0.8"/>'
            '<ellipse cx="43" cy="38" rx="4.5" ry="3.5" fill="#A7F3D0" opacity="0.8"/>'
            '<path d="M19 28C21 26 23 26 25 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M33 28C35 26 37 26 39 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M29 34V37" stroke="#284E3A" stroke-width="1.8" stroke-linecap="round"/>'
            '<path d="M24 44C26.5 46.5 31.5 46.5 34 44" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '</svg>'
            '<span class="face-label">Combination</span>'
            '</div>'
            '<div class="face-item">'
            '<svg width="58" height="66" viewBox="0 0 58 66" fill="none">'
            '<ellipse cx="29" cy="33" rx="26" ry="30" stroke="#284E3A" stroke-width="2.2" fill="#FFFFFF"/>'
            '<path d="M23 16C23 14 24 12 24 12C24 12 25 14 25 16C25 17 24.5 17.5 24 17.5C23.5 17.5 23 17 23 16Z" stroke="#EF4444" stroke-width="1.4" fill="#FEE2E2"/>'
            '<path d="M29 14C29 12 30 10 30 10C30 10 31 12 31 14C31 15 30.5 15.5 30 15.5C29.5 15.5 29 15 29 14Z" stroke="#EF4444" stroke-width="1.4" fill="#FEE2E2"/>'
            '<path d="M35 16C35 14 36 12 36 12C36 12 37 14 37 16C37 17 36.5 17.5 36 17.5C35.5 17.5 35 17 35 16Z" stroke="#EF4444" stroke-width="1.4" fill="#FEE2E2"/>'
            '<path d="M19 28C21 26 23 26 25 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M33 28C35 26 37 26 39 28" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M29 34V37" stroke="#284E3A" stroke-width="1.8" stroke-linecap="round"/>'
            '<path d="M24 44C26.5 46.5 31.5 46.5 34 44" stroke="#284E3A" stroke-width="2" stroke-linecap="round"/>'
            '</svg>'
            '<span class="face-label">Oily</span>'
            '</div>'
            '</div>'
            '</div>'
        )
        st.markdown(faces_html, unsafe_allow_html=True)

    # Scroll-spy + click-to-focus handler for the 3-step progress bar
    components.html("""
    <script>
    (function() {
        try {
            const parentWin = window.parent;
            const parentDoc = parentWin.document;
            const sectionIds = ["section-1", "section-2", "section-3"];

            function setActiveStep(targetId) {
                const items = parentDoc.querySelectorAll(".step-progress-bar a.step-item");
                items.forEach(item => {
                    const itemTarget = item.getAttribute("data-target");
                    if (itemTarget === targetId) {
                        item.classList.add("active");
                    } else {
                        item.classList.remove("active");
                    }
                });
            }

            function updateActiveStep() {
                const bar = parentDoc.querySelector(".step-progress-bar");
                if (!bar) return;

                const barRect = bar.getBoundingClientRect();
                const triggerY = Math.max(barRect.bottom + 110, parentWin.innerHeight * 0.30);

                const scrollEl =
                    parentDoc.querySelector('section[data-testid="stMain"]') ||
                    parentDoc.querySelector('[data-testid="stAppViewContainer"]') ||
                    parentDoc.documentElement;

                const atBottom =
                    scrollEl &&
                    scrollEl.scrollHeight > scrollEl.clientHeight &&
                    (scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight) <= 30;

                if (atBottom) {
                    setActiveStep("section-3");
                    return;
                }

                let currentId = "section-1";
                for (const id of sectionIds) {
                    const el = parentDoc.getElementById(id);
                    if (el && el.getBoundingClientRect().top <= triggerY) {
                        currentId = id;
                    }
                }
                setActiveStep(currentId);
            }

            if (!parentWin.__skinfluencedSpyAttached) {
                parentWin.__skinfluencedSpyAttached = true;

                parentDoc.addEventListener("scroll", updateActiveStep, true);
                parentWin.addEventListener("resize", updateActiveStep);

                parentDoc.addEventListener("click", function(e) {
                    const link = e.target.closest(".step-progress-bar a.step-item");
                    if (!link) return;
                    const targetId = link.getAttribute("data-target");
                    const targetEl = parentDoc.getElementById(targetId);
                    if (targetEl) {
                        e.preventDefault();
                        setActiveStep(targetId);
                        targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
                    }
                });

                let rafScheduled = false;
                const observer = new MutationObserver(function() {
                    if (!rafScheduled) {
                        rafScheduled = true;
                        parentWin.requestAnimationFrame(function() {
                            rafScheduled = false;
                            updateActiveStep();
                        });
                    }
                });
                observer.observe(parentDoc.body, { childList: true, subtree: true });
            }

            setTimeout(updateActiveStep, 50);
        } catch (err) {
            // Ignore cross-origin restrictions if embedded externally
        }
    })();
    </script>
    """, height=0)


# =================================================================================
# SCREEN 2: MY SKIN PLAN (DEDUCED VIA FORWARD CHAINING)
# =================================================================================
elif st.session_state.page == "plan":
    # Always start at the top when opening My Skin Plan
    if st.session_state.pop("scroll_plan_top", False):
        visit_token = st.session_state.get("plan_visit_id", 0)
        components.html(f"""
        <!-- visit-{visit_token} -->
        <script>
        (function() {{
            try {{
                const parentWin = window.parent;
                const parentDoc = parentWin.document;
                function scrollTopAll() {{
                    parentWin.scrollTo({{ top: 0, behavior: "instant" }});
                    const selectors = [
                        'section[data-testid="stMain"]',
                        '[data-testid="stAppViewContainer"]',
                        'section.main'
                    ];
                    selectors.forEach(sel => {{
                        const el = parentDoc.querySelector(sel);
                        if (el) el.scrollTop = 0;
                    }});
                    if (parentDoc.documentElement) parentDoc.documentElement.scrollTop = 0;
                    if (parentDoc.body) parentDoc.body.scrollTop = 0;
                }}
                scrollTopAll();
                parentWin.requestAnimationFrame(scrollTopAll);
                setTimeout(scrollTopAll, 80);
            }} catch (e) {{}}
        }})();
        </script>
        """, height=0)

    user_facts = st.session_state.user_data
    inferred_facts, fired_rules = forward_chaining(user_facts, RULES)

    if st.button("← Back to consultation", key="back_to_consult"):
        st.session_state.page = "consultation"
        st.rerun()

    st.caption("YOUR SKIN, DECODED")

    head_col1, head_col2 = st.columns([3, 1])
    with head_col1:
        st.markdown("<h1 style='font-size: 36px; font-weight: 800; margin: 0;'>A little clarity. A kinder routine.</h1>", unsafe_allow_html=True)
        st.markdown("<p style='color: #6C726E; font-size: 14px;'>Preview a sample rule-based plan. Clinical recommendations require professional review.</p>", unsafe_allow_html=True)
    with head_col2:
        show_reasoning = st.button("How it was deduced ↗", type="primary")

    if show_reasoning:
        with st.expander("🔍 Complete Rule-Based Reasoning Trace", expanded=True):
            st.markdown("### Production Rules Fired (Forward Chaining Sequence):")
            for r in fired_rules:
                st.markdown(f"**[{r['id']}]** {r['explanation']}")
                st.caption(f"Conditions satisfied: {r['conditions']}")
                st.divider()

    display_name = (user_facts.get("user_name") or "").strip()
    profile_badge = (
        f"{display_name.upper()}'S SKIN PROFILE"
        if display_name and display_name != "Anonymous"
        else "YOUR SKIN PROFILE"
    )
    st.markdown(f"""
    <div class="profile-hero">
        <div>
            <div style="font-size: 11px; font-weight: 800; color: #2D6A4F; letter-spacing: 0.5px;">{profile_badge}</div>
            <div class="profile-hero-title">{user_facts.get('skin_type', 'Dry')}, with a sensitive side.</div>
            <div class="profile-hero-meta">Age {user_facts.get('age_group')} &nbsp;/&nbsp; {user_facts.get('skin_subtype')} &nbsp;/&nbsp; {user_facts.get('internal_type', user_facts.get('concern'))} {user_facts.get('concern')}</div>
        </div>
        <div style="text-align: right;">
            <div style="background: #FFF2D6; border: 1px solid #F6D389; padding: 6px 14px; border-radius: 9999px; font-size: 12px; font-weight: 700; color: #8C4E08;">Sensitivity Alert: High active caps applied</div>
            <div style="font-size: 11.5px; color: #557262; margin-top: 6px;">Conservative limits take priority in this plan.</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("""
    <div class="friendly-derm-card">
        <div style="display: flex; align-items: center; gap: 14px;">
            <div style="font-size: 24px;">🛡️</div>
            <div>
                <div style="font-weight: 800; font-size: 14.5px; color: #1C2421;">A Friendly Derm Reminder</div>
                <div style="font-size: 12.5px; color: #5B4823; line-height: 1.45;">
                    <b>skinfluenced</b> is a decision-support guide, not a medical diagnosis. If you experience persistent cystic flare-ups, severe redness, or broken skin barriers, always consult a board-certified dermatologist before introducing strong actives.
                </div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("<h3 style='font-weight: 800; margin-bottom: 4px;'>Targeted care, thoughtfully balanced.</h3>", unsafe_allow_html=True)
    st.caption("Candidate actives for clinician review. These are not instructions to layer or combine treatments.")

    act1 = inferred_facts.get("primary_active", "Salicylic Acid")
    conc1 = inferred_facts.get("primary_conc", "0.5%")
    role1 = inferred_facts.get("primary_role", "Pore-focused active")

    act2 = inferred_facts.get("balance_active", "Zinc PCA")
    conc2 = inferred_facts.get("balance_conc", "0.5%")
    role2 = inferred_facts.get("balance_role", "Oil-balance support")

    act3 = inferred_facts.get("target_active", "Benzoyl Peroxide")
    conc3 = inferred_facts.get("target_conc", "2.5%")
    role3 = inferred_facts.get("target_role", "Acne-focused active")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(f"""
        <div class="active-card">
            <span class="active-step-label">01 / CLEAR</span>
            <div class="active-name">{act1}</div>
            <div class="active-percentage">{conc1}</div>
            <div class="active-role">{role1}</div>
            <div class="active-bar"></div>
            <div class="active-footer-meta">
                <span>Sensitive-skin cap applied</span>
                <span>0–2%</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

    with c2:
        st.markdown(f"""
        <div class="active-card">
            <span class="active-step-label">02 / BALANCE</span>
            <div class="active-name">{act2}</div>
            <div class="active-percentage">{conc2}</div>
            <div class="active-role">{role2}</div>
            <div class="active-bar"></div>
            <div class="active-footer-meta">
                <span>Within configured range</span>
                <span>0–1%</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

    with c3:
        st.markdown(f"""
        <div class="active-card">
            <span class="active-step-label">03 / TARGET</span>
            <div class="active-name">{act3}</div>
            <div class="active-percentage">{conc3}</div>
            <div class="active-role">{role3}</div>
            <div class="active-bar"></div>
            <div class="active-footer-meta">
                <span>Start only with clinical guidance</span>
                <span>0–5%</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

    st.markdown("""
    <div class="barrier-soothing-container">
        <div>
            <div style="font-weight: 800; font-size: 13.5px; color: #284E3A;">A softer landing for your barrier</div>
            <div style="font-size: 12px; color: #557262;">Soothing agents considered alongside targeted care.</div>
        </div>
        <div>
            <span class="chip chip-purple">Centella Asiatica</span>
            <span class="chip chip-yellow">Aloe Vera</span>
            <span class="chip chip-white">Chamomile</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

    exclusions = inferred_facts.get("avoid_actives", ["Retinol avoided due to Age 14–18 & Sensitivity = Yes."])
    exclusion_text = " ".join(exclusions)
    st.markdown(f"""
    <div class="not-included-banner">
        <b>NOT INCLUDED:</b> {exclusion_text}
    </div>
    """, unsafe_allow_html=True)

    st.markdown("<h3 style='font-weight: 800; margin-bottom: 2px;'>Your 3-step foundation</h3>", unsafe_allow_html=True)
    st.caption("Click any step to reveal detailed dermatological reasoning and application guidance.")

    cleanser_name = inferred_facts.get("cleanser", "Gentle Non-Stripping Cream/Hydrating Gel Cleanser")
    moisturizer_name = inferred_facts.get("moisturizer", "Ceramide NP/AP/EOP + Hyaluronic Acid Cream")

    f1, f2, f3 = st.columns(3)

    with f1:
        st.markdown(f"""
        <details class="foundation-expand-card">
            <summary>
                <div class="step-circle">01</div>
                <div class="foundation-header-text">
                    <div style="font-weight: 800; font-size: 13.5px; color: #1C2421;">{cleanser_name}</div>
                    <div style="font-size: 12px; color: #6C726E;">A gentle, non-stripping cleanse.</div>
                </div>
                <div class="expand-caret">▾</div>
            </summary>
            <div class="foundation-detail-body">
                <p class="detail-heading">Why this matters for your barrier:</p>
                <p class="detail-text">Maintains your skin's natural pH 5.5 acid mantle without dissolving intercellular lipids. Harsh foaming sulfates cause micro-fissures that exacerbate breakouts.</p>
                <p class="detail-heading">Application Tip:</p>
                <p class="detail-text">Massage gently onto damp skin for 45–60 seconds using lukewarm water. Never scrub; pat dry lightly with a clean cotton towel.</p>
            </div>
        </details>
        """, unsafe_allow_html=True)

    with f2:
        st.markdown(f"""
        <details class="foundation-expand-card">
            <summary>
                <div class="step-circle">02</div>
                <div class="foundation-header-text">
                    <div style="font-weight: 800; font-size: 13.5px; color: #1C2421;">Targeted Active Serum</div>
                    <div style="font-size: 12px; color: #6C726E;">One clinician-approved active.</div>
                </div>
                <div class="expand-caret">▾</div>
            </summary>
            <div class="foundation-detail-body">
                <p class="detail-heading">Why this matters for your barrier:</p>
                <p class="detail-text">Directly targets follicular blockages and bacteria without over-saturating the stratum corneum. Limiting to one active at a time prevents pH clashes and contact dermatitis.</p>
                <p class="detail-heading">Application Tip:</p>
                <p class="detail-text">Dispense 2–3 drops onto clean, completely dry skin. Allow 90 seconds for cellular absorption before sealing with moisturizer.</p>
            </div>
        </details>
        """, unsafe_allow_html=True)

    with f3:
        st.markdown(f"""
        <details class="foundation-expand-card">
            <summary>
                <div class="step-circle">03</div>
                <div class="foundation-header-text">
                    <div style="font-weight: 800; font-size: 13.5px; color: #1C2421;">{moisturizer_name}</div>
                    <div style="font-size: 12px; color: #6C726E;">Moisturize; add sunscreen in morning.</div>
                </div>
                <div class="expand-caret">▾</div>
            </summary>
            <div class="foundation-detail-body">
                <p class="detail-heading">Why this matters for your barrier:</p>
                <p class="detail-text">Replenishes the physiological 3:1:1 lipid ratio (ceramides, cholesterol, free fatty acids) to prevent transepidermal water loss (TEWL). Daytime broad-spectrum SPF prevents UV degradation of collagen.</p>
                <p class="detail-heading">Application Tip:</p>
                <p class="detail-text">Warm a pea-sized amount between fingertips and press into skin. In the morning, always follow with 1/4 teaspoon broad-spectrum SPF 50+ as your final shield.</p>
            </div>
        </details>
        """, unsafe_allow_html=True)

    st.markdown("<br><p style='font-size: 11.5px; color: #8C928E; text-align: left;'>Decision support system. Consult a certified dermatologist for persistent medical conditions.</p>", unsafe_allow_html=True)


# =================================================================================
# SCREEN 3: INGREDIENT LIBRARY
# =================================================================================
elif st.session_state.page == "library":
    st.caption("EVIDENCE-BASED FORMULATIONS")
    st.markdown("<h1 style='font-size: 36px; font-weight: 800; margin: 0;'>Ingredient Library</h1>", unsafe_allow_html=True)
    st.markdown("<p style='color: #6C726E; font-size: 14px;'>Explore vetted skincare actives, scientific functions, and safe concentration ranges.</p>", unsafe_allow_html=True)

    ing_c1, ing_c2 = st.columns(2)
    with ing_c1:
        st.markdown("""
        <div class="info-card-white">
            <h4 style="color: #284E3A; font-weight: 800; margin-top: 0;">Salicylic Acid (BHA)</h4>
            <p style="font-size: 13px; color: #4B524E;"><b>Concentration Range:</b> 0.5% – 2.0%</p>
            <p style="font-size: 13px; color: #4B524E;"><b>Action:</b> Lipid-soluble exfoliant that penetrates deep inside pores to dissolve dead skin cells and oxidized sebum.</p>
        </div>
        <div class="info-card-white">
            <h4 style="color: #284E3A; font-weight: 800; margin-top: 0;">Zinc PCA</h4>
            <p style="font-size: 13px; color: #4B524E;"><b>Concentration Range:</b> 0.5% – 1.0%</p>
            <p style="font-size: 13px; color: #4B524E;"><b>Action:</b> Regulates sebum excretion and mitigates redness without disrupting the skin barrier.</p>
        </div>
        """, unsafe_allow_html=True)

    with ing_c2:
        st.markdown("""
        <div class="info-card-white">
            <h4 style="color: #284E3A; font-weight: 800; margin-top: 0;">Benzoyl Peroxide</h4>
            <p style="font-size: 13px; color: #4B524E;"><b>Concentration Range:</b> 2.5% – 5.0%</p>
            <p style="font-size: 13px; color: #4B524E;"><b>Action:</b> Potent antimicrobial agent that targets Cutibacterium acnes bacteria. 2.5% matches 10% efficacy with far less peeling.</p>
        </div>
        <div class="info-card-white">
            <h4 style="color: #284E3A; font-weight: 800; margin-top: 0;">Centella Asiatica (Cica)</h4>
            <p style="font-size: 13px; color: #4B524E;"><b>Concentration Range:</b> Botanical Extracts & Isolates</p>
            <p style="font-size: 13px; color: #4B524E;"><b>Action:</b> Rich in madecassoside and asiaticoside to accelerate wound recovery, calm erythema, and rebuild ceramides.</p>
        </div>
        """, unsafe_allow_html=True)


# =================================================================================
# SCREEN 4: ADMIN-ONLY SYSTEM TESTING HISTORY (PASSCODE LOCKED)
# =================================================================================
elif st.session_state.page == "admin":
    if st.button("← Back to consultation", key="back_to_consult"):
        st.session_state.page = "consultation"
        st.rerun()

    if not st.session_state.admin_authenticated:
        _, auth_col, _ = st.columns([1, 1.4, 1])
        with auth_col:
            st.markdown("""
            <div class="info-card-green" style="margin-bottom: 16px;">
                <span style="font-size: 11px; font-weight: 800; color: #2D6A4F; letter-spacing: 0.6px;">RESTRICTED ACCESS</span>
                <h2 style="font-size: 26px; font-weight: 800; color: #284E3A; margin: 6px 0 8px 0;">Admin Testing Portal</h2>
                <p style="font-size: 13.5px; color: #3E5A4D; line-height: 1.5; margin: 0;">
                    System testing history is restricted to evaluators and administrators to protect user privacy.
                </p>
            </div>
            """, unsafe_allow_html=True)

            passcode_input = st.text_input(
                "Enter Admin Passcode",
                type="password",
                placeholder="Enter passcode...",
                key="admin_passcode_input"
            )
            if st.button("Unlock Testing History →", type="primary"):
                if passcode_input == get_admin_passcode():
                    st.session_state.admin_authenticated = True
                    st.rerun()
                else:
                    st.error("Incorrect passcode. Please try again.")
    else:
        hdr_col1, hdr_col2 = st.columns([3.2, 1])
        with hdr_col1:
            st.caption("ADMINISTRATION · SYSTEM EVALUATION LOG")
            st.markdown("<h1 style='font-size: 36px; font-weight: 800; margin: 0;'>System Testing History</h1>", unsafe_allow_html=True)
            st.markdown("<p style='color: #6C726E; font-size: 14px;'>Track how many users have tested the consultation system and review the deduced rule outputs.</p>", unsafe_allow_html=True)
        with hdr_col2:
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button("🔒 Lock Admin View", key="lock_admin_view"):
                st.session_state.admin_authenticated = False
                st.rerun()

        history = load_test_history()
        db_mode, db_err = st.session_state.get("db_status", ("Local JSON", None))
        if db_err:
            st.error(f"Database connection issue ({db_mode}): {db_err}")
        else:
            st.caption(f"Storage backend: **{db_mode}** · Timestamps in Malaysia Time (UTC+8)")

        total_tests = len(history)
        sensitive_count = sum(1 for r in history if r.get("sensitivity") == "Yes")
        sensitive_pct = f"{round((sensitive_count / total_tests) * 100)}%" if total_tests else "0%"

        top_concern = Counter(r.get("concern", "—") for r in history).most_common(1)[0][0] if total_tests else "—"
        top_skin_type = Counter(r.get("skin_type", "—") for r in history).most_common(1)[0][0] if total_tests else "—"

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            st.markdown(f"""
            <div class="history-kpi-card highlight">
                <div class="history-kpi-label">Total System Tests</div>
                <div class="history-kpi-value">{total_tests}</div>
                <div class="history-kpi-sub">Completed consultations logged</div>
            </div>
            """, unsafe_allow_html=True)

        with k2:
            st.markdown(f"""
            <div class="history-kpi-card">
                <div class="history-kpi-label">Sensitive Profiles</div>
                <div class="history-kpi-value">{sensitive_count}</div>
                <div class="history-kpi-sub">{sensitive_pct} of total testers</div>
            </div>
            """, unsafe_allow_html=True)

        with k3:
            st.markdown(f"""
            <div class="history-kpi-card">
                <div class="history-kpi-label">Top Concern</div>
                <div class="history-kpi-value" style="font-size: 22px;">{top_concern}</div>
                <div class="history-kpi-sub">Most tested skin issue</div>
            </div>
            """, unsafe_allow_html=True)

        with k4:
            st.markdown(f"""
            <div class="history-kpi-card">
                <div class="history-kpi-label">Top Skin Type</div>
                <div class="history-kpi-value" style="font-size: 22px;">{top_skin_type}</div>
                <div class="history-kpi-sub">Most common tester profile</div>
            </div>
            """, unsafe_allow_html=True)

        if not history:
            st.markdown("""
            <div class="info-card-white" style="text-align: center; padding: 40px 28px;">
                <h3 style="margin: 0 0 8px 0; color: #284E3A; font-weight: 800;">No system tests recorded yet</h3>
                <p style="font-size: 13.5px; color: #6C726E; margin: 0;">
                    Go to <b>Consultation</b>, select a skin profile, and click <b>View my skin plan →</b> to record the first test run.
                </p>
            </div>
            """, unsafe_allow_html=True)
        else:
            display_rows = [
                {
                    "Test #": r.get("test_id", r.get("id")),
                    "Tester Name": r.get("user_name") or "Anonymous",
                    "Date & Time (MYT)": r.get("timestamp"),
                    "Age Group": r.get("age_group"),
                    "Skin Type": r.get("skin_type"),
                    "Subtype": r.get("skin_subtype"),
                    "Sensitive": r.get("sensitivity"),
                    "Primary Concern": r.get("concern"),
                    "Concern Subtype": r.get("concern_subtype", "—"),
                    "Recommended Primary Active": r.get("primary_active"),
                    "Rules Fired": r.get("rules_fired"),
                }
                for r in reversed(history)
            ]

            st.markdown("#### Recorded Test Submissions")
            st.dataframe(display_rows, use_container_width=True, hide_index=True)

            csv_buffer = io.StringIO()
            writer = csv.DictWriter(csv_buffer, fieldnames=list(display_rows[0].keys()))
            writer.writeheader()
            writer.writerows(display_rows)

            act_col1, act_col2 = st.columns([1.4, 2.6])
            with act_col1:
                st.download_button(
                    label="Download Testing Log (CSV) ↓",
                    data=csv_buffer.getvalue(),
                    file_name="skinfluenced_testing_history.csv",
                    mime="text/csv",
                    type="primary"
                )

            with act_col2:
                with st.expander("Admin: Clear Testing History"):
                    st.caption("Use this only if you want to reset all saved test records before a new evaluation round.")
                    confirm_clear = st.checkbox("Confirm permanent deletion of all testing records")
                    if st.button("Clear all records", disabled=not confirm_clear):
                        clear_test_history()
                        st.rerun()