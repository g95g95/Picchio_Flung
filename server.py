"""Server di Lentà e di Ros'ka sulla porta 8795: asyncio, un processo, un thread.

Serve solo i file pubblici del gioco elencati in PUBBLICI (niente elenchi di cartelle):
CLAUDE.md, tasks/, strumenti/, server.py e il resto del repo restano privati.
GET /healthz risponde "ok": lo usa il controllo del servizio.
GET /?km=295&n=2 risponde con index.html con i meta tag dell'anteprima del risultato.
/ws è il WebSocket di Ros'ka (RFC 6455, scritto a mano); le stanze sono in roska/stanze.py.
GET /riepilogo?stanza=<codice>&formato=html|pdf fa scaricare il riepilogo di una partita.
Ascolta su 127.0.0.1: da fuori si arriva solo tramite il tunnel cloudflared.
"""
import asyncio
import base64
import binascii
import hashlib
import html
import json
import mimetypes
import os
import re
import stat
import struct
import sys
import time
import traceback
from datetime import timezone
from email.utils import formatdate, parsedate_to_datetime
from http import HTTPStatus
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # con "python -I" la cartella dello script non è in sys.path
from roska.stanze import Stanze  # noqa: E402

# Percorsi pubblici: file esatti, o cartelle (con "/" finale) di cui si servono i file con l'estensione indicata.
PUBBLICI = {"index.html", "roska.html", "roska-manuale.html", "font.css", "config.js", "anteprima.png",
            "esempi/foglio-esempio.csv"}
CARTELLE_PUBBLICHE = {"dati/": ".js", "anteprime/": ".jpg", "manuale/": ".jpg"}
HOST = os.environ.get("PICCHIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("PICCHIO_PORT", "8795"))
PARTITE = os.environ.get("PICCHIO_PARTITE") or os.path.join(ROOT, "logs", "partite")


def _limite(nome, predefinito):
    return int(os.environ.get(nome, predefinito))


# Limiti a protezione della RAM. Ogni limite si cambia con la variabile d'ambiente dello stesso nome
# con il prefisso PICCHIO_ (lo fa la prova di carico strumenti/carico.mjs).
# Misura del 2026-12-08 (carico.mjs, 600 stanze da 6, 3601 WebSocket): 396 MB al picco, circa 0,1 MB per
# giocatore collegato (73 KB a WebSocket fermo); 343 mosse al secondo con il thread saturo, contro le 200
# di 600 stanze con giocatori umani (una mossa ogni 3 secondi per stanza). Al limite pieno: circa 450 MB.
MAX_CONNESSIONI = _limite("PICCHIO_MAX_CONNESSIONI", 5000)      # socket aperti in tutto, HTTP e WebSocket
MAX_WS = _limite("PICCHIO_MAX_WS", 4000)                        # WebSocket aperti: il resto resta a Lentà
MAX_WS_PER_IP = _limite("PICCHIO_MAX_WS_PER_IP", 20)            # per CF-Connecting-IP, o per indirizzo del socket
MAX_STANZE = _limite("PICCHIO_MAX_STANZE", 600)
MAX_STANZE_PER_IP = _limite("PICCHIO_MAX_STANZE_PER_IP", 8)     # stanze non finite create dallo stesso indirizzo
MSG_AL_SECONDO = _limite("PICCHIO_MSG_AL_SECONDO", 10)          # frame per connessione; oltre, la connessione si chiude
RAFFICA = 2 * MSG_AL_SECONDO
CODA_INVIO = _limite("PICCHIO_CODA_INVIO", 128 * 1024)          # byte in attesa di invio per connessione
CODA_MESSAGGI = 2000            # messaggi dei client in attesa di essere applicati, in tutto
MAX_FRAME = 4096                # byte di un frame WebSocket in arrivo
MAX_TESTA = 8192                # byte della riga di richiesta più le intestazioni
RIEPILOGHI_AL_SECONDO = 2       # in tutto: un riepilogo tiene occupato l'unico thread

TEMPO_TESTA = 10                # secondi per mandare la prima richiesta completa
ATTESA_RICHIESTA = 100          # secondi di attesa della richiesta successiva sulla stessa connessione
TEMPO_INVIO = 30                # secondi di attesa di un client che non legge la risposta
TEMPO_CHIUSURA = 5
PING = 30                       # secondi tra due ping del server su ogni WebSocket

TIPI = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".wasm": "application/wasm",
}
GUID_WS = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TESTO, CHIUSURA, PING_WS, PONG_WS = 0x1, 0x8, 0x9, 0xA


