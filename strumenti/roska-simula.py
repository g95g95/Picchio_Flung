"""Simulazione di partite complete di Ros'ka tra giocatori automatici, con controllo degli invarianti.

Uso, dalla radice del repo:  python strumenti/roska-simula.py --partite 200 --seme 1
I giocatori automatici fanno solo mosse legali: una loro mossa rifiutata è un errore.
Dopo ogni azione il programma controlla lo stato, le viste e gli eventi.
Ogni tanto manda al motore azioni ostili, prova salva/carica e fa giocare mosse a caso a una copia.
Prima delle partite prova alcuni stati rari costruiti a mano (divieto di eliminazione, mazzo vuoto).
Esce con codice 1 al primo invariante che fallisce.
"""
import argparse
import collections
import json
import os
import random
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from roska.motore import GIRI_SENZA_VITTORIA, ULTIMO_RIMASTO, MossaNonValida, Partita, carica_dati  # noqa: E402

N_CARTE = 101
CHIAVI_EVENTO = {
    "turno": {"g", "giro"}, "rinforzi": {"g", "n", "comuni", "zone", "fiumi"}, "tris": {"g", "armate"},
    "piazza": {"g", "comune", "n"}, "lancio": {"g", "da", "a", "att", "dif", "perde_att", "perde_dif"},
    "conquista": {"g", "da", "a", "a_chi"}, "occupa": {"g", "da", "a", "n"}, "sposta": {"g", "da", "a", "n"},
    "carta": {"g"}, "eliminato": {"g", "da_chi"}, "neutrale": {"g"}, "vittoria": {"g", "obiettivo"},
}
CHIAVI_VISTA = {"fase", "giro", "di_turno", "giocatori", "comuni", "da_piazzare", "occupa", "ultimo_lancio",
                "vincitore", "obiettivi_finali"}
CHIAVI_GIOCATORE = {"id", "nome", "colore", "comuni", "armate", "carte", "eliminato", "neutrale",
                    "rinforzi_prossimi"}
CHIAVI_IO = {"id", "carte", "obiettivo", "progresso", "tris"}
CHIAVI_STAT = {"lanci", "uccise", "perse", "attese_uccise", "attese_perse", "conquiste", "comuni_persi", "tris",
               "armate_tris", "rinforzi", "somma_dadi_att", "num_dadi_att", "somma_dadi_dif", "num_dadi_dif"}
CHIAVI_STORIA = {"giro", "g", "comuni", "armate", "rinforzi", "conquiste"}
ROBACCIA = [None, -1, 0, 1.5, True, "", "x", "999999", [], [1], {}, {"tipo": "fine"}, 10 ** 12, float("nan")]


class Errore(Exception):
    """Un invariante non vale."""


def esigi(condizione, messaggio):
    if not condizione:
        raise Errore(messaggio)


def controlla_vista(p, gid):
    """La vista è JSON, ha le chiavi del contratto e non contiene obiettivo o carte degli altri."""
    v = p.vista(gid)
    testo = json.dumps(v, allow_nan=False)
    finita = p.fase == "finita"
    io = v.get("io")
    esigi(set(v) - {"io"} == CHIAVI_VISTA, "chiavi della vista: %s" % sorted(v))
    esigi(all(set(g) == CHIAVI_GIOCATORE for g in v["giocatori"]), "chiavi di un giocatore nella vista")
    esigi(all(type(g["carte"]) is int for g in v["giocatori"]), "carte di un giocatore in chiaro")
    esigi((v["obiettivi_finali"] is not None) == finita, "obiettivi_finali fuori tempo")
    esigi((v["vincitore"] is not None) == finita or (finita and p.vincitore is None), "vincitore fuori tempo")
    testi = list((v["obiettivi_finali"] or {}).values()) + [x["obiettivo"] for x in (v["vincitore"],) if x]
    testi += [io["obiettivo"]["testo"]] if io else []
    esigi(not any("{" in t for t in testi), "segnaposto in un testo di obiettivo: %s" % testi)
    # Le chiavi "obiettivo" e "simbolo" compaiono solo dove il contratto le prevede.
    esigi(testo.count('"obiettivo":') == (io is not None) + (v["vincitore"] is not None), "obiettivo fuori posto")
    mie = [] if io is None else io["carte"]
    esigi(testo.count('"simbolo":') == len(mie), "carte fuori da io.carte")
    if io is None:
        esigi(gid is None or gid not in [g["id"] for g in p.giocatori], "manca io")
    else:
        g = next(g for g in p.giocatori if g["id"] == gid)
        esigi(set(io) == CHIAVI_IO and io["id"] == gid, "chiavi di io")
        esigi(mie == g["carte"], "io.carte diverse dalla mano")
        esigi(io["obiettivo"] == {"id": g["obiettivo"]["id"], "testo": g["obiettivo"]["testo"]}, "io.obiettivo")
        esigi(0.0 <= io["progresso"] <= 1.0, "progresso fuori da 0..1")
        esigi((io["progresso"] == 1.0) <= (finita or p.fase == "piazzamento" or g["neutrale"] or g["eliminato"]
                                           or len(p.storia) == 0 or p.giro <= GIRI_SENZA_VITTORIA),
              "obiettivo raggiunto ma la partita continua")
    if not finita:
        for g in p.giocatori:
            if g["id"] != gid:
                for segreto in (g["obiettivo"]["testo"], g["obiettivo"]["id"]):
                    esigi(json.dumps(segreto) not in testo, "la vista di %s contiene l'obiettivo di %s" % (gid, g["id"]))
    return v


