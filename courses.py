"""Matcher corso da nome inserzione/adset Meta. Per-account, regole specifiche->generiche."""
import re, unicodedata

# (corso_canonico, regex sul nome NORMALIZZATO). Ordine = priorità (prima la più specifica).
RULES = {
    "CALCIO": [
        ("Calcio a 5 (Futsal)",       r"\b(c5|c7|futsal)\b|calcio a 5"),
        ("Direttore Sportivo",        r"\b(ds|direttore)\b"),
        ("Istruttore Scuola Calcio",  r"\b(isc|istruttore)\b"),
        ("Portieri",                  r"\bportieri\b"),
        ("Osservatore",               r"\b(oss|osservatore)\b"),
        ("Match Analyst a 11",        r"\bmatch\b"),
        ("Mental Coach",              r"\bmental\b"),
    ],
    "SPORTIVA": [
        ("Match Analyst Basket",      r"\bbasket\b"),
        ("Match Analyst Pallavolo",   r"\bvolley\b"),
        ("Mental Coach",              r"\bmental\b"),
        ("Preparatore Atletico Pugilato", r"pugil"),
        ("Istruttore Attivita Ludico Motorie", r"ludic|motori[ao]"),
        ("Massaggio Sportivo",        r"massag"),
        ("Ginnastica pre e post parto", r"parto"),
        ("Ginnastica Posturale Prato",  r"postural"),
        ("Preparazione Atletica Prato", r"prep atletic"),
        ("Benessere Project Prato",     r"benessere"),
        ("Pilates Cadillac",          r"cadillac"),
        ("Pilates Chair",             r"\bchair\b"),
        ("Istruttore Tennis",         r"\btennis\b"),
        ("Istruttore Padel",          r"\bpadel\b"),
        ("Istruttore Nordik e Walking", r"walking|nordi[ck]"),
        ("Istruttore Yoga",           r"\byoga\b"),
        ("Istruttore Running",        r"\brunning\b"),
        ("Pilates Matwork",           r"\b(mat|matwork)\b"),       # 'mat' abbreviato o 'matwork' per esteso
        ("Pilates Reformer",          r"\b(ref|reformer)\b"),      # 'ref' abbreviato o 'reformer' per esteso
    ],
}

PRESENZA_CITIES = ("Prato", "Torino", "Milano", "Roma", "Riccione")


def presenza_course(city: str):
    return f"Reformer presenza {city}"


def is_second_level(text: str):
    """True se e' un 2° livello (rimonetizzazione di chi ha gia' fatto il 1°), non acquisizione da ads."""
    n = _norm(text)
    return "2 livello" in n or "secondo livello" in n


def city_of(text: str):
    """Estrae la citta in presenza da MODALITA'/corso (es. 'Presenza PRATO' -> 'Prato')."""
    n = _norm(text)
    if "milano" in n or "mlano" in n:
        return "Milano"
    if "torino" in n:
        return "Torino"
    if "prato" in n:
        return "Prato"
    if "riccione" in n:
        return "Riccione"
    if re.search(r"\b(massa|carrara)\b", n):      # parola intera: no 'massaggio'
        return "Massa Carrara"
    if re.search(r"\broma\b", n):     # parola intera: no 'romano', no 'romagna'
        return "Roma"
    # sedi NUOVE riconosciute dal formato, senza elenco: "Citta_80km_..." (adset) o "Presenza CITTA" (segreteria)
    m = re.match(r"([a-z]+(?: [a-z]+)?) \d+ ?km\b", n) or re.search(r"\bpresenza ([a-z]{3,})\b", n)
    if m and m.group(1) not in ("online", "pilates", "reformer", "matwork", "ref", "mat"):
        return m.group(1).title()
    return None


