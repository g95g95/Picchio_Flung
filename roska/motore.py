"""Motore di Ros'ka: le regole della partita, senza rete e senza orologio.

Tutta la casualità passa da `rng` (ordine dei giocatori, comuni, obiettivi, mazzo, dadi).
I dadi usano solo `rng.randint(1, 6)`: prima quelli dell'attaccante, poi quelli del difensore.
Una mossa rifiutata solleva MossaNonValida e non cambia lo stato.
"""
import collections
import functools
import heapq
import itertools
import json
import os
import random

SIMBOLI = ("fante", "cavaliere", "cannone")
JOLLY = "jolly"
N_JOLLY = 4
TRIS_UGUALI = {"cannone": 4, "fante": 6, "cavaliere": 8}
TRIS_DIVERSI = 10
TRIS_JOLLY = 12
BONUS_CARTA = 2  # per ogni carta del tris con un comune del giocatore
ARMATE_PER_GIRO = 3  # piazzamento manuale
GIRI_PROTETTI = 4  # fino a questo giro nessuno può essere eliminato
GIRI_SENZA_VITTORIA = 2  # fino a questo giro un obiettivo raggiunto non fa vincere
ULTIMO_RIMASTO = "Ultimo giocatore rimasto"
AZIONI = {"piazza", "tris", "rinforza", "attacca", "occupa", "sposta", "fine"}
STAT = ("lanci", "uccise", "perse", "conquiste", "comuni_persi", "tris", "armate_tris", "rinforzi",
        "somma_dadi_att", "num_dadi_att", "somma_dadi_dif", "num_dadi_dif")


class MossaNonValida(Exception):
    pass


def carica_dati(percorso=None):
    """Legge dati/roska.js: JSON tra la prima `{` e l'ultima `}`."""
    if percorso is None:
        percorso = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dati", "roska.js")
    with open(percorso, encoding="utf-8") as f:
        t = f.read()
    return json.loads(t[t.index("{"):t.rindex("}") + 1])


def confronta(att, dif):
    """(perde_att, perde_dif) di un lancio: confronto dal dado più alto, la parità va al difensore."""
    att, dif = sorted(att, reverse=True), sorted(dif, reverse=True)
    perde_dif = sum(a > d for a, d in zip(att, dif))
    return min(len(att), len(dif)) - perde_dif, perde_dif


@functools.lru_cache(maxsize=None)
def _lanci_ordinati(n):
    """Tutti i lanci di n dadi, ordinati dal più alto, con il numero di modi in cui escono."""
    return collections.Counter(tuple(sorted(d, reverse=True)) for d in itertools.product(range(1, 7), repeat=n))


@functools.lru_cache(maxsize=None)
def perdite_attese(n_att, n_dif):
    """Perdite medie (attaccante, difensore) di un lancio, per enumerazione di tutti i dadi."""
    tot_att = tot_dif = 0
    for att, modi_att in _lanci_ordinati(n_att).items():
        for dif, modi_dif in _lanci_ordinati(n_dif).items():
            a, d = confronta(att, dif)
            tot_att += a * modi_att * modi_dif
            tot_dif += d * modi_att * modi_dif
    casi = 6 ** (n_att + n_dif)
    return tot_att / casi, tot_dif / casi


def valore_tris(carte):
    """Armate del tris senza il bonus dei comuni posseduti; 0 se le tre carte non sono un tris."""
    simboli = [c["simbolo"] for c in carte]
    altri = [s for s in simboli if s != JOLLY]
    if len(altri) == 3:
        if len(set(altri)) == 1:
            return TRIS_UGUALI[altri[0]]
        if len(set(altri)) == 3:
            return TRIS_DIVERSI
    if len(altri) == 2 and altri[0] == altri[1]:
        return TRIS_JOLLY
    return 0


def obiettivo_per(ob, giocatori):
    """L'obiettivo per una partita con quel numero di giocatori: soglia `n` di `n_per`, testo senza `{n}`."""
    ob = dict(ob)
    if "n" in ob:
        ob["n"] = ob.get("n_per", {}).get(str(giocatori), ob["n"])
        ob["testo"] = ob["testo"].replace("{n}", str(ob["n"]))
    return ob