def controlla(p, dati, gid=None):
    """Invarianti dello stato dopo un'azione. `gid`: il giocatore di cui controllare la vista privata."""
    v = controlla_vista(p, None)
    esigi("io" not in v, "la vista pubblica ha io")
    n = len(p.giocatori)
    esigi(set(v["comuni"]) == set(dati["comuni"]), "comuni mancanti o in più")
    comuni, armate = [0] * n, [0] * n
    for c, x in v["comuni"].items():
        esigi(type(x[0]) is int and 0 <= x[0] < n, "%s senza proprietario" % c)
        esigi(type(x[1]) is int and x[1] >= 1, "%s con %r armate" % (c, x[1]))
        comuni[x[0]] += 1
        armate[x[0]] += x[1]
    esigi(sum(comuni) == len(dati["comuni"]), "somma dei comuni")
    for i, g in enumerate(v["giocatori"]):
        esigi(g["comuni"] == comuni[i] and g["armate"] == armate[i], "conteggi di %s" % g["id"])
        esigi(g["eliminato"] == (comuni[i] == 0), "eliminato non coerente per %s" % g["id"])
        esigi(g["carte"] == len(p.giocatori[i]["carte"]), "numero di carte di %s" % g["id"])
        esigi(not g["eliminato"] or g["carte"] == 0, "un eliminato ha carte")
    carte = [c for g in p.giocatori for c in g["carte"]] + p.mazzo + p.scarti
    esigi(len(carte) == N_CARTE, "carte: %d" % len(carte))
    esigi(len({c["comune"] for c in carte if c["comune"]}) == len(dati["comuni"]), "carte doppie")
    esigi(type(v["da_piazzare"]) is int and v["da_piazzare"] >= 0, "da_piazzare")
    if p.fase == "finita":
        esigi(v["occupa"] is None, "occupazione in attesa a partita finita")
    else:
        di_turno = v["giocatori"][[g["id"] for g in v["giocatori"]].index(v["di_turno"])]
        esigi(not di_turno["eliminato"] and not di_turno["neutrale"], "di turno un giocatore fermo")
        esigi(p.fase != "piazzamento" or v["da_piazzare"] >= 1, "piazzamento senza armate da piazzare")
        esigi(p.fase != "attacco" or v["da_piazzare"] == 0, "fase attacco con rinforzi da piazzare")
    if v["occupa"]:
        o = v["occupa"]
        esigi(p.fase == "attacco" and 1 <= o["min"] < o["max"], "occupazione in attesa: %s" % o)
        esigi(v["comuni"][o["da"]][1] == o["max"] - o["min"] + 1 and v["comuni"][o["a"]][1] == o["min"],
              "armate dell'occupazione in attesa")
    if gid is not None:
        controlla_vista(p, gid)
    return sum(armate)


def controlla_eventi(eventi, armate_prima, armate_dopo):
    json.dumps(eventi, allow_nan=False)
    delta = 0
    for ev in eventi:
        esigi(set(ev) == CHIAVI_EVENTO.get(ev.get("e"), set()) | {"e"}, "evento non previsto: %s" % ev)
        if ev["e"] == "piazza":
            delta += ev["n"]
        elif ev["e"] == "lancio":
            esigi(ev["att"] == sorted(ev["att"], reverse=True) and ev["dif"] == sorted(ev["dif"], reverse=True),
                  "dadi non ordinati")
            esigi(ev["perde_att"] + ev["perde_dif"] == min(len(ev["att"]), len(ev["dif"])), "perdite del lancio")
            delta -= ev["perde_att"] + ev["perde_dif"]
    esigi(armate_dopo - armate_prima == delta, "armate: %d -> %d, gli eventi dicono %+d"
          % (armate_prima, armate_dopo, delta))


# ---------- giocatore automatico ----------

