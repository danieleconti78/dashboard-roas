"""Funnel per singola ad (tabella "Ad del corso"): lead Meta -> contatto WhatsApp -> risposta -> call -> vendita.

Per ogni ad e per ogni giorno di ARRIVO del lead (coorte) conta: lead del foglio, contattati, risposte, call,
vendite e fatturato. Nel dataset finiscono SOLO numeri aggregati per ad: nessun nome, telefono, email o id lead.
Il front-end somma i giorni dell'intervallo scelto e stima vendite e ROAS di ogni ad (stesso metodo della
"classifica ad" del 2 dic 2026: correzione per pochi dati lungo il funnel + simulazione).

Collegamenti:
- lead -> ad: endpoint Meta <ad_id>/leads (serve un token con permesso leads_retrieval sulle Pagine).
  Token: secrets/meta_leads_token.txt se esiste, altrimenti secrets/meta_token.txt.
  Gli id gia' scaricati restano in cache/leadmap.json (gitignored, solo su questo computer): ogni giorno si
  scaricano solo i lead nuovi delle ad che hanno speso.
- lead -> risposta: tab AUTO dei fogli lead (G = contattato, I = stato WhatsApp, K = Risposta "si").
- lead -> call: Promemoria_Call_Log (foglio AIC, contiene anche AIS), per telefono, entro 30 giorni dal lead.
- lead -> vendita: Formazione26 (read_closures), per telefono/email, all'ULTIMO lead da ad della stessa persona
  nei 60 giorni prima dell'iscrizione.
"""
import os, json, time, urllib.parse, urllib.request, urllib.error, datetime as dt
from collections import defaultdict
import meta_spend
from meta_spend import get_all, ACCOUNTS, today_it
from contacts import norm_email, norm_phone

CACHE = "cache/leadmap.json"
SPAN_MAX = 180          # giorni di storico per la tabella ad (= preset piu' lungo "Ultimi 6 mesi")
CALL_GG, VEND_GG = 30, 60
CALL_LOG = ("1ZQbXj_h8UPW_T00C2oYt9bLr7etzL0gteUNQ-XEIitQ", "Promemoria_Call_Log")
ERRORI = []             # messaggi da mostrare in dashboard se qualcosa non si e' potuto leggere


def _token():
    p = "secrets/meta_leads_token.txt"
    return open(p).read().strip() if os.path.exists(p) else None   # None = token standard di meta_spend


def _nid(x):
    return "".join(ch for ch in str(x or "") if ch.isdigit())


def _keys(email, phone):
    out = set()
    e, p = norm_email(email), norm_phone(phone)
    if e: out.add("e:" + e)
    if p: out.add("p:" + p)
    return out


def _date(v):
    from leads import _date as d
    return d(v)


# ---------------------------------------------------------------- Meta: lead -> ad, stato delle ad
def fetch_leadmap(since):
    """{lead_id: (ad_id, 'AAAA-MM-GG')} per le ad con spesa da `since`, con cache incrementale."""
    try:
        cache = json.load(open(CACHE))
    except (FileNotFoundError, ValueError):
        cache = {}
    leads, fatto = cache.get("leads", {}), cache.get("fatto", {})
    tok, oggi = _token(), today_it()
    todo = []
    for ad_id, days in meta_spend.PER_AD_ID.items():
        spesi = [d for d, v in days.items() if v[0] > 0 and d >= since.isoformat()]
        if not spesi:
            continue
        last = fatto.get(ad_id)
        if last and max(spesi) < last:
            continue                     # nessuna spesa dopo l'ultimo scarico -> nessun lead nuovo
        start = dt.date.fromisoformat(last) - dt.timedelta(days=2) if last else since
        todo.append((ad_id, max(start, since)))
    print(f"  lead per ad: {len(todo)} ad da aggiornare ({len(leads)} lead in cache)")
    ok = 0
    for i, (ad_id, start) in enumerate(todo):
        ts = int(dt.datetime.combine(start, dt.time()).timestamp())
        try:
            rows = _get_leads(ad_id, ts, tok)
        except RuntimeError as e:
            msg = str(e)
            if ok == 0 and i >= 2:       # le prime 3 ad tutte rifiutate: e' il token, non le singole ad
                ERRORI.append("Il token Meta non puo' leggere i singoli lead (serve il permesso leads_retrieval): "
                              "risposte, call e vendite per ad non disponibili.")
                print("  (lead per ad saltati: token senza leads_retrieval)", msg[:120])
                return None
            print(f"  (lead ad {ad_id} saltati: {msg[:80]})")
            continue
        for x in rows:
            leads[_nid(x.get("id"))] = [ad_id, str(x.get("created_time", ""))[:10]]
        fatto[ad_id] = oggi.isoformat()
        ok += 1
        if i % 50 == 49:
            _save(leads, fatto)
    _save(leads, fatto)
    return {k: tuple(v) for k, v in leads.items()}


