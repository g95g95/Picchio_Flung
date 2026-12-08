// Prova di carico e prova end-to-end di Ros'ka.
// Avvia server.py su una porta libera con una cartella partite temporanea, apre N stanze con M client
// finti che giocano mosse legali fino alla fine della partita usando solo il protocollo WebSocket, e
// stampa: partite finite, errori di protocollo, messaggi al secondo, memoria e CPU del processo server.
//
// Uso (dalla radice del repo, Node 24 e Python 3.12):
//   node strumenti/carico.mjs [--stanze 20] [--giocatori 4] [--ritmo 100] [--piazzamento auto|manuale]
//                             [--tempo-max 900] [--riavvio 0] [--python python]
//   --ritmo      millisecondi tra due mosse dello stesso client
//   --tempo-max  secondi dopo i quali la prova si ferma anche con partite non finite
//   --riavvio    dopo questi secondi ferma il server e lo riavvia sulla stessa cartella: i client si
//                riconnettono con lo stesso token e le partite riprendono (0 = nessun riavvio)
// La prova alza i limiti per indirizzo di server.py (tutti i client arrivano da 127.0.0.1).
// Lo script ferma il server alla fine, anche dopo un errore. Codice di uscita 0 solo se tutte le
// partite finiscono senza errori.
import { execFile, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { closeSync, mkdtempSync, openSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs, promisify } from "node:util";

const RADICE = join(dirname(fileURLToPath(import.meta.url)), "..");
const { values: opz } = parseArgs({ options: {
  stanze: { type: "string", default: "20" }, giocatori: { type: "string", default: "4" },
  ritmo: { type: "string", default: "100" }, piazzamento: { type: "string", default: "auto" },
  "tempo-max": { type: "string", default: "900" }, riavvio: { type: "string", default: "0" },
  python: { type: "string", default: "python" },
} });
const N = Number(opz.stanze), M = Number(opz.giocatori), RITMO = Number(opz.ritmo);
const TEMPO_MAX = Number(opz["tempo-max"]), RIAVVIO = Number(opz.riavvio);
if (!(N >= 1) || !(M >= 2 && M <= 8) || !(RITMO >= 0) || !["auto", "manuale"].includes(opz.piazzamento)) {
  console.error("Opzioni non valide: --stanze >= 1, --giocatori da 2 a 8, --ritmo >= 0, --piazzamento auto|manuale");
  process.exit(2);
}

const testo = readFileSync(join(RADICE, "dati", "roska.js"), "utf8");
const DATI = JSON.parse(testo.slice(testo.indexOf("{"), testo.lastIndexOf("}") + 1));
const VICINI = Object.fromEntries(Object.keys(DATI.comuni).map((c) => [c, []]));
for (const [a, b] of [...DATI.confini, ...DATI.mare]) { VICINI[a].push(b); VICINI[b].push(a); }

const esegui = promisify(execFile);
const pausa = (ms) => new Promise((r) => setTimeout(r, ms));
const conta = { mandati: 0, ricevuti: 0, mosse: 0, errori: 0, cadute: 0, finite: 0, riprese: 0 };
const campioni = new Map();   // testo dell'errore -> quante volte
let finito = false, riavviato = false, urlWs;

function errore(msg) {
  conta.errori++;
  campioni.set(msg, (campioni.get(msg) ?? 0) + 1);
}

// La mossa di un client finto: sempre legale, e aggressiva perché la partita finisca.
function scegli(v, id) {
  const io = v.giocatori.findIndex((g) => g.id === id);
  if (v.occupa) return { tipo: "occupa", n: v.occupa.max };
  const miei = Object.keys(v.comuni).filter((c) => v.comuni[c][0] === io);
  const nemici = (c) => VICINI[c].filter((x) => v.comuni[x][0] !== io);
  const fronte = miei.filter((c) => nemici(c).length);
  const forte = (fronte.length ? fronte : miei).reduce((a, b) => (v.comuni[b][1] > v.comuni[a][1] ? b : a));
  if (v.fase === "piazzamento") return { tipo: "piazza", comune: forte, n: v.da_piazzare };
  if (v.fase === "rinforzi") {
    if (v.io.tris.length) return { tipo: "tris", carte: v.io.tris[0].slice(0, 3) };
    if (v.da_piazzare > 0) return { tipo: "rinforza", comune: forte, n: v.da_piazzare };
  }
  let attacco = null;
  for (const da of fronte) {
    const armate = v.comuni[da][1];
    for (const a of nemici(da)) {
      const [chi, difesa] = v.comuni[a];
      if (armate < 2 || armate <= difesa) continue;
      if (v.giro <= 4 && v.giocatori[chi].comuni === 1) continue;   // eliminazione vietata nei primi giri
      if (!attacco || armate - difesa > attacco.margine) attacco = { da, a, armate, margine: armate - difesa };
    }
  }
  if (attacco) return { tipo: "attacca", da: attacco.da, a: attacco.a, dadi: Math.min(3, attacco.armate - 1) };
  for (const da of miei) {
    if (v.comuni[da][1] < 2 || nemici(da).length) continue;
    const a = VICINI[da].find((x) => v.comuni[x][0] === io && nemici(x).length);
    if (a) return { tipo: "sposta", da, a, n: v.comuni[da][1] - 1 };
  }
  return { tipo: "fine" };
}

class Stanza {
  constructor(k) {
    this.codice = null;
    this.iniziata = this.finita = this.fallita = false;
    this.giri = 0;
    this.bot = Array.from({ length: M }, (_, i) => new Bot(this, `Finto ${k + 1}.${i + 1}`, i === 0));
    if (k === 0) this.bot.push(new Bot(this, "Spettatore", false, true));
  }

  chiudi(fallita) {
    if (this.finita || this.fallita) return;
    if (fallita) this.fallita = true; else { this.finita = true; conta.finite++; }
    for (const b of this.bot) b.ws?.close();
  }
}

class Bot {
  constructor(stanza, nome, creatore, spettatore = false) {
    Object.assign(this, { stanza, nome, creatore, spettatore });
    this.token = randomBytes(16).toString("base64url");
    this.errori = 0;
  }

  manda(msg) {
    if (this.ws.readyState !== WebSocket.OPEN) return;
    this.ws.send(JSON.stringify(msg));
    conta.mandati++;
  }

  connetti() {
    const ws = this.ws = new WebSocket(urlWs);
    ws.addEventListener("open", () => {
      this.aperta = true;
      this.inVolo = false;
      this.manda({ t: "ciao", token: this.token, nome: this.nome });
    });
    ws.addEventListener("message", (e) => { conta.ricevuti++; this.ricevi(JSON.parse(e.data)); });
    ws.addEventListener("error", () => {});
    ws.addEventListener("close", () => {
      if (finito || this.stanza.finita || this.stanza.fallita) return;
      if (this.aperta) conta.cadute++;
      this.aperta = false;
      setTimeout(() => this.connetti(), 300);
    });
  }

  ricevi(m) {
    const st = this.stanza;
    if (m.t === "benvenuto") {
      this.id = m.id;
      if (st.codice) this.manda({ t: "entra", codice: st.codice });
      else this.manda({ t: "crea", opzioni: { nome: `Carico ${this.nome}`, pubblica: false, max: M,
                                               ritmo: "vivo", tempo: 120, piazzamento: opz.piazzamento } });
    } else if (m.t === "stanza") {
      this.stato(m);
    } else {
      errore(m.t === "errore" ? m.msg : `fuori: ${m.motivo}`);
      this.inVolo = false;
      if (++this.errori > 10) st.chiudi(true); else this.pensa();
    }
  }

  stato(m) {
    const st = this.stanza, s = m.stanza;
    if (!st.codice) {
      st.codice = s.codice;
      for (const b of st.bot) if (b !== this && !b.spettatore) b.connetti();
    }
    this.vista = m.partita;
    if (s.stato === "attesa") {
      if (this.creatore && s.creatore === this.id && s.giocatori.length === M && !this.avviato) {
        this.avviato = true;
        this.manda({ t: "avvia" });
      }
      return;
    }
    if (this.spettatore ? m.partita.io !== undefined : m.partita.io?.id !== this.id) {
      errore("la vista ricevuta non è quella del destinatario");
    }
    if (!st.iniziata) {
      st.iniziata = true;
      st.bot.find((b) => b.spettatore)?.connetti();
    }
    st.giri = m.partita.giro;
    if (s.stato === "finita") return st.chiudi(false);
    if (riavviato && !st.ripresa) { st.ripresa = true; conta.riprese++; }
    if (m.eventi.length) this.inVolo = false;
    this.pensa();
  }

  pensa() {
    if (this.timer || this.inVolo || this.spettatore) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      const v = this.vista;
      if (this.inVolo || !v || v.fase === "finita" || v.di_turno !== this.id) return;
      if (this.ws.readyState !== WebSocket.OPEN) return;
      this.inVolo = true;
      conta.mosse++;
      this.manda({ t: "mossa", azione: scegli(v, this.id) });
    }, RITMO);
  }
}