class Bot:
    """Legge solo la propria vista e i dati. Rinforza il fronte, attacca con vantaggio, gioca i tris."""

    def __init__(self, dati, rng):
        self.dati = dati
        self.rng = rng
        self.terra = {c: set() for c in dati["comuni"]}
        for a, b in dati["confini"]:
            self.terra[a].add(b)
            self.terra[b].add(a)
        self.vicini = {c: set(v) for c, v in self.terra.items()}
        for a, b in dati["mare"]:
            self.vicini[a].add(b)
            self.vicini[b].add(a)
        self.zone = {z: set(d["comuni"]) for z, d in dati["zone"].items()}
        self.fiumi = [set(d["comuni"]) for d in dati["fiumi"].values()]
        self.obiettivi = {ob["id"]: ob for ob in dati["obiettivi"]}

    def utili(self, ob, miei):
        """Comuni che servono all'obiettivo e che il giocatore non ha."""
        tipo = ob["tipo"]
        utili = set()
        if tipo == "zone":
            for z in ob["zone"]:
                utili |= self.zone[z]
            altre = sorted((s for z, s in self.zone.items() if z not in ob["zone"]),
                           key=lambda s: -len(s & miei) / len(s))
            for s in altre[:ob.get("altre", 0)]:
                utili |= s
        elif tipo == "comuni":
            utili = set(ob["comuni"])
        elif tipo == "catena":
            utili = self.catena(ob, miei)
        elif tipo == "province":
            for prov, n in ob["per"].items():
                tutti = {c for c, d in self.dati["comuni"].items() if d["prov"] == prov}
                if len(tutti & miei) < n:
                    utili |= tutti
        return utili - miei

    def catena(self, ob, miei):
        """Comuni della catena di terra che costa meno comuni non propri, tra `da` e `a`."""
        costo = {c: (0 if c in miei else 1) for c in ob["da"]}
        prima = dict.fromkeys(ob["da"])
        coda = list(costo)
        arrivo = set(ob["a"])
        while coda:
            # Ordine fisso anche a parità di costo: la simulazione deve dare lo stesso risultato a ogni lancio.
            coda.sort(key=lambda c: (costo[c], c), reverse=True)
            c = coda.pop()
            if c in arrivo:
                strada = set()
                while c is not None:
                    strada.add(c)
                    c = prima[c]
                return strada
            for v in sorted(self.terra[c]):
                k = costo[c] + (0 if v in miei else 1)
                if k < costo.get(v, k + 1):
                    costo[v] = k
                    prima[v] = c
                    if v not in coda:
                        coda.append(v)
        return set()

    def mossa(self, v):
        me = [g["id"] for g in v["giocatori"]].index(v["io"]["id"])
        com = v["comuni"]
        miei = {c for c, x in com.items() if x[0] == me}
        utili = self.utili(self.obiettivi[v["io"]["obiettivo"]["id"]], miei)
        if v["occupa"]:
            return self.occupa(v, me)
        if v["fase"] == "piazzamento" or (v["fase"] == "rinforzi" and v["da_piazzare"] and not v["io"]["tris"]):
            n = v["da_piazzare"]
            piazzamento = v["fase"] == "piazzamento"
            # Una parte delle armate va in difesa: senza, ogni giocatore fa un solo mucchio e lascia il resto a 1.
            difesa = self.rng.random() < (0.5 if piazzamento else 0.3)
            if difesa:
                n = self.rng.randint(1, min(3, n))
            return {"tipo": "piazza" if piazzamento else "rinforza", "comune": self.dove(com, me, miei, utili, difesa),
                    "n": n}
        if v["fase"] == "rinforzi" and v["io"]["tris"]:
            return {"tipo": "tris", "carte": v["io"]["tris"][0][:3]}
        return self.attacco(v, me, miei, utili) or self.spostamento(com, me, miei) or {"tipo": "fine"}

    def dove(self, com, me, miei, utili, difesa):
        """Attacco: il comune di fronte più forte, meglio se confina con un comune utile e debole.
        Difesa: il comune di fronte più debole rispetto al vicino nemico più forte."""
        scelta, meglio = None, None
        for c in sorted(miei):
            nemici = [a for a in self.vicini[c] if com[a][0] != me]
            if nemici:
                if difesa:
                    punti = max(com[a][1] for a in nemici) - com[c][1] + self.rng.random()
                else:
                    punti = com[c][1] + max((3 if a in utili else 0) - com[a][1] for a in nemici) + self.rng.random()
                if meglio is None or punti > meglio:
                    scelta, meglio = c, punti
        return scelta or self.rng.choice(sorted(miei))

    def attacco(self, v, me, miei, utili):
        com = v["comuni"]
        protetti = {i for i, g in enumerate(v["giocatori"]) if g["comuni"] == 1} if v["giro"] <= 4 else set()
        scelta, meglio = None, None
        for c in sorted(miei):
            forza = com[c][1] - 1
            for a in sorted(self.vicini[c]):
                chi, difesa = com[a]
                if chi == me or chi in protetti:
                    continue
                if (forza >= 3 and forza > difesa) or (forza >= 1 and forza >= 2 * difesa):
                    punti = forza - difesa + (3 if a in utili else 0) + self.rng.random()
                    if meglio is None or punti > meglio:
                        scelta, meglio = (c, a, forza), punti
        if scelta is None:
            return None
        da, a, forza = scelta
        dadi = min(3, forza)
        if self.rng.random() < 0.1:
            dadi = self.rng.randint(1, dadi)
        return {"tipo": "attacca", "da": da, "a": a, "dadi": dadi}

    def occupa(self, v, me):
        com, o = v["comuni"], v["occupa"]
        fronte_da = any(com[x][0] != me for x in self.vicini[o["da"]])
        fronte_a = any(com[x][0] != me for x in self.vicini[o["a"]])
        if not fronte_da:
            n = o["max"]
        elif not fronte_a:
            n = o["min"]
        else:
            n = self.rng.randint(o["min"], o["max"])
        return {"tipo": "occupa", "n": n}

    def raggiungibili(self, com, me, c):
        """Comuni propri dove `c` può spostare armate: vicini, rotte di mare, navigazione sul fiume."""
        mete = {a for a in self.vicini[c] if com[a][0] == me}
        for fiume in self.fiumi:
            if c in fiume:
                visti, coda = {c}, [c]
                while coda:
                    for x in self.terra[coda.pop()]:
                        if x in fiume and x not in visti and com[x][0] == me:
                            visti.add(x)
                            coda.append(x)
                mete |= visti - {c}
        return mete

    def spostamento(self, com, me, miei):
        """Porta le armate di un comune interno verso il fronte."""
        dist = {c: 0 for c in miei if any(com[a][0] != me for a in self.vicini[c])}
        coda = collections.deque(sorted(dist))
        while coda:
            c = coda.popleft()
            for a in sorted(self.vicini[c]):
                if a in miei and a not in dist:
                    dist[a] = dist[c] + 1
                    coda.append(a)
        interni = sorted((c for c in miei if dist.get(c, 0) > 0 and com[c][1] > 1), key=lambda c: (-com[c][1], c))
        for c in interni:
            mete = sorted((a for a in self.raggiungibili(com, me, c) if dist.get(a, 99) < dist[c]),
                          key=lambda a: (dist[a], -com[a][1], a))
            if mete:
                return {"tipo": "sposta", "da": c, "a": mete[0], "n": com[c][1] - 1}
        return None