def log(msg):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def parametri_risultato(query):
    """(km, n) dalla query del link condiviso, n None se assente; None se i parametri mancano o non sono validi."""
    q = parse_qs(query, keep_blank_values=True)
    km, n = q.get("km", []), q.get("n", [None])
    if len(km) != 1 or len(n) != 1 or not re.fullmatch(r"[0-9]{1,3}", km[0]):
        return None
    if n[0] is not None and not re.fullmatch(r"[0-9]{1,5}", n[0]):
        return None
    km, n = int(km[0]), None if n[0] is None else int(n[0])
    if km > 500 or km % 5 or (n is not None and n < 1):
        return None
    return km, n


def pagina_risultato(pagina, km, n):
    """index.html con i meta tag Open Graph del risultato; None se un meta tag atteso manca o è doppio."""
    def meta(prop):
        trovati = re.findall(rf'<meta property="{prop}" content="([^"]*)">', pagina)
        return html.unescape(trovati[0]) if len(trovati) == 1 else None

    url, immagine = meta("og:url"), meta("og:image")
    if url is None or immagine is None:
        return None
    nuovi = {
        "og:url": urljoin(url, f"?km={km}" + (f"&n={n}" if n else "")),
        "og:title": f"Lentà #{n} — {km} km" if n else f"Lentà — {km} km",
        "og:image": urljoin(immagine, f"anteprime/{km}.jpg"),
        "og:image:type": "image/jpeg",
        "og:image:width": "1200",
        "og:image:height": "630",
        "og:image:alt": f"Lentà: il percorso della spedizione, arrivata a {km} km",
    }
    for prop, valore in nuovi.items():
        pagina, quanti = re.subn(rf'(<meta property="{prop}" content=")[^"]*(">)',
                                 lambda m: m[1] + html.escape(valore) + m[2], pagina)
        if quanti != 1:
            return None
    return pagina


class Richiesta:
    __slots__ = ("metodo", "percorso", "query", "h", "tieni", "ip", "riga")


def leggi_testa(testa, ip_socket):
    """La richiesta HTTP dai byte fino alla riga vuota; None se non è valida."""
    righe = testa[:-4].decode("latin-1").split("\r\n")
    m = re.fullmatch(r"([A-Z]+) (/[^ ]*) HTTP/1\.([01])", righe[0])
    if not m:
        return None
    h = {}
    for riga in righe[1:]:
        nome, due_punti, valore = riga.partition(":")
        if not due_punti or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", nome):
            return None
        nome, valore = nome.lower(), valore.strip()
        h[nome] = f"{h[nome]}, {valore}" if nome in h else valore
    r = Richiesta()
    r.metodo, r.h = m[1], h
    r.percorso, _, r.query = m[2].partition("#")[0].partition("?")
    r.tieni = m[3] == "1" and "close" not in _elenco(h.get("connection", ""))
    # Dietro il tunnel l'indirizzo del socket è sempre 127.0.0.1: quello vero è in CF-Connecting-IP.
    cf = h.get("cf-connecting-ip", "")
    r.ip = cf if re.fullmatch(r"[0-9A-Fa-f:.]{3,45}", cf) else ip_socket
    r.riga = re.sub(r"[^\x20-\x7e]", "?", righe[0])
    return r


def _elenco(valore):
    return {v.strip().lower() for v in valore.split(",")}


def non_modificato(h, mtime):
    if "if-modified-since" not in h or "if-none-match" in h:
        return False
    try:
        da = parsedate_to_datetime(h["if-modified-since"])
    except (TypeError, ValueError, IndexError, OverflowError):
        return False
    if da.tzinfo is None:
        da = da.replace(tzinfo=timezone.utc)
    return int(mtime) <= da.timestamp()


