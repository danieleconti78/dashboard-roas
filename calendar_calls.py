"""Legge le call fissate dal calendario 'Accademia Italiana Sportiva' e le attribuisce al corso."""
import datetime as dt, re
from collections import defaultdict
from google.oauth2 import service_account
from googleapiclient.discovery import build

CAL = "accademiaitalianasportiva@gmail.com"
# (regex su titolo normalizzato, corso). Ordine: specifico -> generico. "corso più probabile".
RULES = [
    (r"pugil|\bboxe\b", "Preparatore Atletico Pugilato"),
    (r"parto", "Ginnastica pre e post parto"),
    (r"ludic|motori[ao]", "Istruttore Attivita Ludico Motorie"),
    (r"cadillac", "Pilates Cadillac"), (r"\bchair\b", "Pilates Chair"),
    # presenza: esclusa dall'online; la sede si conta dal registro promemoria (calls_from_log)
    (r"(?=.*pres)(?=.*(ref|reformer|mat|pilat))", None),
    (r"(?=.*\b(prato|milano|roma|riccione|piacenza|matera|tortona|massa|carrara|napoli|torino)\b)(?=.*\b(ref|reformer|pilates)\b)", None),
    (r"\bvolley\b", "Match Analyst Pallavolo"), (r"\bbasket\b", "Match Analyst Basket"),
    (r"\bmental\b", "Mental Coach"), (r"\bfutsal\b", "Calcio a 5 (Futsal)"),
    (r"\brunn?\b|running", "Istruttore Running"),
    (r"\bref\b|reformer", "Pilates Reformer"), (r"\bpilates\b|matwork|\bmat\b", "Pilates Matwork"),
    (r"\bpersonal\b", "Personal Trainer"),
    (r"\btennis\b", "Istruttore Tennis"), (r"\bpadel\b", "Istruttore Padel"),
    (r"nordic|nordik|walking", "Istruttore Nordik e Walking"), (r"\byoga\b", "Istruttore Yoga"),
    (r"bodybuilding|body building", "Istruttore Bodybuilding 1° livello"),
    (r"massaggio", "Massaggio Sportivo"), (r"posturale|ginnastica", "Ginnastica Posturale"),
    (r"sett?\s*giov|settore giovanile", "Settore Giovanile a 11"),
    (r"prima\s*sq|prima squadra", "Prima Squadra a 11"),
    (r"osservatore|\boss\b", "Osservatore"),
    (r"direttore|\bd\s*s\b|\bds\b", "Direttore Sportivo"),
    (r"portieri|\bport\b", "Portieri"),
    (r"istr\s*sc|istru\s*sc|scuola calcio|\bisc\b", "Istruttore Scuola Calcio"),
    (r"\bmatch\b|analyst", "Match Analyst a 11"),
    (r"\bistr\b|istruttore", "Istruttore Scuola Calcio"),
]

def course_of(title):
    n = re.sub(r"[^a-z0-9]+", " ", (title or "").lower())
    for pat, c in RULES:
        if re.search(pat, n):
            return c
    return None

# --- Call dal registro promemoria (Promemoria_Call_Log, foglio lead AIC; colonna I = titolo del calendario). ---
# Copre TUTTI i calendari delle call (CAL e' uno solo) dal 24/9/2026: da li' si prendono Pugilato (scritto "boxe")
# e Reformer in presenza, che i commerciali scrivono "ref pres roma <tel>", "roma ref <tel>" o solo "roma <tel>".
PUGILATO = "Preparatore Atletico Pugilato"
NON_VENDITA = r"saldo|livel|\bliv\b|secondo|massag|organizzativ|formazione|riunione|colloquio"
CORSI_LOG = ("", "-", "Pilates Reformer", "Pilates Matwork")   # corso letto dal registro: gli altri non sono presenza


def _titolo(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def presenza_of(title, corso_log, phone, sedi, contatti):
    """Corso 'Reformer presenza <Citta>' di una call, "?" se e' in presenza ma la sede non si capisce, None se non lo e'.
    sedi = corsi in presenza noti; contatti = {corso: contatti dei lead} (sede dal telefono se il titolo non la dice)."""
    n = _titolo(title)
    if (corso_log or "").strip() not in CORSI_LOG or re.search(NON_VENDITA, n):
        return None
    for c in sedi:
        citta = _titolo(c.replace("Reformer presenza", ""))
        if re.search(r"\b(" + "|".join(citta.split()) + r")\b", n):   # "Massa Carrara": basta una delle due parole
            return c
    if not re.search(r"\bpres(enza)?\b", n):
        return None
    trovate = [c for c in sedi if phone and "p:" + phone in contatti.get(c, {})]
    return trovate[0] if len(trovate) == 1 else "?"


def calls_from_log(rows, sedi, contatti):
    """Righe A:I del registro -> ({(corso, giorno): call}, primo giorno del registro, call in presenza senza sede)."""
    from contacts import norm_phone
    from leads import _date
    out, visti, primo, senza_sede = defaultdict(int), set(), None, 0
    for r in rows:
        d = _date(r[0]) if r else None
        if d is None: continue
        g = lambda i: str(r[i]).strip() if len(r) > i else ""
        primo = min(primo or d, d)
        c = PUGILATO if g(5) == PUGILATO else presenza_of(g(8), g(5), norm_phone(g(3)), sedi, contatti)
        if c is None or (d, g(3), g(8)) in visti:      # stessa call registrata due volte
            continue
        visti.add((d, g(3), g(8)))
        if c == "?": senza_sede += 1
        else: out[(c, d)] += 1
    return out, primo, senza_sede


def merge_log(calls, log, primo, sedi):
    """Dal primo giorno del registro in poi, Pugilato e presenza vengono SOLO dal registro (niente doppioni)."""
    if primo is None:
        return calls                                   # registro non letto: resta il calendario
    speciali = set(sedi) | {PUGILATO}
    out = defaultdict(int, {k: v for k, v in calls.items() if not (k[0] in speciali and k[1] >= primo)})
    for k, v in log.items(): out[k] += v
    return out


def _svc():
    creds = service_account.Credentials.from_service_account_file(
        "secrets/key.json", scopes=["https://www.googleapis.com/auth/calendar.readonly"])
    return build("calendar", "v3", credentials=creds, cache_discovery=False)

def read_calls(days=70):
    svc = _svc()
    end = dt.datetime.utcnow() + dt.timedelta(days=1)
    start = end - dt.timedelta(days=days+1)
    calls = defaultdict(int); unmatched = []
    page = None
    while True:
        r = svc.events().list(calendarId=CAL, timeMin=start.isoformat()+"Z", timeMax=end.isoformat()+"Z",
                              singleEvents=True, maxResults=2500, pageToken=page).execute()
        for e in r.get("items", []):
            s = e.get("start", {}); ds = s.get("date") or (s.get("dateTime","")[:10])
            try: d = dt.date.fromisoformat(ds)
            except Exception: continue
            c = course_of(e.get("summary"))
            if c: calls[(c, d)] += 1
            else: unmatched.append(e.get("summary"))
        page = r.get("nextPageToken")
        if not page: break
    return calls, unmatched

if __name__ == "__main__":
    calls, un = read_calls(70)
    tot = defaultdict(int)
    for (c, d), n in calls.items(): tot[c] += n
    print(f"{'CORSO':30}{'CALL (70gg)':>12}")
    for c, n in sorted(tot.items(), key=lambda x: -x[1]): print(f"{c:30}{n:>12}")
    print(f"\nNON riconosciute: {len(un)}")
    for t in un[:15]: print("   ?", t)