# ---------- azioni ostili ----------

def ostili(p, dati, rng, bot):
    """Azioni di sicuro non valide sulla partita vera: solo MossaNonValida, stato invariato."""
    prima = p.salva()
    me = p.di_turno
    i = [g["id"] for g in p.giocatori].index(me)
    mio = next(c for c, x in p.comuni.items() if x[0] == i)
    altrui = next(c for c, x in p.comuni.items() if x[0] != i)
    altro = next(g["id"] for g in p.giocatori if g["id"] != me)
    prove = [(gid, {"tipo": "fine"}) for gid in (None, 5, 1.5, ["g0"], {"id": me}, "nessuno", "", altro, (me,))]
    prove += [(me, az) for az in (None, "fine", 3, [], ["tipo", "fine"], {}, {"tipo": None}, {"tipo": 7},
                                  {"tipo": ["fine"]}, {"tipo": "boh"}, {"tipo": "_az_fine"}, {"tipo": "__class__"},
                                  {"tipo": "Fine"}, {"tipo": {"a": 1}})]
    for tipo in ("piazza", "rinforza"):
        prove += [(me, {"tipo": tipo, "comune": c, "n": 1}) for c in ROBACCIA + [altrui]]
        prove += [(me, {"tipo": tipo, "comune": mio, "n": n}) for n in ROBACCIA + ["1"]]
        prove += [(me, {"tipo": tipo}), (me, {"tipo": tipo, "comune": mio}), (me, {"tipo": tipo, "n": 1})]
    prove += [(me, {"tipo": "tris", "carte": x}) for x in ROBACCIA + [
        "012", [0, 0, 0], [0, 1], [0, 1, 2, 3], [-1, 0, 1], [0, 1, 10 ** 6], [0.0, 1, 2], [True, False, 2],
        [None, None, None], [[0], [1], [2]], ["0", "1", "2"]]]
    prove += [(me, {"tipo": "attacca", "da": mio, "a": altrui, "dadi": d}) for d in ROBACCIA + [4, "3", 2.0]]
    prove += [(me, {"tipo": "attacca", "da": da, "a": a, "dadi": 1})
              for da, a in ((altrui, mio), (mio, mio), (mio, None), (None, altrui), (mio, 7), ([mio], altrui),
                            ("999999", altrui), (mio, "999999"))]
    prove += [(me, {"tipo": "attacca"}), (me, {"tipo": "sposta"}), (me, {"tipo": "occupa"})]
    prove += [(me, {"tipo": "occupa", "n": n}) for n in ROBACCIA + ["2", 10 ** 6]]
    prove += [(me, {"tipo": "sposta", "da": da, "a": a, "n": n})
              for da, a, n in ((mio, mio, 1), (mio, altrui, 1), (altrui, mio, 1), (mio, None, 1), (None, mio, 1),
                               (mio, mio, 0), (mio, mio, -1), (mio, mio, "1"), (mio, mio, 10 ** 9))]
    # Spostamento tra due comuni propri non collegati (né confine, né mare, né fiume).
    miei = sorted(c for c, x in p.comuni.items() if x[0] == i)
    for da in rng.sample(miei, min(3, len(miei))):
        lontani = sorted(set(miei) - bot.raggiungibili(p.comuni, i, da) - {da})
        if lontani:
            prove.append((me, {"tipo": "sposta", "da": da, "a": rng.choice(lontani), "n": 1}))
    for gid, azione in prove:
        try:
            eventi = p.applica(gid, azione)
        except MossaNonValida as e:
            esigi(str(e), "MossaNonValida senza messaggio per %r" % (azione,))
            continue
        raise Errore("azione ostile accettata: %r %r -> %r" % (gid, azione, eventi))
    try:
        p.abbandona("nessuno")
    except MossaNonValida:
        pass
    else:
        raise Errore("abbandona di un giocatore sconosciuto accettato")
    esigi(p.salva() == prima, "un'azione rifiutata ha cambiato lo stato")
    esigi(p.progresso("nessuno") == 0.0 and "io" not in p.vista("nessuno"), "gid sconosciuto")
    return len(prove)


def divieto(p, vicini):
    """Nei giri protetti l'attacco all'ultimo comune di un giocatore deve essere rifiutato. Ritorna le prove fatte."""
    i = [g["id"] for g in p.giocatori].index(p.di_turno)
    quanti = collections.Counter(x[0] for x in p.comuni.values())
    prove = 0
    for a, x in p.comuni.items():
        if x[0] != i and quanti[x[0]] == 1:
            for da in vicini[a]:
                if p.comuni[da][0] == i and p.comuni[da][1] >= 2:
                    try:
                        p.applica(p.di_turno, {"tipo": "attacca", "da": da, "a": a, "dadi": 1})
                    except MossaNonValida:
                        prove += 1
                    else:
                        raise Errore("attacco all'ultimo comune di un giocatore accettato nel giro %d" % p.giro)
    return prove