function portaLibera() {
  return new Promise((ok, no) => {
    const s = createServer();
    s.on("error", no);
    s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); });
  });
}

function avviaServer(porta, base) {
  const fd = openSync(join(base, "server.log"), "a");
  const figlio = spawn(opz.python, ["-I", "server.py"], {
    cwd: RADICE, stdio: ["ignore", fd, fd],
    env: { ...process.env, PYTHONUTF8: "1", PICCHIO_HOST: "127.0.0.1", PICCHIO_PORT: String(porta),
           PICCHIO_PARTITE: join(base, "partite"),
           PICCHIO_MAX_WS_PER_IP: "100000", PICCHIO_MAX_STANZE_PER_IP: "100000",
           PICCHIO_MAX_STANZE: String(Math.max(600, N)), PICCHIO_MAX_WS: String(Math.max(4000, N * M + 100)),
           PICCHIO_MAX_CONNESSIONI: String(Math.max(5000, N * M + 600)),
           ...(RITMO < 150 ? { PICCHIO_MSG_AL_SECONDO: "1000" } : {}) },
  });
  closeSync(fd);
  return figlio;
}

async function pronto(porta, figlio) {
  for (let k = 0; k < 100; k++) {
    if (figlio.exitCode !== null) throw new Error("server.py si è fermato all'avvio (vedi il log sotto)");
    try {
      if ((await fetch(`http://127.0.0.1:${porta}/healthz`)).ok) return;
    } catch { /* non ancora in ascolto */ }
    await pausa(100);
  }
  throw new Error("server.py non risponde su /healthz");
}

