"""Stanze di Ros'ka: posti, creatore, avvio, tempi dei turni, scadenze, salvataggio.

Qui non ci sono socket. Il server passa i messaggi dei client a Stanze.ricevi() e spedisce
le coppie (connessione, messaggio) che riceve indietro. Una connessione è un oggetto qualsiasi
usabile come chiave di dizionario. Stanze.tic() va chiamato circa una volta al secondo.
Il token del giocatore non resta in memoria e non va su disco: si tiene solo l'id pubblico.
"""
import hashlib
import json
import os
import re
import secrets
import sys
import time

ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ATTESA_VUOTA = 30 * 60          # stanza in attesa senza connessioni
FERMA_VIVO = 24 * 3600          # partita dal vivo senza mosse
FERMA_LENTO = 7 * 24 * 3600     # partita lenta senza mosse
FINITA = 3600                   # partita finita
TURNO_LENTO = 86400
SCADENZE_ABBANDONO = 3          # scadenze di seguito dello stesso giocatore
GRAZIA_RIAVVIO = 30             # tempo minimo per chi è di turno dopo un riavvio
CREATORE_ASSENTE = 60           # in attesa il ruolo di creatore passa dopo questi secondi senza connessione
MAX_ELENCO = 50
MAX_ESPULSI = 16
MAX_SPETTATORI = 8
MAX_SCHEDE = 4                  # connessioni dello stesso giocatore nella stessa stanza

RE_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")
RE_CODICE = re.compile(f"[{ALFABETO}]{{6}}")


def _errore(msg):
    return {"t": "errore", "msg": msg}


def _fuori(motivo):
    return {"t": "fuori", "motivo": motivo}


def _pulisci(testo, massimo):
    """Testo senza caratteri di controllo né spazi doppi; None se non è una stringa o è troppo lungo."""
    if not isinstance(testo, str) or len(testo) > 4 * massimo:
        return None
    testo = "".join(c for c in " ".join(testo.split()) if c.isprintable())
    return testo if len(testo) <= massimo else None


def _opzioni(o, nome_predefinito):
    """Opzioni di una stanza controllate e complete; ValueError con il messaggio per il giocatore."""
    if not isinstance(o, dict):
        raise ValueError("Opzioni della stanza non valide.")
    nome = _pulisci(o.get("nome", ""), 30)
    if nome is None:
        raise ValueError("Nome della stanza non valido (massimo 30 caratteri).")
    pubblica, massimo = o.get("pubblica", False), o.get("max", 6)
    ritmo, tempo, piazzamento = o.get("ritmo", "vivo"), o.get("tempo", 90), o.get("piazzamento", "auto")
    if type(pubblica) is not bool:
        raise ValueError("Visibilità della stanza non valida.")
    if type(massimo) is not int or not 2 <= massimo <= 8:
        raise ValueError("Il numero massimo di giocatori va da 2 a 8.")
    if ritmo not in ("vivo", "lento"):
        raise ValueError("Ritmo non valido.")
    if type(tempo) is not int or tempo not in (60, 90, 120):
        raise ValueError("Il tempo per turno è 60, 90 o 120 secondi.")
    if piazzamento not in ("auto", "manuale"):
        raise ValueError("Tipo di piazzamento non valido.")
    return {"nome": nome or nome_predefinito, "pubblica": pubblica, "max": massimo,
            "ritmo": ritmo, "tempo": tempo, "piazzamento": piazzamento}


class _Conn:
    __slots__ = ("gid", "nome", "codice", "origine")

    def __init__(self, origine):
        self.gid = self.nome = self.codice = None
        self.origine = origine