def _get_leads(ad_id, ts, tok):
    """Lead di un'ad creati dopo `ts` (paginato). Errore subito se Meta rifiuta (niente attese lunghe),
    attesa solo sui limiti di frequenza."""
    params = {"fields": "id,created_time", "limit": "500", "access_token": tok or meta_spend.TOKEN,
              "filtering": json.dumps([{"field": "time_created", "operator": "GREATER_THAN", "value": ts}])}
    url, rows = f"{meta_spend.API}/{ad_id}/leads?{urllib.parse.urlencode(params)}", []
    while url:
        for tent in range(4):
            try:
                with urllib.request.urlopen(url, context=meta_spend.CTX, timeout=120) as r:
                    data = json.load(r)
                break
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="ignore")
                limite = any(f'"code":{c},' in body.replace(" ", "") for c in (4, 17, 32, 613, 80004))
                if (limite or e.code >= 500) and tent < 3:
                    time.sleep(60); continue
                raise RuntimeError(f"Meta {e.code}: {body[:200]}")
        else:
            raise RuntimeError("Meta: nessuna risposta")
        rows += data.get("data", [])
        url = (data.get("paging") or {}).get("next")
        time.sleep(0.2)
    return rows


def _save(leads, fatto):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    tmp = CACHE + ".tmp"
    json.dump({"leads": leads, "fatto": fatto}, open(tmp, "w"))
    os.replace(tmp, CACHE)


def fetch_status(ad_ids):
    """{ad_id: 'attiva'|'in pausa'|'eliminata'|...} dallo stato effettivo Meta."""
    nomi = {"ACTIVE": "attiva", "PAUSED": "in pausa", "CAMPAIGN_PAUSED": "in pausa", "ADSET_PAUSED": "in pausa",
            "DELETED": "eliminata", "ARCHIVED": "archiviata", "DISAPPROVED": "rifiutata", "WITH_ISSUES": "con problemi",
            "PENDING_REVIEW": "in revisione", "IN_PROCESS": "in revisione"}
    out, ids = {}, sorted(ad_ids)
    by_acc = defaultdict(list)
    for a in ids:
        by_acc[ACCOUNTS.get(meta_spend.AD_INFO.get(a, ("",))[0], "")].append(a)
    for acc, lst in by_acc.items():
        if not acc:
            continue
        for i in range(0, len(lst), 50):
            try:
                for r in get_all(f"{acc}/ads", {"fields": "id,effective_status", "limit": "100", "filtering": json.dumps(
                        [{"field": "id", "operator": "IN", "value": lst[i:i + 50]},
                         {"field": "effective_status", "operator": "IN", "value": list(nomi)}])}):
                    out[r["id"]] = nomi.get(r.get("effective_status"), str(r.get("effective_status", "")).lower())
            except RuntimeError as e:
                print("  (stato ad saltato:", str(e)[:80], ")")
    return out


# ---------------------------------------------------------------- fogli: lead, call
def read_sheet_leads(svc):
    """{lead_id: {d, k(chiavi contatto), cont, risp, nc}} dai tab AUTO (AIC + AIS)."""
    from leads import auto_tabs, batch_get
    out = {}
    for sid, tabs in auto_tabs(svc).items():
        got = batch_get(svc, sid, [f"{t}!A2:K" for t in tabs])
        for tab in tabs:
            for r in got.get(f"{tab}!A2:K", []):
                g = lambda i: str(r[i]).strip() if len(r) > i and r[i] is not None else ""
                lid, d = _nid(g(5)), _date(g(0))
                if not lid or d is None or "test@meta" in g(3):
                    continue
                stato = g(8).lower()
                nc = (not g(6)) or stato.startswith("non ") or stato.startswith("modulo non")
                out[lid] = {"d": d, "k": _keys(g(3), g(2)), "nc": nc,
                            "risp": g(10).lower()[:2] in ("si", "sì")}
    return out


def read_call_phones(svc):
    """{telefono normalizzato: [date call]} dal registro call."""
    from leads import batch_get
    sid, tab = CALL_LOG
    rows = batch_get(svc, sid, [f"{tab}!A2:D"]).get(f"{tab}!A2:D", [])
    out = defaultdict(list)
    for r in rows:
        d = _date(r[0]) if r else None
        p = norm_phone(r[3]) if len(r) > 3 else None
        if d and p:
            out[p].append(d)
    if not rows:
        ERRORI.append("Registro call (Promemoria_Call_Log) non leggibile: colonna Call delle ad a zero.")
    return out