function ferma(figlio) {
  if (!figlio || figlio.exitCode !== null) return Promise.resolve();
  return new Promise((ok) => { figlio.once("exit", ok); figlio.kill(); });
}

// Memoria residente del processo, in MB; NaN se non si riesce a leggerla.
async function memoriaMB(pid) {
  try {
    if (process.platform === "win32") {
      const { stdout } = await esegui("tasklist", ["/FI", `PID eq ${pid}`, "/FO", "CSV", "/NH"]);
      return Number(stdout.trim().split('","').at(-1).replace(/\D/g, "") || NaN) / 1024;
    }
    return Number((await esegui("ps", ["-o", "rss=", "-p", String(pid)])).stdout.trim()) / 1024;
  } catch {
    return NaN;
  }
}

// Secondi di CPU usati dal processo dal suo avvio; NaN se non si riesce a leggerli.
async function cpuSecondi(pid) {
  try {
    const tempo = process.platform === "win32"
      ? (await esegui("tasklist", ["/V", "/FI", `PID eq ${pid}`, "/FO", "CSV", "/NH"])).stdout.trim().split('","')[7]
      : (await esegui("ps", ["-o", "time=", "-p", String(pid)])).stdout.trim();
    return tempo.split(":").reduce((s, x) => s * 60 + Number(x), 0);
  } catch {
    return NaN;
  }
}