def azione_a_caso(p, rng, cids):
    i = [g["id"] for g in p.giocatori].index(p.di_turno)
    miei = [c for c, x in p.comuni.items() if x[0] == i]

    def comune(mio):
        r = rng.random()
        if r < 0.05:
            return rng.choice(ROBACCIA)
        return rng.choice(miei) if (r < 0.8) == mio else rng.choice(cids)

    def numero():
        return rng.choice(ROBACCIA) if rng.random() < 0.05 else rng.choice([1, 1, 2, 3, p.da_piazzare, rng.randint(0, 9)])

    tipo = rng.choice(["piazza", "tris", "rinforza", "attacca", "attacca", "attacca", "occupa", "sposta", "fine",
                       "boh"])
    # Il più delle volte una mossa adatta al momento, per arrivare a stati lontani.
    if rng.random() < 0.7:
        if p.occupa:
            tipo = "occupa"
        elif p.fase == "piazzamento":
            tipo = "piazza"
        elif p.da_piazzare:
            tipo = rng.choice(["rinforza", "rinforza", "tris"])
        else:
            tipo = rng.choice(["attacca"] * 12 + ["sposta", "fine"])
    azione = {"tipo": tipo}
    if tipo in ("piazza", "rinforza"):
        azione.update(comune=comune(True), n=numero())
    elif tipo == "tris":
        mano = len(p.giocatori[i]["carte"])
        azione["carte"] = [rng.randint(0, max(mano, 3)) for _ in range(rng.choice([3, 3, 3, 2, 4]))]
    elif tipo == "attacca":
        da = comune(True)
        vicini = sorted(p._vicini.get(da, ())) if isinstance(da, str) else []
        a = rng.choice(vicini) if vicini and rng.random() < 0.8 else comune(False)
        azione.update(da=da, a=a, dadi=rng.choice([1, 2, 3, 3, 3, numero()]))
    elif tipo == "occupa":
        azione["n"] = rng.randint(p.occupa["min"] - 1, p.occupa["max"] + 1) if p.occupa else numero()
    elif tipo == "sposta":
        azione.update(da=comune(True), a=comune(True), n=numero())
    return azione


def mosse_a_caso(p, dati, rng, passi, cop):
    """Una copia della partita gioca mosse a caso: ogni mossa o è rifiutata o lascia uno stato valido."""
    copia = Partita.carica(dati, json.loads(json.dumps(p.salva())), random.Random(rng.random()))
    cids = list(dati["comuni"])
    gids = [g["id"] for g in copia.giocatori]
    for _ in range(passi):
        if copia.fase == "finita":
            break
        prima = controlla(copia, dati)
        r = rng.random()
        try:
            if r < 0.03:
                eventi = copia.scadenza()
            elif r < 0.04:
                eventi = copia.abbandona(rng.choice(gids))
            else:
                gid = copia.di_turno if rng.random() < 0.95 else rng.choice(gids)
                eventi = copia.applica(gid, azione_a_caso(copia, rng, cids))
        except MossaNonValida:
            cop["mosse a caso rifiutate"] += 1
            continue
        cop["mosse a caso accettate"] += 1
        controlla_eventi(eventi, prima, controlla(copia, dati, rng.choice(gids)))


# ---------- casi costruiti ----------

def conquista(p, da, a):
    """Attacca da `da` finché `a` cambia proprietario. Ritorna tutti gli eventi."""
    chi = p.di_turno
    eventi = []
    while p.fase != "finita" and not any(e["e"] == "conquista" for e in eventi):
        eventi += p.applica(chi, {"tipo": "attacca", "da": da, "a": a, "dadi": 3})
    if p.occupa:
        eventi += p.applica(chi, {"tipo": "occupa", "n": p.occupa["min"]})
    return eventi