# ---------------------------------------------------------------- unione
META_GG = 88            # Meta restituisce i singoli lead solo degli ultimi 90 giorni


def _riprendi(ser, prev, prima_di):
    """Riporta da `prev` (tabella ad gia' pubblicata) foglio/contattati/risposte/call/vendite/fatturato dei lead
    arrivati prima di `prima_di`, dove il dato nuovo manca o e' piu' povero. Spesa e lead Meta restano quelli nuovi."""
    for x in (prev or {}).get("ads", []):
        for d, v in x["d"].items():
            if d < prima_di and x["id"] in ser and d in ser[x["id"]] and v[2] > ser[x["id"]][d][2]:
                ser[x["id"]][d][2:] = v[2:]


def build_ads(svc, closures, span_days, dmax, spend_mult, prev=None):
    """Lista ad con serie giornaliera compatta: d = {data: [spesa, lead Meta, lead foglio, contattati,
    risposte, call, vendite, fatturato]} (spesa x SPEND_MULT; dal 3o valore in poi = coorte per data lead).
    `prev` = tabella ad pubblicata: se il token non legge i lead restano i suoi risultati, con `funnel_al` = data
    a cui sono fermi; se li legge, servono solo per i lead oltre i 90 giorni che Meta non restituisce piu'."""
    span = min(span_days, SPAN_MAX)
    since = dmax - dt.timedelta(days=span - 1)
    ser = defaultdict(lambda: defaultdict(lambda: [0.0, 0, 0, 0, 0, 0, 0, 0.0]))
    for ad_id, days in meta_spend.PER_AD_ID.items():
        for d, (s, l) in days.items():
            if since.isoformat() <= d <= dmax.isoformat() and (s or l):
                c = ser[ad_id][d]; c[0] += s * spend_mult; c[1] += l

    stato = fetch_status([a for a in ser if a in meta_spend.AD_INFO])   # prima dei lead: poche chiamate, mai frenate dai limiti
    leadmap = fetch_leadmap(since)
    if leadmap is not None:
        sheet = read_sheet_leads(svc)
        calls = read_call_phones(svc)
        persona = defaultdict(list)                     # chiave contatto -> [(data lead, lead_id)]
        L = {}
        for lid, (ad_id, _c) in leadmap.items():
            x = sheet.get(lid)
            if x is None or ad_id not in meta_spend.AD_INFO or x["d"] < since:
                continue
            L[lid] = {**x, "ad": ad_id, "vend": 0, "fatt": 0.0}
            for k in x["k"]:
                persona[k].append((x["d"], lid))
        for v in closures:                               # vendita -> ultimo lead da ad della persona (<= 60 gg)
            if v.get("d") is None or v["d"] < since:
                continue
            cand = {c for k in v["keys"] if k[:2] in ("e:", "p:") for c in persona.get(k, ())
                    if 0 <= (v["d"] - c[0]).days <= VEND_GG}
            if cand:
                x = L[max(cand)[1]]
                x["vend"] += 1; x["fatt"] += v["fatt"]
        for lid, x in L.items():
            c = ser[x["ad"]][x["d"].isoformat()]
            c[2] += 1
            if x["nc"]:
                continue                                 # mai contattato dall'automazione: non giudica l'ad
            c[3] += 1; c[4] += x["risp"]
            p = next((k[2:] for k in x["k"] if k.startswith("p:")), None)
            if p and any(0 <= (d - x["d"]).days <= CALL_GG for d in calls.get(p, ())):
                c[5] += 1
            c[6] += x["vend"]; c[7] += x["fatt"]

    funnel, funnel_al = leadmap is not None, dmax.isoformat()
    if prev and prev.get("funnel"):
        if funnel:
            _riprendi(ser, prev, (today_it() - dt.timedelta(days=META_GG)).isoformat())
        else:
            funnel, funnel_al = True, prev.get("funnel_al") or max((d for x in prev["ads"] for d, v in x["d"].items() if v[2]), default="")
            _riprendi(ser, prev, "9999")

    out = []
    for ad_id, days in ser.items():
        if ad_id not in meta_spend.AD_INFO or not any(v[0] for v in days.values()):
            continue
        acc, corso, nome = meta_spend.AD_INFO[ad_id]
        out.append({"id": ad_id, "c": corso, "a": nome, "st": stato.get(ad_id, ""),
                    "d": {d: [round(v[0], 2)] + v[1:7] + [round(v[7], 2)] for d, v in sorted(days.items())}})
    return {"da": since.isoformat(), "funnel": funnel, "funnel_al": funnel_al, "errori": ERRORI, "ads": out}