# Sigle sede nel nome dell'ad ("CentroIT_RM_...", "ref_pres_RN_..."): servono quando il gruppo non ha la citta'
# (centro_italia_pilates_ref_pres).
SIGLE = {"rm": "Roma", "rn": "Riccione", "pc": "Piacenza", "mt": "Matera", "mi": "Milano",
         "ms": "Massa Carrara", "na": "Napoli"}


def city_of_ad(text: str):
    """Sede dal nome di un'ad in presenza: nome intero o sigla subito dopo 'centroit'/'ref pres'."""
    n = _norm(text)
    m = re.search(r"\b(?:centroit|ref pres) ([a-z]+)\b", n)
    if not m:
        return None
    return SIGLE.get(m.group(1)) or (m.group(1).title() if m.group(1) in ("tortona", "matera", "piacenza", "napoli") else None)


def _norm(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)   # underscore, trattini, pipe -> spazio
    return re.sub(r"\s+", " ", s).strip()


def match_course(account: str, *names: str):
    """Prova ogni nome in ordine (ad_name, poi adset_name). Ritorna corso o None.
    Eccezione SPORTIVA: i corsi in PRESENZA (token citta su ad o adset) hanno priorita' assoluta,
    perche' l'ad puo' chiamarsi solo 'ref_pres' mentre la citta sta nell'adset (Prato_/Torino_/Mlano_)."""
    norms = [_norm(n) for n in names if n]
    if account == "SPORTIVA" and any("massag" in n for n in norms):
        j = " ".join(norms)
        city = city_of(j) or ("Prato" if "toscana" in j else "Milano" if "lombardia" in j else "Torino" if "piemonte" in j else None)
        return f"Massaggio presenza {city}" if city else "Massaggio Sportivo"
    if account == "SPORTIVA":
        for n in norms:
            c = city_of(n)
            # la citta' indica una sede Reformer solo se l'inserzione e' di pilates/reformer
            # (es. "massaggio_prato_..." e' Massaggio Sportivo, non Reformer presenza Prato)
            if c and re.search(r"\b(ref|reformer|pilates|mat|matwork|pres)\b", " ".join(norms)) \
                    and not re.search(r"massag|ludic|pugil|mental|running|tennis|padel|yoga|postural|prep atlet|benessere|parto", " ".join(norms)):
                return presenza_course(c)
        c = city_of_ad(names[0]) if names else None    # nessuna citta' nel gruppo: sigla nel nome dell'ad
        if c:
            return presenza_course(c)
    if account == "CALCIO" and any("individual" in n for n in norms):   # Individual Club: 20 ore in una societa' (dic 2026)
        j = " ".join(norms)
        if re.search(r"\b(oss|osservatore)\b", j):
            return "Osservatore Individual Club"
        if re.search(r"\bmatch\b", j):
            return "Match Analyst Individual Club"
    if account == "CALCIO" and any(re.search(RULES["CALCIO"][0][1], n) for n in norms):
        return RULES["CALCIO"][0][0]   # gruppo "Istruttore Calcio a 5": le ad si chiamano "isc_5_...", non sono Scuola Calcio
    rules = RULES.get(account, [])
    for n in norms:
        for course, pat in rules:
            if re.search(pat, n):
                return course
    return None