def casi_costruiti(dati, cop):
    """Stati che le partite simulate non incontrano, costruiti da un salvataggio.
    Gli obiettivi sono impossibili: così la partita finisce solo quando resta un giocatore."""
    dati = dict(dati, obiettivi=[{"id": "x%d" % k, "tipo": "numero", "n": len(dati["comuni"]) + 1,
                                  "testo": "Impossibile %d" % k} for k in range(8)])
    vicini = Bot(dati, None).vicini
    a = sorted(dati["comuni"])[0]
    da, da2 = sorted(vicini[a])[:2]

    def stato(n, giro, mano):
        """Tocca al giocatore 0, che ha 60 armate in `da`. Il giocatore 1 ha solo `a` (o tutto il resto se n = 2
        e `mano` è True, con tutte le carte in mano)."""
        d = Partita(dati, [{"id": "g%d" % k, "nome": "Bot %d" % k, "colore": k} for k in range(n)],
                    rng=random.Random(n)).salva()
        for c, x in d["comuni"].items():
            if x[0] == 1 and not mano:
                x[0] = (0, 2)[n - 2]
        d["comuni"][a] = [1, 1]
        d["comuni"][da] = [0, 60]
        d["comuni"][da2] = [1 if mano else 0, 1]
        d["giro"], d["da_piazzare"] = giro, 0
        d["giocatori"][1]["carte"] = d["mazzo"] if mano else d["mazzo"][:2]
        d["mazzo"] = [] if mano else d["mazzo"][2:]
        p = Partita.carica(dati, d, random.Random(n))
        controlla(p, dati, d["giocatori"][1]["id"])
        return p, [g["id"] for g in p.giocatori]

    for n in (2, 3):
        p, gids = stato(n, 4, False)
        prima = p.salva()
        try:
            p.applica(gids[0], {"tipo": "attacca", "da": da, "a": a, "dadi": 3})
        except MossaNonValida:
            esigi(p.salva() == prima, "il divieto di eliminazione ha cambiato lo stato")
        else:
            raise Errore("attacco all'ultimo comune di un giocatore accettato nel giro 4")
        cop["attacco vietato all'ultimo comune"] += 1

        p, gids = stato(n, 5, False)
        eventi = conquista(p, da, a)
        controlla(p, dati, gids[0])
        esigi({"e": "eliminato", "g": gids[1], "da_chi": gids[0]} in eventi, "manca l'evento eliminato")
        esigi(len(p.giocatori[0]["carte"]) == 2 and not p.giocatori[1]["carte"], "carte dell'eliminato")
        if n == 2:
            esigi(eventi[-1] == {"e": "vittoria", "g": gids[0], "obiettivo": ULTIMO_RIMASTO}, "manca la vittoria")
        else:
            esigi(p.fase == "attacco" and p.vincitore is None, "partita finita con due giocatori attivi")
            eventi = p.applica(gids[0], {"tipo": "fine"})
            esigi(eventi[-2]["e"] == "turno" and eventi[-2]["g"] == gids[2], "il turno non salta l'eliminato")
            esigi(p.abbandona(gids[2])[-1] == {"e": "vittoria", "g": gids[0], "obiettivo": ULTIMO_RIMASTO},
                  "abbandona di chi è di turno non dà la vittoria all'ultimo rimasto")
            controlla(p, dati, gids[0])
        cop["eliminazione con passaggio delle carte"] += 1

    # Tutte le carte in mano a un giocatore: la conquista non dà carta, il tris rimette carte in gioco.
    p, gids = stato(2, 5, True)
    eventi = conquista(p, da, a) + p.applica(gids[0], {"tipo": "fine"})
    esigi(not any(e["e"] == "carta" for e in eventi) and p.di_turno == gids[1], "carta da un mazzo vuoto")
    controlla(p, dati, gids[1])
    tris = p.vista(gids[1])["io"]["tris"]
    esigi(tris and tris == sorted(tris, key=lambda t: -t[3]) and tris[0][3] >= 12, "tris della mano piena: %s" % tris[:3])
    p.applica(gids[1], {"tipo": "tris", "carte": tris[0][:3]})
    p.scadenza()
    esigi(p.di_turno == gids[0] and len(p.scarti) == 3 and not p.mazzo, "scarti dopo il tris")
    p.applica(gids[0], {"tipo": "rinforza", "comune": a, "n": p.da_piazzare})
    eventi = conquista(p, a, da2) + p.applica(gids[0], {"tipo": "fine"})
    esigi(any(e["e"] == "carta" for e in eventi) and len(p.mazzo) == 2 and not p.scarti, "scarti non rimescolati")
    controlla(p, dati, gids[0])
    cop["mazzo vuoto, poi scarti rimescolati"] += 1

    # Obiettivi raggiunti dall'inizio: nessuno vince nei primi giri, poi vince chi apre il giro dopo.
    facili = dict(dati, obiettivi=[{"id": "f%d" % k, "tipo": "numero", "n": 1, "testo": "Facile %d" % k}
                                   for k in range(8)])
    p = Partita(facili, [{"id": "g%d" % k, "nome": "Bot %d" % k, "colore": k} for k in range(2)],
                rng=random.Random(1))
    for _ in range(2 * GIRI_SENZA_VITTORIA):
        esigi(p.fase != "finita", "vittoria per obiettivo nel giro %d" % p.giro)
        chi = p.di_turno
        mio = next(c for c, x in p.comuni.items() if p.giocatori[x[0]]["id"] == chi)
        p.applica(chi, {"tipo": "rinforza", "comune": mio, "n": p.da_piazzare})
        eventi = p.applica(chi, {"tipo": "fine"})
    primo = p.giocatori[0]
    esigi(p.giro == GIRI_SENZA_VITTORIA + 1
          and eventi[-1] == {"e": "vittoria", "g": primo["id"], "obiettivo": primo["obiettivo"]["testo"]},
          "manca la vittoria all'inizio del giro %d: %s" % (GIRI_SENZA_VITTORIA + 1, eventi[-1]))
    controlla(p, facili, primo["id"])
    cop["vittoria all'inizio del primo giro valido"] += 1


# ---------- una partita ----------