const base = mkdtempSync(join(tmpdir(), "roska-carico-"));
let server, stanze = [], esito = 1, avviato = 0;
process.on("SIGINT", () => { server?.kill(); process.exit(130); });
try {
  const porta = await portaLibera();
  urlWs = `ws://127.0.0.1:${porta}/ws`;
  server = avviaServer(porta, base);
  avviato = Date.now();
  await pronto(porta, server);
  const memoria = { avvio: await memoriaMB(server.pid), picco: 0, fine: NaN };
  console.log(`Server sulla porta ${porta} (pid ${server.pid}). ${N} stanze da ${M} giocatori, ritmo ${RITMO} ms, ` +
              `piazzamento ${opz.piazzamento}.`);

  const inizio = Date.now();
  const secondi = () => (Date.now() - inizio) / 1000;
  stanze = Array.from({ length: N }, (_, k) => new Stanza(k));
  for (const st of stanze) { st.bot[0].connetti(); await pausa(5); }

  for (let giro = 1; conta.finite + stanze.filter((s) => s.fallita).length < N && secondi() < TEMPO_MAX; giro++) {
    await pausa(1000);
    if (giro % 2 === 0) memoria.picco = Math.max(memoria.picco, await memoriaMB(server.pid) || 0);
    if (giro % 10 === 0) {
      console.log(`  ${secondi().toFixed(0)} s: ${stanze.filter((s) => s.iniziata).length} partite iniziate, ` +
                  `${conta.finite} finite, ${conta.mosse} mosse, ${conta.errori} errori`);
    }
    if (RIAVVIO && !riavviato && secondi() >= RIAVVIO) {
      console.log(`  ${secondi().toFixed(0)} s: fermo il server e lo riavvio`);
      await ferma(server);
      riavviato = true;
      server = avviaServer(porta, base);
      avviato = Date.now();
      await pronto(porta, server);
    }
  }
  const durata = secondi();
  memoria.fine = await memoriaMB(server.pid);
  memoria.picco = Math.max(memoria.picco, memoria.fine || 0);
  const cpu = await cpuSecondi(server.pid), vita = (Date.now() - avviato) / 1000;
  finito = true;

  const giri = stanze.filter((s) => s.finita).map((s) => s.giri).sort((a, b) => a - b);
  const log = readFileSync(join(base, "server.log"), "utf8");
  const erroriServer = log.split("\n").filter((r) => /errore non previsto|non riuscito|Traceback/.test(r));
  console.log(`\nPartite finite: ${conta.finite} su ${N}` +
              (giri.length ? ` (giri: minimo ${giri[0]}, mediana ${giri[giri.length >> 1]}, massimo ${giri.at(-1)})` : ""));
  console.log(`Partite iniziate e non finite: ${stanze.filter((s) => s.iniziata && !s.finita).length}`);
  console.log(`Errori di protocollo ricevuti: ${conta.errori}`);
  for (const [msg, quanti] of campioni) console.log(`  ${quanti} x ${msg}`);
  console.log(`Connessioni cadute: ${conta.cadute}` +
              (RIAVVIO ? ` (con un riavvio del server); partite riprese dopo il riavvio: ${conta.riprese}` : ""));
  console.log(`Mosse: ${conta.mosse}. Messaggi mandati: ${conta.mandati}, ricevuti: ${conta.ricevuti}. ` +
              `${((conta.mandati + conta.ricevuti) / durata).toFixed(0)} messaggi al secondo in ${durata.toFixed(1)} s.`);
  console.log(`Memoria del server: ${memoria.avvio.toFixed(0)} MB all'avvio, ${memoria.picco.toFixed(0)} MB al picco, ` +
              `${memoria.fine.toFixed(0)} MB alla fine.`);
  console.log(`CPU del server: ${cpu.toFixed(0)} s in ${vita.toFixed(0)} s dal suo avvio ` +
              `(${(100 * cpu / vita).toFixed(0)}% di un core).`);
  const chiusi = new Map();
  for (const r of log.split("\n")) {
    const motivo = /websocket chiuso: (.*?)\r?$/.exec(r)?.[1];
    if (motivo) chiusi.set(motivo, (chiusi.get(motivo) ?? 0) + 1);
  }
  console.log(`WebSocket chiusi dal server: ${[...chiusi].map(([m, n]) => `${n} x ${m}`).join("; ") || "nessuno"}`);
  console.log(`Righe di errore nel log del server: ${erroriServer.length}`);
  for (const r of erroriServer.slice(0, 10)) console.log(`  ${r}`);
  if (erroriServer.length) console.log(log.split("\n").filter((r) => !/" \d{3}$/.test(r)).slice(-30).join("\n"));
  esito = conta.finite === N && !conta.errori && !erroriServer.length ? 0 : 1;
} catch (e) {
  console.error(`Prova interrotta: ${e.message}`);
  try { console.error(readFileSync(join(base, "server.log"), "utf8").split("\n").slice(-20).join("\n")); } catch { /* nessun log */ }
} finally {
  finito = true;
  for (const st of stanze) for (const b of st.bot) { clearTimeout(b.timer); b.ws?.close(); }
  await ferma(server);
  rmSync(base, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
process.exit(esito);