class Stanza:
    __slots__ = ("codice", "opzioni", "creatore", "giocatori", "stato", "partita", "creata", "scadenza",
                 "scadute", "attiva", "finita_il", "espulsi", "conn", "vuota_da", "assente_da", "origine")

    def __init__(self, codice, opzioni, creatore, adesso, origine=None):
        self.codice, self.opzioni, self.creatore = codice, opzioni, creatore
        self.giocatori = []         # posti: {"id", "nome", "colore"}
        self.stato = "attesa"
        self.partita = None
        self.creata = self.attiva = self.vuota_da = adesso
        self.scadenza = None        # fine del turno in corso, in secondi
        self.scadute = {}           # id -> scadenze di seguito
        self.finita_il = None
        self.espulsi = []
        self.conn = {}              # connessione -> id (giocatori e spettatori)
        self.assente_da = None      # da quando il creatore non ha connessioni
        self.origine = origine      # indirizzo di chi ha creato la stanza: solo in memoria

    @property
    def durata(self):
        return TURNO_LENTO if self.opzioni["ritmo"] == "lento" else self.opzioni["tempo"]

    def posto(self, gid):
        return next((g for g in self.giocatori if g["id"] == gid), None)


class Stanze:
    def __init__(self, cartella, dati=None, motore=None, orologio=time.time, rng=None,
                 max_stanze=300, max_per_origine=8, log=None):
        if motore is None:
            from . import motore
        self.motore = motore
        self.dati = motore.carica_dati() if dati is None else dati
        self.cartella, self.orologio, self.rng = cartella, orologio, rng
        self.max_stanze, self.max_per_origine = max_stanze, max_per_origine
        self.log = log or (lambda m: print(m, file=sys.stderr, flush=True))
        self.stanze = {}            # codice -> Stanza
        self.conn = {}              # connessione -> _Conn
        self._azioni = {"elenco": self._elenco, "crea": self._crea, "entra": self._entra,
                        "colore": self._colore, "avvia": self._avvia, "espelli": self._espelli,
                        "esci": self._esci, "mossa": self._mossa}
        os.makedirs(cartella, exist_ok=True)

    # ---- connessioni

    def connetti(self, conn, origine=None):
        self.conn[conn] = _Conn(origine)

    def disconnetti(self, conn):
        c = self.conn.pop(conn, None)
        return self._stacca(conn, c) if c else []

    def ricevi(self, conn, msg):
        """Applica il messaggio di un client; restituisce la lista (connessione, messaggio) da spedire."""
        c = self.conn[conn]
        t = msg.get("t")
        if t == "ciao":
            return self._ciao(conn, c, msg)
        if c.gid is None:
            return [(conn, _errore('Manca il saluto: il primo messaggio è "ciao".'))]
        azione = self._azioni.get(t) if isinstance(t, str) else None
        if azione is None:
            return [(conn, _errore("Messaggio sconosciuto."))]
        return azione(conn, c, msg)

    def tic(self):
        """Tempi scaduti: turni, stanze ferme, creatore assente. Restituisce i messaggi da spedire."""
        adesso, out = self.orologio(), []
        for s in list(self.stanze.values()):
            if s.stato == "corso":
                if adesso - s.attiva > (FERMA_LENTO if s.opzioni["ritmo"] == "lento" else FERMA_VIVO):
                    out += self._chiudi(s, "La partita è ferma da troppo tempo: la stanza è chiusa.")
                elif s.scadenza is not None and adesso >= s.scadenza:
                    out += self._scaduto(s)
            elif s.stato == "finita":
                if adesso - s.finita_il > FINITA:
                    out += self._chiudi(s, "La partita è finita: la stanza è chiusa.")
            elif not s.conn:
                if adesso - s.vuota_da > ATTESA_VUOTA:
                    out += self._chiudi(s, "")
            elif s.assente_da is not None and adesso - s.assente_da > CREATORE_ASSENTE:
                out += self._passa_creatore(s)
        return out

    def riepilogo(self, codice):
        """(stanza, partita) per roska.riepilogo; None se la stanza non esiste o la partita non è iniziata."""
        s = self.stanze.get(codice)
        if s is None or s.partita is None:
            return None
        return {"codice": s.codice, "nome": s.opzioni["nome"], "opzioni": s.opzioni,
                "creata": s.creata, "stato": s.stato}, s.partita

    # ---- messaggi dei client

    def _ciao(self, conn, c, msg):
        token, nome = msg.get("token"), _pulisci(msg.get("nome"), 20)
        if not isinstance(token, str) or not RE_TOKEN.fullmatch(token):
            return [(conn, _errore("Token non valido."))]
        if not nome:
            return [(conn, _errore("Nome non valido (da 1 a 20 caratteri)."))]
        gid = hashlib.sha256(b"roska:" + token.encode()).hexdigest()[:10]
        if c.gid not in (None, gid):
            return [(conn, _errore("Questa connessione ha già un altro giocatore."))]
        c.gid, c.nome = gid, nome
        out = [(conn, {"t": "benvenuto", "id": gid})]
        s = self.stanze.get(c.codice)
        posto = s.posto(gid) if s and s.stato == "attesa" else None
        if posto and posto["nome"] != nome:
            posto["nome"] = nome
            self._salva(s)
            out += self._diffondi(s)
        return out

    def _elenco(self, conn, c, msg):
        stanze = [{"codice": s.codice, "nome": s.opzioni["nome"], "giocatori": len(s.giocatori),
                   "max": s.opzioni["max"], "ritmo": s.opzioni["ritmo"], "tempo": s.opzioni["tempo"]}
                  for s in self.stanze.values() if s.stato == "attesa" and s.opzioni["pubblica"]]
        stanze.sort(key=lambda x: self.stanze[x["codice"]].creata, reverse=True)
        return [(conn, {"t": "elenco", "stanze": stanze[:MAX_ELENCO]})]

    def _crea(self, conn, c, msg):
        try:
            opzioni = _opzioni(msg.get("opzioni", {}), f"Stanza di {c.nome}")
        except ValueError as e:
            return [(conn, _errore(str(e)))]
        aperte = sum(1 for s in self.stanze.values() if s.origine == c.origine and s.stato != "finita")
        if len(self.stanze) >= self.max_stanze or (c.origine is not None and aperte >= self.max_per_origine):
            return [(conn, _errore("Troppe stanze aperte. Riprova più tardi."))]
        codice = "".join(secrets.choice(ALFABETO) for _ in range(6))
        while codice in self.stanze:
            codice = "".join(secrets.choice(ALFABETO) for _ in range(6))
        out = self._stacca(conn, c)
        s = self.stanze[codice] = Stanza(codice, opzioni, c.gid, self.orologio(), c.origine)
        s.giocatori.append({"id": c.gid, "nome": c.nome, "colore": 0})
        self._attacca(s, conn, c)
        self._salva(s)
        return out + self._diffondi(s)

    def _entra(self, conn, c, msg):
        codice = msg.get("codice")
        if not isinstance(codice, str):
            return [(conn, _errore("Codice della stanza non valido."))]
        s = self.stanze.get(codice.strip().upper())
        if s is None:
            return [(conn, _fuori("La stanza non esiste più."))]
        if c.codice == s.codice:
            return self._diffondi(s, solo=conn)
        posto = s.posto(c.gid)
        if posto is not None:
            if sum(1 for g in s.conn.values() if g == c.gid) >= MAX_SCHEDE:
                return [(conn, _errore("Hai troppe schede aperte su questa stanza."))]
        elif s.stato == "attesa":
            if c.gid in s.espulsi:
                return [(conn, _fuori("Il creatore ti ha tolto da questa stanza."))]
            if len(s.giocatori) >= s.opzioni["max"]:
                return [(conn, _errore("La stanza è piena."))]
        elif sum(1 for g in s.conn.values() if s.posto(g) is None) >= MAX_SPETTATORI:
            return [(conn, _errore("Troppi spettatori in questa stanza."))]
        out = self._stacca(conn, c)
        if s.stato == "attesa":
            if posto is None:
                liberi = set(range(8)) - {g["colore"] for g in s.giocatori}
                s.giocatori.append({"id": c.gid, "nome": c.nome, "colore": min(liberi)})
                self._salva(s)
            elif posto["nome"] != c.nome:
                posto["nome"] = c.nome
                self._salva(s)
        gia_connesso = c.gid in s.conn.values()
        self._attacca(s, conn, c)
        # Uno spettatore, o una seconda scheda dello stesso giocatore, non cambia niente per gli altri.
        solo = conn if (posto is None and s.stato != "attesa") or gia_connesso else None
        return out + self._diffondi(s, solo=solo)

    def _colore(self, conn, c, msg):
        s, colore = self._stanza(c), msg.get("colore")
        posto = s.posto(c.gid) if s else None
        if posto is None or s.stato != "attesa":
            return [(conn, _errore("Il colore si sceglie solo in sala d'attesa."))]
        if type(colore) is not int or not 0 <= colore <= 7:
            return [(conn, _errore("Colore non valido."))]
        if any(g["colore"] == colore and g is not posto for g in s.giocatori):
            return [(conn, _errore("Colore già preso."))]
        posto["colore"] = colore
        self._salva(s)
        return self._diffondi(s)

    def _avvia(self, conn, c, msg):
        s = self._stanza(c)
        if s is None or s.stato != "attesa" or s.creatore != c.gid:
            return [(conn, _errore("Solo il creatore avvia la partita, dalla sala d'attesa."))]
        if len(s.giocatori) < 2:
            return [(conn, _errore("Servono almeno 2 giocatori."))]
        s.partita = self.motore.Partita(self.dati, [dict(g) for g in s.giocatori],
                                        {"piazzamento": s.opzioni["piazzamento"]}, self.rng)
        s.stato, s.espulsi = "corso", []
        s.attiva = self.orologio()
        s.scadenza = s.attiva + s.durata
        self._salva(s)
        return self._diffondi(s, getattr(s.partita, "eventi_iniziali", None))

    def _espelli(self, conn, c, msg):
        s, gid = self._stanza(c), msg.get("id")
        if s is None or s.stato != "attesa" or s.creatore != c.gid:
            return [(conn, _errore("Solo il creatore toglie un giocatore, dalla sala d'attesa."))]
        posto = s.posto(gid) if isinstance(gid, str) else None
        if posto is None or gid == c.gid:
            return [(conn, _errore("Giocatore non trovato."))]
        s.giocatori.remove(posto)
        s.espulsi = (s.espulsi + [gid])[-MAX_ESPULSI:]
        out = self._togli_conn(s, gid, "Il creatore ti ha tolto dalla stanza.")
        self._salva(s)
        return out + self._diffondi(s)

    def _esci(self, conn, c, msg):
        s, gid = self._stanza(c), c.gid
        if s is None:
            return [(conn, _errore("Non sei in una stanza."))]
        posto = s.posto(gid)
        out = self._togli_conn(s, gid, "Sei uscito dalla stanza.")
        if posto is None:
            return out
        if s.stato == "attesa":
            i = s.giocatori.index(posto)
            s.giocatori.pop(i)
            if not s.giocatori:
                return out + self._chiudi(s, "")
            if s.creatore == gid:
                s.creatore = s.giocatori[i % len(s.giocatori)]["id"]
                s.assente_da = None
                self._assenza(s)
            self._salva(s)
            return out + self._diffondi(s)
        eventi = []
        if s.stato == "corso" and self._gioca(s, gid):
            prima = self._turno(s)
            eventi = s.partita.abbandona(gid)
            s.scadute.pop(gid, None)
            self._dopo(s, prima, eventi, salva=True)
        return out + self._diffondi(s, eventi)

    def _mossa(self, conn, c, msg):
        s, azione = self._stanza(c), msg.get("azione")
        if s is None or s.stato != "corso":
            return [(conn, _errore("Nessuna partita in corso."))]
        if s.posto(c.gid) is None:
            return [(conn, _errore("Sei uno spettatore: non puoi fare mosse."))]
        if not isinstance(azione, dict):
            return [(conn, _errore("Mossa non valida."))]
        prima = self._turno(s)
        try:
            eventi = s.partita.applica(c.gid, azione)
        except self.motore.MossaNonValida as e:
            return [(conn, _errore(str(e)))]
        s.scadute.pop(c.gid, None)
        s.attiva = self.orologio()
        self._dopo(s, prima, eventi)
        return self._diffondi(s, eventi)

    # ---- stato delle stanze

    def _stanza(self, c):
        return self.stanze.get(c.codice)

    def _attacca(self, s, conn, c):
        s.conn[conn] = c.gid
        c.codice = s.codice
        self._assenza(s)

    def _stacca(self, conn, c):
        """Toglie la connessione dalla sua stanza. Il posto resta: lo stesso token lo ritrova."""
        s, c.codice = self.stanze.get(c.codice), None
        if s is None or conn not in s.conn:
            return []
        gid = s.conn.pop(conn)
        if not s.conn:
            s.vuota_da = self.orologio()
        self._assenza(s)
        if gid in s.conn.values() or s.posto(gid) is None:
            return []
        return self._diffondi(s)

    def _togli_conn(self, s, gid, motivo):
        """Manda "fuori" a tutte le connessioni di un giocatore e le toglie dalla stanza."""
        sue = [k for k, g in s.conn.items() if g == gid]
        for k in sue:
            del s.conn[k]
            self.conn[k].codice = None
        if not s.conn:
            s.vuota_da = self.orologio()
        self._assenza(s)
        return [(k, _fuori(motivo)) for k in sue]

    def _assenza(self, s):
        if s.creatore in s.conn.values():
            s.assente_da = None
        elif s.assente_da is None:
            s.assente_da = self.orologio()

    def _passa_creatore(self, s):
        """In attesa, con il creatore assente, il ruolo passa al primo giocatore connesso dopo di lui."""
        connessi = set(s.conn.values())
        i = next((k for k, g in enumerate(s.giocatori) if g["id"] == s.creatore), 0)
        ordine = s.giocatori[i + 1:] + s.giocatori[:i]
        nuovo = next((g["id"] for g in ordine if g["id"] in connessi), None)
        if nuovo is None:
            return []
        s.creatore, s.assente_da = nuovo, None
        self._salva(s)
        return self._diffondi(s)

    def _chiudi(self, s, motivo):
        out = [(k, _fuori(motivo)) for k in s.conn]
        for k in s.conn:
            self.conn[k].codice = None
        s.conn.clear()
        del self.stanze[s.codice]
        try:
            os.remove(self._percorso(s.codice))
        except FileNotFoundError:
            pass
        except OSError as e:
            self.log(f"stanza {s.codice}: file non cancellato ({e})")
        return out

    def _pubblico(self, s):
        connessi = set(s.conn.values())
        return {"codice": s.codice, "nome": s.opzioni["nome"], "stato": s.stato, "creatore": s.creatore,
                "opzioni": s.opzioni,
                "giocatori": [{**g, "connesso": g["id"] in connessi} for g in s.giocatori],
                "scadenza": None if s.scadenza is None else int(s.scadenza * 1000)}

    def _diffondi(self, s, eventi=None, solo=None):
        """Lo stato completo della stanza per ogni connessione (o per una sola), ognuna con la sua vista."""
        pubblico, viste, out = self._pubblico(s), {}, []
        for conn, gid in s.conn.items():
            if solo is not None and conn is not solo:
                continue
            chi = gid if s.posto(gid) else None
            if s.partita is not None and chi not in viste:
                viste[chi] = s.partita.vista(chi)
            out.append((conn, {"t": "stanza", "stanza": pubblico, "partita": viste.get(chi),
                               "eventi": eventi or []}))
        return out

    # ---- partita in corso

    def _turno(self, s):
        p = s.partita
        return p.di_turno, p.giro, p.fase == "piazzamento"

    def _gioca(self, s, gid):
        return any(g["id"] == gid and not g["eliminato"] and not g["neutrale"] for g in s.partita.giocatori)

    def _dopo(self, s, prima, eventi, salva=False):
        """Dopo un cambiamento della partita: fine della partita, tempo del nuovo turno, salvataggio."""
        adesso = self.orologio()
        if s.partita.fase == "finita":
            s.stato, s.scadenza, s.finita_il = "finita", None, adesso
            salva = True
        elif self._turno(s) != prima or any(e.get("e") == "turno" for e in eventi):
            s.scadenza = adesso + s.durata
            salva = True
        if salva:
            self._salva(s)

    def _scaduto(self, s):
        p, prima = s.partita, self._turno(s)
        gid = p.di_turno
        # Il nuovo tempo si fissa prima: se il motore fallisce, la stanza non riprova a ogni tic.
        s.scadenza = self.orologio() + s.durata
        eventi = list(p.scadenza())
        s.scadute[gid] = s.scadute.get(gid, 0) + 1
        if s.scadute[gid] >= SCADENZE_ABBANDONO:
            del s.scadute[gid]
            if p.fase != "finita" and self._gioca(s, gid):
                eventi += p.abbandona(gid)
        self._dopo(s, prima, eventi, salva=True)
        return self._diffondi(s, eventi)

    # ---- salvataggio

    def _percorso(self, codice):
        return os.path.join(self.cartella, codice + ".json")

    def _salva(self, s):
        d = {"v": 1, "codice": s.codice, "opzioni": s.opzioni, "creatore": s.creatore,
             "giocatori": s.giocatori, "stato": s.stato, "creata": s.creata, "salvata": self.orologio(),
             "scadenza": s.scadenza, "scadute": s.scadute, "attiva": s.attiva, "finita_il": s.finita_il,
             "espulsi": s.espulsi, "partita": s.partita.salva() if s.partita else None}
        percorso = self._percorso(s.codice)
        try:
            with open(percorso + ".tmp", "w", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
            os.replace(percorso + ".tmp", percorso)
        except OSError as e:
            # La partita continua in memoria; il prossimo salvataggio riprova.
            self.log(f"stanza {s.codice}: salvataggio non riuscito ({e})")

    def carica(self):
        """Rilegge le stanze salvate. Il tempo passato dall'ultimo salvataggio non conta. Restituisce quante."""
        adesso = self.orologio()
        for nome in sorted(os.listdir(self.cartella)):
            percorso = os.path.join(self.cartella, nome)
            if not nome.endswith((".json", ".tmp")):
                continue
            if len(self.stanze) >= self.max_stanze:
                self.log(f"{nome}: troppe stanze salvate, ignorata")
                continue
            try:
                if nome.endswith(".tmp"):   # resto di un salvataggio interrotto
                    os.remove(percorso)
                    continue
                with open(percorso, encoding="utf-8") as f:
                    s = self._da_file(json.load(f), adesso)
                if s.codice + ".json" != nome:
                    raise ValueError("il codice non corrisponde al nome del file")
            except Exception as e:  # un file corrotto, di qualsiasi tipo, non deve fermare l'avvio
                self.log(f"{nome}: stanza salvata non leggibile, ignorata ({type(e).__name__}: {e})")
                continue
            self.stanze[s.codice] = s
        return len(self.stanze)

    def _da_file(self, d, adesso):
        if d["v"] != 1 or not RE_CODICE.fullmatch(d["codice"]) or d["stato"] not in ("attesa", "corso", "finita"):
            raise ValueError("campi non validi")
        opzioni = _opzioni(d["opzioni"], "")
        giocatori = [{"id": str(g["id"]), "nome": str(g["nome"]), "colore": int(g["colore"])} for g in d["giocatori"]]
        if not opzioni["nome"] or not 1 <= len(giocatori) <= 8 or (d["partita"] is None) != (d["stato"] == "attesa"):
            raise ValueError("campi non validi")
        s = Stanza(d["codice"], opzioni, str(d["creatore"]), adesso)
        s.giocatori, s.stato, s.creata = giocatori, d["stato"], float(d["creata"])
        s.espulsi = [str(g) for g in d["espulsi"]][-MAX_ESPULSI:]
        s.scadute = {str(g): int(n) for g, n in d["scadute"].items()}
        s.assente_da = adesso
        if d["partita"] is not None:
            s.partita = self.motore.Partita.carica(self.dati, d["partita"], self.rng)
        fermo = adesso - float(d["salvata"])
        s.attiva = float(d["attiva"]) + fermo
        if s.stato == "finita":
            s.finita_il = float(d["finita_il"]) + fermo
        elif s.stato == "corso":
            s.scadenza = max(float(d["scadenza"]) + fermo, adesso + GRAZIA_RIAVVIO)
        return s