def origine_ammessa(h):
    """Vero se Origin è lo stesso host di Host, o localhost. Un client che non è un browser non manda Origin."""
    if "origin" not in h:
        return True
    try:
        origine = urlsplit(h["origin"])
        nome, _ = origine.hostname, origine.port  # .port solleva ValueError se la porta non è un numero
    except ValueError:
        return False
    return nome in ("localhost", "127.0.0.1", "::1") or (bool(nome) and origine.netloc.lower() == h.get("host", "").lower())


def frame(opcode, dati):
    n = len(dati)
    if n < 126:
        return bytes((0x80 | opcode, n)) + dati
    if n < 65536:
        return struct.pack("!BBH", 0x80 | opcode, 126, n) + dati
    return struct.pack("!BBQ", 0x80 | opcode, 127, n) + dati


class ChiusuraWS(Exception):
    """Frame non accettato: la connessione si chiude con questo codice (RFC 6455, 7.4.1)."""
    def __init__(self, codice):
        self.codice = codice


async def leggi_frame(reader):
    """(opcode, dati) del prossimo frame di un client. Solo frame interi, mascherati, fino a MAX_FRAME byte."""
    b0, b1 = await reader.readexactly(2)
    opcode, n = b0 & 0x0F, b1 & 0x7F
    if b0 & 0x70 or not b1 & 0x80:
        raise ChiusuraWS(1002)
    if opcode in (CHIUSURA, PING_WS, PONG_WS):
        if not b0 & 0x80 or n > 125:
            raise ChiusuraWS(1002)
    elif opcode in (0x0, 0x2) or (opcode == TESTO and not b0 & 0x80):
        raise ChiusuraWS(1003)  # binario o frammentato
    elif opcode != TESTO:
        raise ChiusuraWS(1002)
    if n == 126:
        n, = struct.unpack("!H", await reader.readexactly(2))
    elif n == 127:
        n, = struct.unpack("!Q", await reader.readexactly(8))
    if n > MAX_FRAME:
        raise ChiusuraWS(1009)
    chiave = await reader.readexactly(4)
    dati = await reader.readexactly(n)
    maschera = (chiave * (n // 4 + 1))[:n]
    return opcode, (int.from_bytes(dati, "big") ^ int.from_bytes(maschera, "big")).to_bytes(n, "big")


class Secchio:
    """Limite di frequenza: `ritmo` gettoni al secondo, al massimo `capienza` da parte."""
    __slots__ = ("ritmo", "capienza", "gettoni", "ultimo")

    def __init__(self, ritmo, capienza):
        self.ritmo, self.capienza, self.gettoni, self.ultimo = ritmo, capienza, capienza, time.monotonic()

    def prendi(self):
        adesso = time.monotonic()
        self.gettoni = min(self.capienza, self.gettoni + (adesso - self.ultimo) * self.ritmo)
        self.ultimo = adesso
        if self.gettoni < 1:
            return False
        self.gettoni -= 1
        return True


class Cliente:
    """Un WebSocket aperto. È la chiave della connessione per roska.stanze."""
    __slots__ = ("writer", "ip", "vivo", "secchio")

    def __init__(self, writer, ip):
        self.writer, self.ip, self.vivo = writer, ip, True
        self.secchio = Secchio(MSG_AL_SECONDO, RAFFICA)


class Server:
    def __init__(self, stanze):
        self.stanze = stanze        # None se Ros'ka non è disponibile: Lentà funziona lo stesso
        self.aperte = 0             # socket aperti
        self.clienti = set()        # WebSocket aperti
        self.per_ip = {}            # indirizzo -> WebSocket aperti
        self.coda = asyncio.Queue(CODA_MESSAGGI)    # (cliente, messaggio) da applicare
        self.riepiloghi = Secchio(RIEPILOGHI_AL_SECONDO, 2 * RIEPILOGHI_AL_SECONDO)

    async def servi(self, reader, writer):
        if self.aperte >= MAX_CONNESSIONI:
            writer.transport.abort()
            return
        self.aperte += 1
        try:
            await self._richieste(reader, writer)
        except (OSError, asyncio.IncompleteReadError):
            pass  # il client ha chiuso, o non ha letto o scritto in tempo
        except Exception:
            log("errore non previsto:\n" + traceback.format_exc())
        finally:
            self.aperte -= 1
            writer.close()
            try:
                async with asyncio.timeout(TEMPO_CHIUSURA):
                    await writer.wait_closed()
            except OSError:
                writer.transport.abort()

    async def _richieste(self, reader, writer):
        ip_socket = writer.get_extra_info("peername")[0]
        attesa = TEMPO_TESTA
        while True:
            try:
                async with asyncio.timeout(attesa):
                    testa = await reader.readuntil(b"\r\n\r\n")
            except asyncio.LimitOverrunError:
                return await self._rifiuta(writer, ip_socket, 431)
            r = leggi_testa(testa, ip_socket)
            if r is None:
                return await self._rifiuta(writer, ip_socket, 400)
            # Il server non legge corpi: dopo una richiesta con un corpo la connessione si chiude.
            corpo = r.h.get("content-length", "0") != "0" or "transfer-encoding" in r.h
            if corpo:
                r.tieni = False
            if r.metodo not in ("GET", "HEAD"):
                await self._rispondi(writer, r, 405, [("Allow", "GET, HEAD")])
            elif corpo:
                await self._rispondi(writer, r, 400)
            elif r.percorso == "/healthz":
                await self._rispondi(writer, r, 200, [("Content-Type", "text/plain; charset=utf-8"),
                                                      ("Cache-Control", "no-store")], b"ok")
            elif r.percorso == "/ws":
                return await self._websocket(reader, writer, r)
            elif r.percorso == "/riepilogo":
                await self._riepilogo(writer, r)
            else:
                await self._file(writer, r)
            if not r.tieni:
                return
            attesa = ATTESA_RICHIESTA

    # ---- HTTP

    def _testa(self, r, stato, intestazioni):
        righe = [f"HTTP/1.1 {stato} {HTTPStatus(stato).phrase}", f"Date: {formatdate(usegmt=True)}",
                 "X-Content-Type-Options: nosniff"]
        righe += [f"{nome}: {valore}" for nome, valore in intestazioni]
        if not any(nome == "Cache-Control" for nome, _ in intestazioni):
            righe.append("Cache-Control: no-cache")
        if not r.tieni:
            righe.append("Connection: close")
        log(f'{r.ip} "{r.riga}" {stato}')
        return ("\r\n".join(righe) + "\r\n\r\n").encode("latin-1")

    async def _rispondi(self, writer, r, stato, intestazioni=(), corpo=None):
        if corpo is None:
            corpo = f"{stato} {HTTPStatus(stato).phrase}\n".encode()
            intestazioni = [*intestazioni, ("Content-Type", "text/plain; charset=utf-8")]
        testa = self._testa(r, stato, [*intestazioni, ("Content-Length", len(corpo))])
        writer.write(testa if r.metodo == "HEAD" else testa + corpo)
        await self._svuota(writer)

    async def _rifiuta(self, writer, ip, stato):
        r = Richiesta()
        r.metodo, r.tieni, r.ip, r.riga = "GET", False, ip, "-"
        await self._rispondi(writer, r, stato)

    async def _svuota(self, writer):
        async with asyncio.timeout(TEMPO_INVIO):
            await writer.drain()

    async def _file(self, writer, r):
        rel = unquote(r.percorso).lstrip("/") or "index.html"
        parts = rel.split("/")
        ok = rel in PUBBLICI or (
            len(parts) == 2 and parts[0] + "/" in CARTELLE_PUBBLICHE
            and parts[1].endswith(CARTELLE_PUBBLICHE[parts[0] + "/"]) and not parts[1].startswith(".")
        )
        if not ok or "\\" in rel:
            return await self._rispondi(writer, r, 404)
        try:
            f = open(os.path.join(ROOT, *parts), "rb")
        except (OSError, ValueError):
            return await self._rispondi(writer, r, 404)
        with f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                return await self._rispondi(writer, r, 404)
            tipo = TIPI.get(os.path.splitext(rel)[1].lower()) or mimetypes.guess_type(rel)[0] or "application/octet-stream"
            if rel == "index.html" and (risultato := parametri_risultato(r.query)):
                pagina = pagina_risultato(f.read().decode("utf-8"), *risultato)
                if pagina is not None:
                    return await self._rispondi(writer, r, 200, [("Content-Type", tipo)], pagina.encode("utf-8"))
                log("index.html: meta tag Open Graph attesi non trovati, anteprima del risultato non applicata")
                f.seek(0)
            if non_modificato(r.h, st.st_mtime):
                writer.write(self._testa(r, 304, []))
                return await self._svuota(writer)
            writer.write(self._testa(r, 200, [("Content-Type", tipo), ("Content-Length", st.st_size),
                                              ("Last-Modified", formatdate(st.st_mtime, usegmt=True))]))
            resto = 0 if r.metodo == "HEAD" else st.st_size
            while resto:
                pezzo = f.read(min(65536, resto))
                if not pezzo:
                    raise ConnectionAbortedError("file accorciato durante l'invio")
                writer.write(pezzo)
                resto -= len(pezzo)
                await self._svuota(writer)
            await self._svuota(writer)

    async def _riepilogo(self, writer, r):
        q = parse_qs(r.query)
        codice, formato = q.get("stanza", [""])[0].upper(), q.get("formato", ["html"])[0]
        if formato not in ("html", "pdf"):
            return await self._rispondi(writer, r, 400)
        trovata = self.stanze.riepilogo(codice) if self.stanze else None
        if trovata is None:
            return await self._rispondi(writer, r, 404)
        if not self.riepiloghi.prendi():
            return await self._rispondi(writer, r, 429, [("Retry-After", "2")])
        try:
            from roska import riepilogo
            if formato == "pdf":
                corpo, tipo = riepilogo.pdf(*trovata), "application/pdf"
            else:
                corpo, tipo = riepilogo.html(*trovata).encode("utf-8"), TIPI[".html"]
        except Exception:
            log(f"riepilogo della stanza {codice} non riuscito:\n" + traceback.format_exc())
            return await self._rispondi(writer, r, 500)
        await self._rispondi(writer, r, 200, [
            ("Content-Type", tipo), ("Cache-Control", "no-store"),
            ("Content-Disposition", f'attachment; filename="roska-{codice}.{formato}"')], corpo)

    # ---- WebSocket

    async def _websocket(self, reader, writer, r):
        r.tieni = False
        h = r.h
        try:
            chiave = h.get("sec-websocket-key", "")
            chiave_valida = len(base64.b64decode(chiave, validate=True)) == 16
        except (binascii.Error, ValueError):
            chiave_valida = False
        if (r.metodo != "GET" or h.get("upgrade", "").lower() != "websocket"
                or "upgrade" not in _elenco(h.get("connection", "")) or not chiave_valida):
            return await self._rispondi(writer, r, 400)
        if h.get("sec-websocket-version") != "13":
            return await self._rispondi(writer, r, 426, [("Sec-WebSocket-Version", "13")])
        if not origine_ammessa(h):
            return await self._rispondi(writer, r, 403)
        if self.stanze is None or len(self.clienti) >= MAX_WS:
            return await self._rispondi(writer, r, 503)
        if self.per_ip.get(r.ip, 0) >= MAX_WS_PER_IP:
            return await self._rispondi(writer, r, 429)
        accetta = base64.b64encode(hashlib.sha1((chiave + GUID_WS).encode()).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {accetta}\r\n\r\n").encode())
        log(f'{r.ip} "{r.riga}" 101')
        c = Cliente(writer, r.ip)
        self.clienti.add(c)
        self.per_ip[r.ip] = self.per_ip.get(r.ip, 0) + 1
        self.stanze.connetti(c, r.ip)
        try:
            await self._messaggi(reader, c)
        finally:
            self.clienti.discard(c)
            self.per_ip[r.ip] -= 1
            if not self.per_ip[r.ip]:
                del self.per_ip[r.ip]
            await self.coda.put((c, None))  # l'uscita passa dalla coda, dopo gli ultimi messaggi del client

    async def _messaggi(self, reader, c):
        while True:
            try:
                opcode, dati = await leggi_frame(reader)
            except ChiusuraWS as e:
                log(f"{c.ip} websocket chiuso: frame non accettato ({e.codice})")
                return self._invia(c, CHIUSURA, struct.pack("!H", e.codice))
            c.vivo = True
            if opcode == CHIUSURA:
                return self._invia(c, CHIUSURA, dati[:2])
            if not c.secchio.prendi():
                log(f"{c.ip} websocket chiuso: troppi messaggi")
                return self._invia(c, CHIUSURA, struct.pack("!H", 1008))
            if opcode == PING_WS:
                self._invia(c, PONG_WS, dati)
            elif opcode == TESTO:
                try:
                    msg = json.loads(dati.decode("utf-8"))
                except UnicodeDecodeError:
                    return self._invia(c, CHIUSURA, struct.pack("!H", 1007))
                except (ValueError, RecursionError):
                    msg = None
                if not isinstance(msg, dict):
                    self._manda([(c, {"t": "errore", "msg": "Messaggio non valido."})])
                    continue
                await self.coda.put((c, msg))  # con la coda piena aspetta: il client rallenta

    async def lavora(self):
        """Applica i messaggi dei client, uno per giro del loop.

        Una mossa costa qualche millisecondo. Tra una mossa e l'altra il loop serve le richieste HTTP:
        Lentà risponde anche quando Ros'ka è al limite.
        """
        while True:
            c, msg = await self.coda.get()
            try:
                uscite = self.stanze.disconnetti(c) if msg is None else self.stanze.ricevi(c, msg)
            except Exception:
                # Il contenuto del messaggio non va nel log: può avere il token.
                log("errore non previsto in una stanza:\n" + traceback.format_exc())
                uscite = [(c, {"t": "errore", "msg": "Errore interno del server."})]
            self._manda(uscite)
            await asyncio.sleep(0)

    def _invia(self, c, opcode, dati):
        trasporto = c.writer.transport
        if trasporto.is_closing():
            return
        if trasporto.get_write_buffer_size() > CODA_INVIO:
            log(f"{c.ip} websocket chiuso: client lento, coda di invio piena")
            trasporto.abort()  # si chiude invece di accumulare
            return
        c.writer.write(frame(opcode, dati))

    def _manda(self, uscite):
        for c, msg in uscite:
            self._invia(c, TESTO, json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def _ping(self):
        """Chiude i WebSocket che non hanno mandato niente dall'ultimo ping, e manda un ping agli altri."""
        for c in list(self.clienti):
            if not c.vivo:
                log(f"{c.ip} websocket chiuso: nessuna risposta al ping")
                c.writer.transport.abort()
            else:
                c.vivo = False
                self._invia(c, PING_WS, b"")

    async def orologio(self):
        secondi = 0
        while True:
            await asyncio.sleep(1)
            secondi += 1
            try:
                if self.stanze:
                    self._manda(self.stanze.tic())
                if secondi % PING == 0:
                    self._ping()
            except Exception:
                log("errore non previsto nell'orologio:\n" + traceback.format_exc())


async def avvia():
    try:
        stanze = Stanze(PARTITE, max_stanze=MAX_STANZE, max_per_origine=MAX_STANZE_PER_IP, log=log)
        log(f"Ros'ka: {stanze.carica()} stanze ricaricate da {PARTITE}")
    except Exception:  # qualsiasi guasto di Ros'ka (motore, dati, cartella) non deve fermare Lentà
        stanze = None
        log("Ros'ka non disponibile: /ws risponde 503, Lentà funziona\n" + traceback.format_exc())
    server = Server(stanze)
    try:
        ascolto = await asyncio.start_server(server.servi, HOST, PORT, limit=MAX_TESTA, backlog=512)
    except OSError as e:
        sys.exit(f"Porta {PORT} non disponibile ({e}). Il server e' forse gia' avviato.")
    print(f"Picchio Flung attivo: http://{HOST}:{PORT}/  (cartella {ROOT})", flush=True)
    async with ascolto:
        await asyncio.gather(ascolto.serve_forever(), server.orologio(), server.lavora())


def main():
    try:
        asyncio.run(avvia())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