# --- Mapping nomi corso del FOGLIO (chiusure) -> corso canonico (= chiavi spesa). ---
# Solo corsi PUBBLICIZZATI; gli altri (a 5, prima squadra, settore giovanile, ecc.) -> None.
# Regole su testo normalizzato, ordine specifico->generico. Tuple di (parole_richieste, corso).
SHEET_RULES = [
    (("osservatore", "individual"), "Osservatore Individual Club"),
    (("match", "individual"),       "Match Analyst Individual Club"),
    (("match", "analyst", "basket"), "Match Analyst Basket"),
    (("match", "analyst", "volley"), "Match Analyst Pallavolo"),
    (("match", "analyst", "a 11"),   "Match Analyst a 11"),
    (("mental",),                    "Mental Coach"),
    (("pugilato",),                  "Preparatore Atletico Pugilato"),
    (("ludic",),                     "Istruttore Attivita Ludico Motorie"),
    (("motori",),                    "Istruttore Attivita Ludico Motorie"),
    (("massaggio",),                 "Massaggio Sportivo"),
    (("parto",),                     "Ginnastica pre e post parto"),
    (("cadillac",),                  "Pilates Cadillac"),
    (("chair",),                     "Pilates Chair"),
    (("tennis",),                    "Istruttore Tennis"),
    (("padel",),                     "Istruttore Padel"),
    (("walking",),                   "Istruttore Nordik e Walking"),
    (("yoga",),                      "Istruttore Yoga"),
    (("futsal",),                    "Calcio a 5 (Futsal)"),
    (("portieri a 5",),              "Calcio a 5 (Futsal)"),
    (("reformer", "presenza"),       "Pilates Reformer presenza"),  # presenza PRIMA dell'online
    (("matwork", "presenza"),        "Pilates Matwork presenza"),
    (("reformer",),                  "Pilates Reformer"),   # online (+2°liv)
    (("matwork",),                   "Pilates Matwork"),
    (("istruttore", "running"),      "Istruttore Running"), # NB: NON "preparatore running"
    (("direttore", "sportivo"),      "Direttore Sportivo"),
    (("osservatore", "a 11"),        "Osservatore"),
    (("portieri", "a 11"),           "Portieri"),           # esclude "preparatore portieri a 5"
    (("istruttore", "calcio", "a 11"), "Istruttore Scuola Calcio"),
]


def match_sheet_course(name: str):
    """Nome corso dal foglio -> corso canonico pubblicizzato, o None se non pubblicizzato."""
    n = _norm(name)
    if not n:
        return None
    for words, course in SHEET_RULES:
        if all(w in n for w in words):
            return course
    return None


if __name__ == "__main__":
    tests = [
        ("CALCIO", "portieri_img70_card2 - m4 - Copia", "Open | Cost Cap 2,8€"),
        ("CALCIO", "img70_card2 - m3", "portieri"),
        ("CALCIO", "ds_1.6", "Direttore Sportivo"),
        ("CALCIO", "4_c1", "Istruttore Scuola Calcio"),
        ("CALCIO", "Direttore Sportivo IMMC3", ""),
        ("SPORTIVA", "mat__9", "Pilates"),
        ("SPORTIVA", "ref__4", "Pilates"),
        ("SPORTIVA", "match_analyst_basket_3", "Basket_1"),
        ("SPORTIVA", "match_volley_21 - m3", "Volley"),
        ("SPORTIVA", "mental_coach_6 – Copy", "Cost Cap - Open - All - 18+"),
        ("SPORTIVA", "pres_mat_TO_1", "Pilates"),
        ("CALCIO", "isc_5_vid_produzione_s7_h3", "Istruttore Calcio a 5 test 2"),
        ("CALCIO", "ic2_pixar_vo_match_B3_H5", "match_individual_m_25-40"),
        ("CALCIO", "ic_1", "osservatore_individual_m_25-40"),
        ("CALCIO", "isc_5_c2", "isc_IT_20-64_M"),
        ("SPORTIVA", "ref_pres_MS_febbraio_20-21_1", "Massa_Carrara_45km_pilates_ref_pres"),
        ("SPORTIVA", "ref_pres_NA_marzo_20-21_1", "Napoli_60km_pilates_ref_pres"),
        ("SPORTIVA", "CentroIT_RM_classe_V1_h1", "centro_italia_pilates_ref_pres"),
        ("SPORTIVA", "CentroIT_tortona_gennaio_23-24_1", "centro_italia_pilates_ref_pres"),
        ("CALCIO", "boh_generico", "Open | Cost Cap"),
    ]
    for acc, ad, adset in tests:
        print(f"{acc:9} {ad[:38]:38} | {adset[:22]:22} -> {match_course(acc, ad, adset)}")