def _intero(azione, chiave):
    n = azione.get(chiave)
    if type(n) is not int or n < 0:  # type() e non isinstance: True e False non sono numeri validi
        raise MossaNonValida("Numero non valido")
    return n


class Partita:
    def __init__(self, dati, giocatori, opzioni=None, rng=None):
        self._prepara(dati, rng)
        piazzamento = (opzioni or {}).get("piazzamento", "auto")
        if piazzamento not in ("auto", "manuale"):
            raise ValueError("piazzamento non valido")
        self.opzioni = {"piazzamento": piazzamento}
        ids = [g["id"] for g in giocatori]
        if not 2 <= len(ids) <= 8 or len(set(ids)) != len(ids) or not all(isinstance(i, str) for i in ids):
            raise ValueError("servono da 2 a 8 giocatori con id diversi")
        if len(dati["obiettivi"]) < len(ids):
            raise ValueError("gli obiettivi non bastano per i giocatori")

        ordine = list(giocatori)
        self.rng.shuffle(ordine)
        obiettivi = self.rng.sample(dati["obiettivi"], len(ordine))
        self.giocatori = [
            {"id": g["id"], "nome": g["nome"], "colore": g["colore"], "eliminato": False, "neutrale": False,
             "obiettivo": obiettivo_per(ob, len(ordine)), "carte": []}
            for g, ob in zip(ordine, obiettivi)]
        self._indice = {g["id"]: i for i, g in enumerate(self.giocatori)}

        cids = list(dati["comuni"])
        self.mazzo = [{"comune": c, "simbolo": SIMBOLI[k % 3]} for k, c in enumerate(cids)]
        self.mazzo += [{"comune": None, "simbolo": JOLLY} for _ in range(N_JOLLY)]
        self.rng.shuffle(self.mazzo)
        self.scarti = []

        self.comuni = dict.fromkeys(cids)
        self.rng.shuffle(cids)
        for k, c in enumerate(cids):
            self.comuni[c] = [k % len(ordine), 1]
        dotazione = dati["dotazione"][str(len(ordine))]
        self.riserva = {g["id"]: max(0, dotazione - len(miei))
                        for g, miei in zip(self.giocatori, self._possedimenti())}

        self.fase = "piazzamento"
        self.giro = 1
        self.di_turno = self.giocatori[0]["id"]
        self.vincitore = None
        self.motivo = None
        self.da_piazzare = 0
        self.occupa = None
        self.ultimo_lancio = None
        self.conquiste_turno = 0
        self.rinforzi_turno = 0
        self.storia = []
        self.stat = {g["id"]: dict(dict.fromkeys(STAT, 0), attese_uccise=0.0, attese_perse=0.0)
                     for g in self.giocatori}
        # Eventi del primo turno: il costruttore non può restituirli.
        self.eventi_iniziali = []
        if piazzamento == "auto":
            for i, g in enumerate(self.giocatori):
                self._piazza_a_caso(i, self.riserva[g["id"]], [])
                self.riserva[g["id"]] = 0
        self._turno_piazzamento(0, self.eventi_iniziali)

    def _prepara(self, dati, rng):
        """Strutture derivate dai dati, uguali per una partita nuova e per una caricata."""
        self.dati = dati
        self.rng = rng if rng is not None else random.SystemRandom()
        self._terra = {c: set() for c in dati["comuni"]}
        for a, b in dati["confini"]:
            self._terra[a].add(b)
            self._terra[b].add(a)
        self._vicini = {c: set(v) for c, v in self._terra.items()}
        for a, b in dati["mare"]:
            self._vicini[a].add(b)
            self._vicini[b].add(a)
        self._zone = {z: frozenset(d["comuni"]) for z, d in dati["zone"].items()}
        self._fiumi = {f: frozenset(d["comuni"]) for f, d in dati["fiumi"].items()}
        self._obiettivi = {ob["id"]: ob for ob in dati["obiettivi"]}
        self._catene = {}
        # Valori che dipendono solo da chi possiede i comuni: si svuota a ogni conquista.
        self._cache = {}

    # ---------- salvataggio ----------

    def salva(self):
        # Copia via JSON: più veloce di deepcopy, e il risultato è di sicuro JSON puro.
        return json.loads(json.dumps({
            "v": 1, "opzioni": self.opzioni,
            "giocatori": [dict(g, obiettivo=g["obiettivo"]["id"]) for g in self.giocatori],
            "comuni": self.comuni, "mazzo": self.mazzo, "scarti": self.scarti, "riserva": self.riserva,
            "fase": self.fase, "giro": self.giro, "di_turno": self.di_turno,
            "vincitore": self.vincitore, "motivo": self.motivo,
            "da_piazzare": self.da_piazzare, "occupa": self.occupa, "ultimo_lancio": self.ultimo_lancio,
            "conquiste_turno": self.conquiste_turno, "rinforzi_turno": self.rinforzi_turno,
            "storia": self.storia, "stat": self.stat}))

    @classmethod
    def carica(cls, dati, d, rng=None):
        d = json.loads(json.dumps(d))
        p = cls.__new__(cls)
        p._prepara(dati, rng)
        if set(d["comuni"]) != set(dati["comuni"]):
            raise ValueError("il salvataggio non corrisponde ai comuni dei dati")
        p.giocatori = d["giocatori"]
        for g in p.giocatori:
            if g["obiettivo"] not in p._obiettivi:
                raise ValueError("obiettivo sconosciuto: %s" % g["obiettivo"])
            g["obiettivo"] = obiettivo_per(p._obiettivi[g["obiettivo"]], len(p.giocatori))
        p._indice = {g["id"]: i for i, g in enumerate(p.giocatori)}
        # Stesso ordine dei dati: il piazzamento a caso dipende dall'ordine dei comuni.
        p.comuni = {c: d["comuni"][c] for c in dati["comuni"]}
        p.eventi_iniziali = []
        for k in ("opzioni", "mazzo", "scarti", "riserva", "fase", "giro", "di_turno", "vincitore", "motivo",
                  "da_piazzare", "occupa", "ultimo_lancio", "conquiste_turno", "rinforzi_turno", "storia", "stat"):
            setattr(p, k, d[k])
        return p

    # ---------- letture ----------

    def _attivo(self, i):
        g = self.giocatori[i]
        return not g["eliminato"] and not g["neutrale"]

    def _possedimenti(self):
        """Insiemi dei comuni di ogni giocatore. Chi li riceve non li modifica."""
        per = self._cache.get("per")
        if per is None:
            per = self._cache["per"] = [set() for _ in self.giocatori]
            for c, (i, _) in self.comuni.items():
                per[i].add(c)
        return per

    def _miei(self, i):
        return [c for c, (j, _) in self.comuni.items() if j == i]

    def _rinforzi(self, miei):
        """(armate, {zona: bonus}, {fiume: bonus}) per chi possiede l'insieme `miei`."""
        zone = {z: self.dati["zone"][z]["bonus"] for z, s in self._zone.items() if s and s <= miei}
        fiumi = {f: self.dati["fiumi"][f]["bonus"] for f, s in self._fiumi.items() if s and s <= miei}
        return len(miei) // 3 + sum(zone.values()) + sum(fiumi.values()), zone, fiumi

    def _costo_catena(self, ob, miei):
        """Comuni non propri sulla catena di terra più corta tra `da` e `a`; None se non c'è strada."""
        arrivo = set(ob["a"])
        costo, coda = {}, []
        for c in ob["da"]:
            costo[c] = 0 if c in miei else 1
            heapq.heappush(coda, (costo[c], c))
        while coda:
            k, c = heapq.heappop(coda)
            if k > costo[c]:
                continue
            if c in arrivo:
                return k
            for v in self._terra[c]:
                kv = k + (0 if v in miei else 1)
                if kv < costo.get(v, kv + 1):
                    costo[v] = kv
                    heapq.heappush(coda, (kv, v))
        return None

    def _parti(self, i, miei):
        """Obiettivo del giocatore come lista di (ho, serve): è raggiunto quando ho >= serve in ogni parte."""
        ob = self.giocatori[i]["obiettivo"]
        tipo = ob["tipo"]
        if tipo == "numero":
            minimo = ob.get("min_armate", 1)
            return [(sum(1 for c in miei if self.comuni[c][1] >= minimo), ob["n"])]
        if tipo == "zone":
            parti = [(len(self._zone[z] & miei), len(self._zone[z])) for z in ob["zone"]]
            altre = [(len(s & miei), len(s)) for z, s in self._zone.items() if z not in ob["zone"] and s]
            # Le zone a scelta più vicine a essere intere.
            altre.sort(key=lambda p: (-p[0] / p[1], p[1] - p[0]))
            return parti + altre[:ob.get("altre", 0)] + [(0, 1)] * (ob.get("altre", 0) - len(altre))
        totale = (len(miei), ob.get("n", 0))
        if tipo == "comuni":
            return [(len(miei.intersection(ob["comuni"])), len(ob["comuni"])), totale]
        if tipo == "catena":
            if ob["id"] not in self._catene:
                self._catene[ob["id"]] = self._costo_catena(ob, set())
            base = self._catene[ob["id"]]
            if base is None:
                return [(0, 1), totale]
            if ("catena", i) not in self._cache:
                self._cache["catena", i] = self._costo_catena(ob, miei)
            return [(base - self._cache["catena", i], base), totale]
        if tipo == "province":
            per = dict.fromkeys(ob["per"], 0)
            for c in miei:
                prov = self.dati["comuni"][c]["prov"]
                if prov in per:
                    per[prov] += 1
            return [(per[prov], n) for prov, n in ob["per"].items()] + [totale]
        raise ValueError("tipo di obiettivo sconosciuto: %s" % tipo)

    def _raggiunto(self, i, miei):
        return all(ho >= serve for ho, serve in self._parti(i, miei))

    def progresso(self, gid):
        i = self._indice.get(gid) if isinstance(gid, str) else None
        if i is None:
            return 0.0
        parti = self._parti(i, self._possedimenti()[i])
        serve = sum(s for _, s in parti)
        return sum(min(h, s) for h, s in parti) / serve if serve else 1.0

    def _tris_possibili(self, i, miei):
        carte = self.giocatori[i]["carte"]
        tris = []
        for terna in itertools.combinations(range(len(carte)), 3):
            scelte = [carte[k] for k in terna]
            valore = valore_tris(scelte)
            if valore:
                tris.append([*terna, valore + BONUS_CARTA * sum(1 for c in scelte if c["comune"] in miei)])
        tris.sort(key=lambda t: -t[3])
        return tris

    def vista(self, gid=None):
        per = self._possedimenti()
        armate = [0] * len(self.giocatori)
        for i, n in self.comuni.values():
            armate[i] += n
        finita = self.fase == "finita"
        v = {
            "fase": self.fase, "giro": self.giro, "di_turno": self.di_turno,
            "giocatori": [
                {"id": g["id"], "nome": g["nome"], "colore": g["colore"], "comuni": len(per[i]),
                 "armate": armate[i], "carte": len(g["carte"]), "eliminato": g["eliminato"],
                 "neutrale": g["neutrale"],
                 "rinforzi_prossimi": self._rinforzi(per[i])[0] if self._attivo(i) else 0}
                for i, g in enumerate(self.giocatori)],
            "comuni": {c: list(x) for c, x in self.comuni.items()},
            "da_piazzare": self.da_piazzare,
            "occupa": dict(self.occupa) if self.occupa else None,
            "ultimo_lancio": self._lancio(),
            "vincitore": {"id": self.vincitore, "obiettivo": self.motivo} if self.vincitore else None,
            "obiettivi_finali": {g["id"]: g["obiettivo"]["testo"] for g in self.giocatori} if finita else None,
        }
        i = self._indice.get(gid) if isinstance(gid, str) else None
        if i is not None:
            g = self.giocatori[i]
            parti = self._parti(i, per[i])
            serve = sum(s for _, s in parti)
            ora = gid == self.di_turno and self.fase == "rinforzi" and not self.occupa
            v["io"] = {
                "id": gid, "carte": [dict(c) for c in g["carte"]],
                "obiettivo": {"id": g["obiettivo"]["id"], "testo": g["obiettivo"]["testo"]},
                "progresso": sum(min(h, s) for h, s in parti) / serve if serve else 1.0,
                "tris": self._tris_possibili(i, per[i]) if ora else [],
            }
        return v

    def _lancio(self):
        u = self.ultimo_lancio
        return dict(u, att=list(u["att"]), dif=list(u["dif"])) if u else None

    # ---------- turni ----------

    def _piazza_a_caso(self, i, n, ev):
        miei = self._miei(i)
        quante = {}
        for _ in range(n):
            c = self.rng.choice(miei)
            quante[c] = quante.get(c, 0) + 1
        for c, k in quante.items():
            self.comuni[c][1] += k
            ev.append({"e": "piazza", "g": self.giocatori[i]["id"], "comune": c, "n": k})

    def _turno_piazzamento(self, i, ev):
        """Tocca al primo giocatore con armate in riserva a partire da `i`; se nessuno ne ha comincia il gioco."""
        n = len(self.giocatori)
        for k in range(n):
            gid = self.giocatori[(i + k) % n]["id"]
            if self.riserva[gid] > 0:
                self.di_turno = gid
                self.da_piazzare = min(ARMATE_PER_GIRO, self.riserva[gid])
                ev.append({"e": "turno", "g": gid, "giro": self.giro})
                return
        self._inizia_turno(next(j for j in range(n) if self._attivo(j)), ev)

    def _inizia_turno(self, i, ev):
        gid = self.giocatori[i]["id"]
        miei = self._possedimenti()[i]
        n, zone, fiumi = self._rinforzi(miei)
        self.di_turno = gid
        self.fase = "rinforzi"
        self.da_piazzare = self.rinforzi_turno = n
        self.conquiste_turno = 0
        self.occupa = self.ultimo_lancio = None
        self.stat[gid]["rinforzi"] += n
        ev.append({"e": "turno", "g": gid, "giro": self.giro})
        ev.append({"e": "rinforzi", "g": gid, "n": n, "comuni": len(miei), "zone": zone, "fiumi": fiumi})

    def _registra(self):
        per = self._possedimenti()
        armate = [0] * len(self.giocatori)
        for i, n in self.comuni.values():
            armate[i] += n
        self.storia.append({
            "giro": self.giro, "g": self.di_turno,
            "comuni": {g["id"]: len(per[i]) for i, g in enumerate(self.giocatori)},
            "armate": {g["id"]: armate[i] for i, g in enumerate(self.giocatori)},
            "rinforzi": self.rinforzi_turno, "conquiste": self.conquiste_turno})

    def _pesca(self, i, ev):
        if not self.mazzo:
            self.mazzo, self.scarti = self.scarti, []
            self.rng.shuffle(self.mazzo)
        if self.mazzo:  # vuoto solo se tutte le carte sono in mano ai giocatori
            self.giocatori[i]["carte"].append(self.mazzo.pop())
            ev.append({"e": "carta", "g": self.giocatori[i]["id"]})

    def _fine_turno(self, ev):
        i = self._indice[self.di_turno]
        if self.conquiste_turno and self._attivo(i):
            self._pesca(i, ev)
        self._registra()
        n = len(self.giocatori)
        for k in range(1, n):
            j = (i + k) % n
            if self._attivo(j):
                if j < i:
                    self.giro += 1
                self._inizia_turno(j, ev)
                # Serve quando comincia il primo giro in cui gli obiettivi valgono.
                self._controlla_vittoria(ev)
                return

    def _completa(self, ev):
        """Chiude quello che chi è di turno ha lasciato in sospeso: occupa col minimo, piazza a caso il resto."""
        i = self._indice[self.di_turno]
        if self.occupa:
            ev.append({"e": "occupa", "g": self.di_turno, "da": self.occupa["da"], "a": self.occupa["a"],
                       "n": self.occupa["min"]})
            self.occupa = None
        if self.fase in ("piazzamento", "rinforzi") and self.da_piazzare:
            self._piazza_a_caso(i, self.da_piazzare, ev)
            if self.fase == "piazzamento":
                self.riserva[self.di_turno] -= self.da_piazzare
            self.da_piazzare = 0

    def _vince(self, i, motivo, ev):
        if self.fase != "piazzamento":
            self._registra()
        self.fase = "finita"
        self.vincitore = self.giocatori[i]["id"]
        self.motivo = motivo
        self.occupa = None
        self.da_piazzare = 0
        ev.append({"e": "vittoria", "g": self.vincitore, "obiettivo": motivo})

    def _controlla_vittoria(self, ev):
        """Obiettivi di tutti i giocatori attivi a partire da chi è di turno, poi l'ultimo rimasto."""
        if self.fase == "finita":
            return
        n = len(self.giocatori)
        if self.fase != "piazzamento" and self.giro > GIRI_SENZA_VITTORIA:
            per = self._possedimenti()
            di_turno = self._indice[self.di_turno]
            for k in range(n):
                i = (di_turno + k) % n
                if self._attivo(i) and self._raggiunto(i, per[i]):
                    self._vince(i, self.giocatori[i]["obiettivo"]["testo"], ev)
                    return
        attivi = [i for i in range(n) if self._attivo(i)]
        if len(attivi) == 1:
            self._vince(attivi[0], ULTIMO_RIMASTO, ev)

    def scadenza(self):
        ev = []
        if self.fase == "finita":
            return ev
        piazzamento = self.fase == "piazzamento"
        self._completa(ev)
        if piazzamento:
            self._turno_piazzamento(self._indice[self.di_turno] + 1, ev)
        self._controlla_vittoria(ev)
        if not piazzamento and self.fase != "finita":
            self._fine_turno(ev)
        return ev

    def abbandona(self, gid):
        i = self._indice.get(gid) if isinstance(gid, str) else None
        if i is None:
            raise MossaNonValida("Non sei in questa partita")
        ev = []
        if self.fase == "finita" or not self._attivo(i):
            return ev
        piazzamento = self.fase == "piazzamento"
        di_turno = gid == self.di_turno
        if di_turno:
            self._completa(ev)
        if piazzamento:
            self._piazza_a_caso(i, self.riserva[gid], ev)
            self.riserva[gid] = 0
        self.giocatori[i]["neutrale"] = True
        ev.append({"e": "neutrale", "g": gid})
        self._controlla_vittoria(ev)
        if di_turno and self.fase != "finita":
            if piazzamento:
                self._turno_piazzamento(i + 1, ev)
            else:
                self._fine_turno(ev)
        return ev

    # ---------- azioni ----------

    def applica(self, gid, azione):
        if self.fase == "finita":
            raise MossaNonValida("La partita è finita")
        i = self._indice.get(gid) if isinstance(gid, str) else None
        if i is None:
            raise MossaNonValida("Non sei in questa partita")
        if gid != self.di_turno:
            raise MossaNonValida("Non è il tuo turno")
        tipo = azione.get("tipo") if isinstance(azione, dict) else None
        if not isinstance(tipo, str) or tipo not in AZIONI:
            raise MossaNonValida("Mossa non valida")
        if self.occupa and tipo != "occupa":
            raise MossaNonValida("Devi prima occupare il comune conquistato")
        ev = []
        chiude = getattr(self, "_az_" + tipo)(i, azione, ev)
        self._controlla_vittoria(ev)
        if chiude and self.fase != "finita":
            self._fine_turno(ev)
        return ev

    def _comune(self, azione, chiave):
        c = azione.get(chiave)
        if not isinstance(c, str) or c not in self.comuni:
            raise MossaNonValida("Comune non valido")
        return c

    def _mio(self, i, azione, chiave):
        c = self._comune(azione, chiave)
        if self.comuni[c][0] != i:
            raise MossaNonValida("Il comune non è tuo")
        return c

    def _rinforzi_piazzati(self):
        """Controllo comune ad attacca, sposta e fine."""
        if self.fase == "piazzamento":
            raise MossaNonValida("Prima va finito il piazzamento")
        if self.da_piazzare:
            raise MossaNonValida("Devi prima piazzare tutti i rinforzi")

    def _az_piazza(self, i, azione, ev, fase="piazzamento"):
        if self.fase != fase:
            raise MossaNonValida("Non è il momento di piazzare armate")
        c = self._mio(i, azione, "comune")
        n = _intero(azione, "n")
        if not 1 <= n <= self.da_piazzare:
            raise MossaNonValida("Puoi piazzare da 1 a %d armate" % self.da_piazzare if self.da_piazzare
                                 else "Non hai armate da piazzare")
        self.comuni[c][1] += n
        self.da_piazzare -= n
        ev.append({"e": "piazza", "g": self.di_turno, "comune": c, "n": n})
        if fase == "piazzamento":
            self.riserva[self.di_turno] -= n
            if not self.da_piazzare:
                self._turno_piazzamento(i + 1, ev)

    def _az_rinforza(self, i, azione, ev):
        self._az_piazza(i, azione, ev, "rinforzi")

    def _az_tris(self, i, azione, ev):
        if self.fase != "rinforzi":
            raise MossaNonValida("Il tris si gioca solo nella fase dei rinforzi")
        carte = self.giocatori[i]["carte"]
        terna = azione.get("carte")
        if (not isinstance(terna, list) or len(terna) != 3 or any(type(k) is not int for k in terna)
                or len(set(terna)) != 3 or not all(0 <= k < len(carte) for k in terna)):
            raise MossaNonValida("Scegli tre carte tue")
        scelte = [carte[k] for k in terna]
        valore = valore_tris(scelte)
        if not valore:
            raise MossaNonValida("Queste tre carte non formano un tris")
        valore += BONUS_CARTA * sum(1 for c in scelte if c["comune"] in self.comuni and self.comuni[c["comune"]][0] == i)
        for k in sorted(terna, reverse=True):
            del carte[k]
        self.scarti += scelte
        self.da_piazzare += valore
        self.stat[self.di_turno]["tris"] += 1
        self.stat[self.di_turno]["armate_tris"] += valore
        ev.append({"e": "tris", "g": self.di_turno, "armate": valore})

    def _az_attacca(self, i, azione, ev):
        self._rinforzi_piazzati()
        da = self._mio(i, azione, "da")
        a = self._comune(azione, "a")
        dadi = _intero(azione, "dadi")
        dif, armate_dif = self.comuni[a]
        armate = self.comuni[da][1]
        if dif == i:
            raise MossaNonValida("Non puoi attaccare un tuo comune")
        if a not in self._vicini[da]:
            raise MossaNonValida("I due comuni non sono collegati")
        if armate < 2:
            raise MossaNonValida("Per attaccare servono almeno 2 armate")
        if not 1 <= dadi <= min(3, armate - 1):
            raise MossaNonValida("Puoi attaccare con dadi da 1 a %d" % min(3, armate - 1))
        if self.giro <= GIRI_PROTETTI and len(self._miei(dif)) == 1:
            raise MossaNonValida("Nessun giocatore può essere eliminato prima del giro %d" % (GIRI_PROTETTI + 1))
        self.fase = "attacco"
        gid, gid_dif = self.di_turno, self.giocatori[dif]["id"]
        n_dif = min(3, armate_dif)
        tiri_att = sorted((self.rng.randint(1, 6) for _ in range(dadi)), reverse=True)
        tiri_dif = sorted((self.rng.randint(1, 6) for _ in range(n_dif)), reverse=True)
        perde_att, perde_dif = confronta(tiri_att, tiri_dif)
        attese_att, attese_dif = perdite_attese(dadi, n_dif)
        self.comuni[da][1] -= perde_att
        self.comuni[a][1] -= perde_dif
        s = self.stat[gid]
        s["lanci"] += 1
        s["uccise"] += perde_dif
        s["perse"] += perde_att
        s["attese_uccise"] += attese_dif
        s["attese_perse"] += attese_att
        s["somma_dadi_att"] += sum(tiri_att)
        s["num_dadi_att"] += dadi
        s = self.stat[gid_dif]
        s["lanci"] += 1
        s["uccise"] += perde_att
        s["perse"] += perde_dif
        s["attese_uccise"] += attese_att
        s["attese_perse"] += attese_dif
        s["somma_dadi_dif"] += sum(tiri_dif)
        s["num_dadi_dif"] += n_dif
        self.ultimo_lancio = {"e": "lancio", "g": gid, "da": da, "a": a, "att": tiri_att, "dif": tiri_dif,
                              "perde_att": perde_att, "perde_dif": perde_dif}
        ev.append(self._lancio())
        if self.comuni[a][1]:
            return
        # Conquista: il minimo entra subito, così nessun comune resta senza armate.
        massimo = self.comuni[da][1] - 1
        self.comuni[a] = [i, dadi]
        self.comuni[da][1] -= dadi
        self._cache.clear()
        self.conquiste_turno += 1
        self.stat[gid]["conquiste"] += 1
        self.stat[gid_dif]["comuni_persi"] += 1
        ev.append({"e": "conquista", "g": gid, "da": da, "a": a, "a_chi": gid_dif})
        if dadi == massimo:
            ev.append({"e": "occupa", "g": gid, "da": da, "a": a, "n": dadi})
        else:
            self.occupa = {"da": da, "a": a, "min": dadi, "max": massimo}
        if not self._miei(dif):
            sconfitto = self.giocatori[dif]
            sconfitto["eliminato"] = True
            self.giocatori[i]["carte"] += sconfitto["carte"]
            sconfitto["carte"] = []
            ev.append({"e": "eliminato", "g": gid_dif, "da_chi": gid})

    def _az_occupa(self, i, azione, ev):
        if not self.occupa:
            raise MossaNonValida("Non c'è un comune da occupare")
        o = self.occupa
        n = _intero(azione, "n")
        if not o["min"] <= n <= o["max"]:
            raise MossaNonValida("Puoi occupare con armate da %d a %d" % (o["min"], o["max"]))
        self.comuni[o["da"]][1] -= n - o["min"]
        self.comuni[o["a"]][1] += n - o["min"]
        self.occupa = None
        ev.append({"e": "occupa", "g": self.di_turno, "da": o["da"], "a": o["a"], "n": n})

    def _collegati(self, i, da, a):
        """Confine, rotta di mare, o catena di comuni propri dello stesso fiume uniti da confini di terra."""
        if a in self._vicini[da]:
            return True
        for fiume in self._fiumi.values():
            if da in fiume and a in fiume:
                visti, coda = {da}, [da]
                while coda:
                    for v in self._terra[coda.pop()]:
                        if v in fiume and v not in visti and self.comuni[v][0] == i:
                            if v == a:
                                return True
                            visti.add(v)
                            coda.append(v)
        return False

    def _az_sposta(self, i, azione, ev):
        self._rinforzi_piazzati()
        da = self._mio(i, azione, "da")
        a = self._mio(i, azione, "a")
        n = _intero(azione, "n")
        if da == a or not self._collegati(i, da, a):
            raise MossaNonValida("I due comuni non sono collegati")
        if not 1 <= n <= self.comuni[da][1] - 1:
            raise MossaNonValida("Nel comune di partenza deve restare almeno 1 armata")
        self.fase = "attacco"
        self.comuni[da][1] -= n
        self.comuni[a][1] += n
        ev.append({"e": "sposta", "g": self.di_turno, "da": da, "a": a, "n": n})
        return True

    def _az_fine(self, i, azione, ev):
        self._rinforzi_piazzati()
        self.fase = "attacco"
        return True