def gioca(dati, n, piazzamento, seme, opz, cop):
    rng = random.Random("sim-%s" % seme)
    p = Partita(dati, [{"id": "g%d" % k, "nome": "Bot %d" % k, "colore": k} for k in range(n)],
                {"piazzamento": piazzamento}, random.Random("motore-%s" % seme))
    bot = Bot(dati, rng)
    gids = [g["id"] for g in p.giocatori]
    obiettivi = {g["id"]: g["obiettivo"]["id"] for g in p.giocatori}
    esigi(len(set(obiettivi.values())) == n, "obiettivi doppi")
    json.dumps(p.eventi_iniziali, allow_nan=False)
    abbandono = rng.randint(1, 400) if rng.random() < opz.abbandoni else None
    ombra, passi_ombra = None, 0
    azioni = 0
    armate = controlla(p, dati, gids[0])
    esito = {"n": n, "piazzamento": piazzamento, "seme": seme, "obiettivi": obiettivi, "motivo": None,
             "abbandoni": 0}

    while p.fase != "finita" and p.giro <= opz.tetto:
        azioni += 1
        if opz.ostili and rng.random() < 0.004:
            cop["azioni ostili rifiutate"] += ostili(p, dati, rng, bot)
        if opz.ostili and rng.random() < 0.002:
            mosse_a_caso(p, dati, rng, 80, cop)
        if rng.random() < 0.01:
            s = p.salva()
            nuova = Partita.carica(dati, json.loads(json.dumps(s)))
            esigi(nuova.salva() == s, "salva/carica cambia lo stato")
            esigi(all(nuova.vista(g) == p.vista(g) for g in gids), "la partita ricaricata ha viste diverse")
            cop["salva/carica"] += 1
            if ombra is None:
                copia = random.Random()
                copia.setstate(p.rng.getstate())
                ombra, passi_ombra = Partita.carica(dati, json.loads(json.dumps(s)), copia), 0

        if p.giro <= 4 and p.fase != "piazzamento" and not p.occupa and not p.da_piazzare:
            cop["attacco vietato all'ultimo comune"] += divieto(p, bot.vicini)

        di_turno, fase, in_attesa, mazzo = p.di_turno, p.fase, p.occupa, len(p.mazzo)
        r = rng.random()
        if azioni == abbandono:
            chi = rng.choice([g["id"] for g in p.giocatori if not g["eliminato"] and not g["neutrale"]])
            chiamata = ("abbandona", chi)
            esito["abbandoni"] += 1
            cop["abbandono di chi è di turno" if chi == di_turno else "abbandono fuori turno"] += 1
        elif r < opz.scadenze * (5 if in_attesa or fase == "piazzamento" else 1):
            chiamata = ("scadenza",)
            cop["scadenza: %s" % ("occupazione in attesa" if in_attesa else fase)] += 1
        else:
            azione = bot.mossa(p.vista(di_turno))
            chiamata = ("applica", di_turno, azione)
            if azione["tipo"] == "sposta" and azione["a"] not in bot.vicini[azione["da"]]:
                cop["spostamento per fiume"] += 1
        try:
            eventi = getattr(p, chiamata[0])(*chiamata[1:])
        except MossaNonValida as e:
            raise Errore("mossa legale rifiutata: %r (%s)" % (chiamata, e))
        if ombra is not None:
            passi_ombra += 1
            esigi(getattr(ombra, chiamata[0])(*chiamata[1:]) == eventi, "la partita ricaricata dà eventi diversi")
            if passi_ombra >= 40 or p.fase == "finita":
                esigi(ombra.salva() == p.salva(), "la partita ricaricata è diversa dopo %d azioni" % passi_ombra)
                cop["partita ricaricata e rigiocata uguale"] += 1
                ombra = None

        dopo = controlla(p, dati, gids[azioni % n])
        controlla_eventi(eventi, armate, dopo)
        armate = dopo
        for ev in eventi:
            if ev["e"] == "vittoria":
                esigi(p.fase == "finita" and p.vincitore == ev["g"], "vittoria senza partita finita")
                esigi(ev["obiettivo"] == ULTIMO_RIMASTO or p.giro > GIRI_SENZA_VITTORIA,
                      "vittoria per obiettivo nel giro %d" % p.giro)
                esito["motivo"] = None if ev["obiettivo"] == ULTIMO_RIMASTO else obiettivi[ev["g"]]
                esito["ultimo"] = ev["obiettivo"] == ULTIMO_RIMASTO
                if ev["g"] != di_turno:
                    cop["vittoria di chi non è di turno"] += 1
                conquista_ora = any(e["e"] == "conquista" for e in eventi)
                if in_attesa is None and conquista_ora and not any(e["e"] == "occupa" for e in eventi):
                    cop["vittoria con occupazione in attesa"] += 1
            elif ev["e"] == "eliminato":
                esigi(p.giro > 4, "giocatore eliminato nel giro %d" % p.giro)
                cop["eliminazioni"] += 1
            elif ev["e"] == "tris":
                cop["tris"] += 1
            elif ev["e"] == "occupa" and in_attesa is None and chiamata[0] == "applica":
                cop["occupazione automatica"] += 1
            elif ev["e"] == "carta" and len(p.mazzo) >= mazzo:
                cop["mazzo rimescolato"] += 1
            elif (ev["e"] == "turno" and fase != "piazzamento" and p.storia[-1]["conquiste"]
                  and not any(e["e"] in ("carta", "neutrale") for e in eventi)):
                cop["conquista senza carta: mazzo e scarti vuoti"] += 1
        if chiamata[0] == "applica" and chiamata[2]["tipo"] == "occupa":
            cop["occupazione scelta"] += 1

    esigi(set(p.stat) == set(gids) and all(set(s) == CHIAVI_STAT for s in p.stat.values()), "chiavi di stat")
    esigi(all(set(r) == CHIAVI_STORIA for r in p.storia), "chiavi della storia")
    json.dumps([p.stat, p.storia], allow_nan=False)
    for gid in gids:
        s = p.stat[gid]
        esigi(abs(s["attese_uccise"] - s["uccise"]) < 12 * (1 + s["lanci"]) ** 0.5 + 1, "perdite attese lontane dalle vere")
    if p.fase == "finita":
        esigi(p.scadenza() == [] and p.abbandona(gids[0]) == [], "azioni accettate a partita finita")
        try:
            p.applica(p.di_turno, {"tipo": "fine"})
        except MossaNonValida:
            pass
        else:
            raise Errore("mossa accettata a partita finita")
    esito.update(finita=p.fase == "finita", turni=len(p.storia), giri=p.giro, azioni=azioni,
                 progressi={g: round(p.progresso(g), 2) for g in gids},
                 attivi=sum(1 for g in p.giocatori if not g["eliminato"] and not g["neutrale"]))
    return esito


def main():
    ap = argparse.ArgumentParser(description="Simula partite di Ros'ka e controlla gli invarianti del motore.")
    ap.add_argument("--partite", type=int, default=200)
    ap.add_argument("--seme", type=int, default=1)
    ap.add_argument("--giocatori", type=int, default=0, help="da 2 a 8; 0 = tutti i numeri a rotazione")
    ap.add_argument("--piazzamento", choices=("auto", "manuale", "misto"), default="misto")
    ap.add_argument("--tetto", type=int, default=150, help="giri dopo i quali una partita conta come non finita")
    ap.add_argument("--scadenze", type=float, default=0.01, help="probabilità di tempo scaduto a ogni azione")
    ap.add_argument("--abbandoni", type=float, default=0.15, help="probabilità che in una partita un giocatore abbandoni")
    ap.add_argument("--senza-ostili", dest="ostili", action="store_false", help="non mandare azioni ostili")
    ap.add_argument("--dati", default=None, help="file dei dati (predefinito: dati/roska.js)")
    opz = ap.parse_args()

    dati = carica_dati(opz.dati)
    cop = collections.Counter()
    esiti = []
    inizio = time.perf_counter()
    try:
        casi_costruiti(dati, cop)
    except Exception:
        print("ERRORE nei casi costruiti")
        traceback.print_exc(file=sys.stdout)
        return 1
    for k in range(opz.partite):
        n = opz.giocatori or 2 + k % 7
        piazzamento = opz.piazzamento if opz.piazzamento != "misto" else ("auto", "manuale")[(k // 7) % 2]
        seme = "%d-%d" % (opz.seme, k)
        try:
            esiti.append(gioca(dati, n, piazzamento, seme, opz, cop))
        except Exception:
            print("ERRORE nella partita %d (giocatori %d, piazzamento %s, seme %s)" % (k, n, piazzamento, seme))
            traceback.print_exc(file=sys.stdout)
            return 1

    print("Partite: %d in %.1f s. Nessun invariante fallito." % (len(esiti), time.perf_counter() - inizio))
    print()
    print("giocatori  partite  obiettivo  ultimo rimasto  non finite  turni medi  giri medi  giri min-max")
    for n in sorted({e["n"] for e in esiti}):
        gruppo = [e for e in esiti if e["n"] == n]
        finite = [e for e in gruppo if e["finita"]]
        print("%9d  %7d  %9d  %14d  %10d  %10s  %9s  %12s" % (
            n, len(gruppo), sum(1 for e in finite if not e["ultimo"]), sum(1 for e in finite if e["ultimo"]),
            len(gruppo) - len(finite),
            "%.1f" % (sum(e["turni"] for e in finite) / len(finite)) if finite else "-",
            "%.1f" % (sum(e["giri"] for e in finite) / len(finite)) if finite else "-",
            "%d-%d" % (min(e["giri"] for e in finite), max(e["giri"] for e in finite)) if finite else "-"))
    finite = [e for e in esiti if e["finita"]]
    print()
    print("Partite finite per vittoria: %d su %d (per obiettivo %d, per ultimo rimasto %d)." % (
        len(finite), len(esiti), sum(1 for e in finite if not e["ultimo"]), sum(1 for e in finite if e["ultimo"])))
    if finite:
        print("Durata media: %.1f turni, %.1f giri." % (
            sum(e["turni"] for e in finite) / len(finite), sum(e["giri"] for e in finite) / len(finite)))
    print("Partite con un abbandono: %d." % sum(1 for e in esiti if e["abbandoni"]))
    print()
    print("Obiettivi vincenti (vittorie / volte assegnato):")
    assegnati = collections.Counter(ob for e in esiti for ob in e["obiettivi"].values())
    vinti = collections.Counter(e["motivo"] for e in finite if e["motivo"])
    for ob in dati["obiettivi"]:
        a, v = assegnati[ob["id"]], vinti[ob["id"]]
        print("  %-26s %4d / %4d  %5s" % (ob["id"], v, a, "%.0f%%" % (100 * v / a) if a else "-"))
    primo = GIRI_SENZA_VITTORIA + 1
    veloci = collections.Counter(e["n"] for e in finite if e["giri"] == primo and not e["ultimo"])
    print()
    print("Partite vinte per obiettivo nel giro %d, il primo in cui gli obiettivi valgono: %d (%s)." % (
        primo, sum(veloci.values()), ", ".join("%d con %d giocatori" % (k, n) for n, k in sorted(veloci.items())) or "-"))
    non_finite = [e for e in esiti if not e["finita"]]
    print()
    print("Partite non finite entro %d giri: %d." % (opz.tetto, len(non_finite)))
    for e in non_finite:
        print("  giocatori %d, piazzamento %s, seme %s, attivi %d, progressi: %s" % (
            e["n"], e["piazzamento"], e["seme"], e["attivi"],
            ", ".join("%s %.2f" % (e["obiettivi"][g], x) for g, x in e["progressi"].items())))
    print()
    print("Casi coperti:")
    for nome in sorted(cop):
        print("  %-42s %d" % (nome, cop[nome]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
