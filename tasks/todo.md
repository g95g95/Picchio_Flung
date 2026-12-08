# Lentà — piano di lavoro

Stato di partenza: il prototipo è stato diviso senza altre modifiche in `index.html`, `font.css`, `dati/mappa.js` (`const MAP`), `dati/banca.js` (`const QS`). `index.html` carica anche `dati/comuni-extra.js`, che il Task B crea.

Regole comuni:
- JavaScript puro, nessuna dipendenza, nessun build. Stile del codice uguale a quello esistente (compatto, pochi commenti).
- Non fare commit.
- `dati/mappa.js` e `dati/banca.js` hanno righe da 85 KB e 26 KB: non leggerle intere con Read. Usa Grep o uno script Node.
- Verifica visiva possibile: server statico (`python -m http.server` nella radice del repo) + screenshot con
  `"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" --headless --disable-gpu --window-size=1200,900 --virtual-time-budget=6000 --screenshot=<file.png> <url>`,
  poi Read del PNG. Tieni script e screenshot fuori dal repo.

## Task A — Rinomina, fasce, percorso (solo `index.html`)

- [x] A1. Nome "Lentà" al posto di "Lontano": `<title>`, `<h1>` della home, testo di condivisione (`LENTÀ`), badge della schermata campo, prefisso di `localStorage` (`lenta:`). Sottotitolo della home: "Piceno, Fermano e Val Vibrata."
- [x] A2. Nomi delle fasce in `TIERS` e `MISS`, scritti esattamente così:
  indice 0 `ngenò`, indice 1 `Insolito` (provvisorio, l'utente non ha ancora dato il nome), indice 2 `oh...`, indice 3 `OH....`, indice 4 `Ess...`, errata `oh capo...`. I km non cambiano.
- [x] A3. Maiuscole e minuscole dei nomi di fascia devono restare come scritte: `oh...` e `OH....` devono essere distinguibili. Oggi `.stamp` ha `text-transform:uppercase` e la schermata campo usa `.toUpperCase()` sui nomi di fascia. Togli la trasformazione ovunque compare un nome di fascia.
- [x] A4. Nuovo percorso del viaggio. `STOPS`: Piazza del Popolo 0, San Francesco 1, Il Tronto 100, Lago di Pilato 400, Ghiacci del Vettore 500. Lo sprite si muove già in proporzione a km/500 lungo `JPATH`.
  Ridisegna `journeySVG()` e aggiorna `JLAB`, nello stesso stile a tratto del disegno attuale: in basso Piazza del Popolo e la chiesa di San Francesco (partenza), poi il fiume Tronto che il percorso attraversa al 20% della lunghezza, poi colline e monti senza etichetta, poi il Lago di Pilato all'80% con un chirocefalo disegnato accanto (piccolo crostaceo rosso corallo), e in cima i ghiacci del Vettore (arrivo). Ogni tappa ha un'etichetta vicino al punto del percorso che corrisponde alla sua soglia. Verifica il disegno con uno screenshot.
- [x] A5. Testi: `HOWTO` (nome del gioco, nomi delle fasce presi da `TIERS`, nuovo percorso, "60 in tutto: 33 della provincia di Ascoli, 14 del Fermano, 13 del Teramano"). Il resto del testo resta com'è. Souvenir: `lontano` → nome `Ess...`, descrizione "Trova una risposta Ess..."; `vettore` → nome "Al lago", descrizione "Arriva al Lago di Pilato (400 km)"; `perfetta` → descrizione "500 km: i ghiacci del Vettore".
- [x] A6. Le domande della banca dicono "Punta un comune": non toccarle.

## Task B — 14 comuni del Fermano sulla mappa

Crea `strumenti/aggiungi-comuni.mjs` (Node 24, usa `fetch`) e l'output `dati/comuni-extra.js`.

- [x] B1. Fonte dei confini: openpolis `geojson-italy`, per esempio
  `https://raw.githubusercontent.com/openpolis/geojson-italy/master/geojson/limits_P_109_municipalities.geojson` (FM; AP è `P_44`, TE è `P_67`). Verifica i nomi delle proprietà sul file reale.
- [x] B2. Ricava la proiezione usata dal prototipo. `MAP.ap` ha 46 comuni AP/TE con `id` (codice ISTAT a 6 cifre), `d` (path SVG), `bb` (`[minX,minY,maxX,maxY]`), `pin` (`[x,y]`). Confronta con le stesse geometrie openpolis e trova la trasformazione lon/lat → SVG (prova lineare in lon e lat, poi Mercatore se i residui non tornano). Lo script deve calcolare la trasformazione a ogni esecuzione e fermarsi con errore se il residuo massimo supera 1 unità SVG.
- [x] B3. Proietta i 14 comuni FM: Fermo, Pedaso, Porto San Giorgio, Monte San Pietrangeli, Magliano di Tenna, Montegranaro, Montegiorgio, Sant'Elpidio a Mare, Amandola, Montelparo, Santa Vittoria in Matenano, Smerillo, Montefalcone Appennino, Montefortino. La lista dei comuni è una costante in cima allo script. Errore se un nome non si trova.
- [x] B4. Coordinate arrotondate a 1 decimale, senza semplificazione ulteriore (i confini condivisi devono restare coincidenti). `bb` dal contorno. `pin` deve cadere dentro il poligono. Gestisci MultiPolygon.
- [x] B5. Output `dati/comuni-extra.js`, script classico che viene dopo `dati/mappa.js`:
  `MAP.ap.push({id,nome,d,bb,pin},…); MAP.apbb=[…];` con `apbb` = unione dei `bb` di tutti i 60 comuni. Stesso formato dei campi esistenti.
- [x] B6. Verifica: nessun `id` duplicato; tutte le coordinate dentro `0..MAP.W` × `0..MAP.H`; screenshot della home e della schermata "Impara i comuni" per controllare che i 14 comuni combacino con i vicini. La schermata "Impara" oggi va in errore al clic su un comune senza dati in `QS.comuni`: non correggerlo, lo fa il Task C.

## Task C — Lettura del foglio Google (dopo A e B)

- [x] C1. `config.js` con `const FOGLIO_URL='esempi/foglio-esempio.csv';`, caricato da `index.html` prima dello script del gioco. In produzione l'utente mette l'indirizzo gviz del foglio:
  `https://docs.google.com/spreadsheets/d/<ID>/gviz/tq?tqx=out:csv&headers=1&sheet=<scheda>` (verificato: risponde CSV con `Access-Control-Allow-Origin`, se il foglio è condiviso "chiunque abbia il link").
- [x] C2. Formato del foglio: riga di intestazione `data,n,domanda,Farflung,Elusive,Rare,Uncommon,Common` (colonne riconosciute per nome, senza distinzione maiuscole). Una riga per domanda, 5 righe per giorno. `data` in `AAAA-MM-GG` o `GG/MM/AAAA`; se è vuota vale la data della riga sopra. Ogni cella di fascia contiene comuni separati da virgola nel formato `Nome (AP)`.
- [x] C3. `esempi/foglio-esempio.csv`: le 5 domande di `esempi/spedizione-esempio.txt` con data 2026-11-19.
- [x] C4. Parser CSV con campi tra virgolette. Conversione `Nome (SIGLA)` → codice ISTAT con i nomi di `MAP.ap` (prefisso `044` = AP, `109` = FM, `067` = TE), tollerante su maiuscole, spazi e tipo di apostrofo.
- [x] C5. Un giorno è valido se ha 5 domande, ognuna con testo e almeno un comune riconosciuto. Ogni problema (nome non riconosciuto, comune in due fasce della stessa domanda, giorno incompleto) finisce in una lista di errori e in `console.warn`. Aprendo la pagina con `?verifica` la lista compare in un modal.
- [x] C6. Le domande del foglio hanno id stabile `AAAA-MM-GG/n`, vengono aggiunte a `QBY`, hanno risposte `{t}` senza `e` e senza `note`. La scheda risposta e la schermata campo non mostrano il paragrafo di spiegazione o la nota quando mancano.
- [x] C7. `startDaily(i)` aspetta il caricamento del foglio (timeout 4 s). Se il giorno `dateOf(i)` è valido nel foglio usa quelle 5 domande, altrimenti la rotazione della banca interna. Il salvataggio `day:<i>` include `qs`, e una partita iniziata riprende con le sue `qs`.
- [x] C8. Le 33 domande della banca interna valgono solo per i 46 comuni di `QS.comuni`. Quando la domanda viene dalla banca, gli altri comuni non sono selezionabili e hanno un aspetto spento. Con una domanda del foglio tutti i comuni sono selezionabili.
- [x] C9. "Impara i comuni": un comune senza dati in `QS.comuni` mostra solo il nome.
- [x] C10. Aggiorna `CLAUDE.md`: stato attuale, formato del foglio, file del progetto, decisioni aperte risolte.

## Task E — Dominio nuovo e anteprima del risultato nel link condiviso

Contesto: il sito è `https://lendane.tttai.it`. Il vecchio `lenta.tttai.it` non risolve più, quindi oggi il link condiviso e `og:image` sono rotti. L'utente vuole che il link incollato in chat mostri un'immagine del percorso (da Piazza del Popolo ai ghiacci del Vettore) con il punto raggiunto.

- [x] E1. Dominio: `SITO` e i meta `og:url`, `og:image` in `index.html` passano a `https://lendane.tttai.it`.
- [x] E2. Link condiviso: `shareText()` finisce con `${SITO}/?km=<km>` e, in modalità quotidiana, `&n=<numero spedizione>`. Il gioco ignora questi parametri all'apertura.
- [x] E3. Immagini: `strumenti/anteprime-risultato.mjs` (Node 24, nessuna dipendenza, Edge headless via CDP) genera `anteprime/<km>.jpg`, 1200x630, per ogni km multiplo di 5 da 0 a 500 (101 file). L'immagine mostra il disegno del percorso con lo sprite alla posizione dei km, il numero di km, il nome della tappa e il nome "LENTÀ". Il disegno deve venire dal codice del gioco (`journeySVG`, `journeySet`, `stopFor`), non da una copia: lo script apre il gioco da un server locale e costruisce l'immagine dentro la pagina.
- [x] E4. `server.py`: per `/` e `/index.html` con `km` valido (intero, multiplo di 5, 0..500) e `n` facoltativo (intero 1..99999) risponde con `index.html` in cui `og:image` punta a `anteprime/<km>.jpg`, e `og:image:type`, dimensioni, `og:title`, `og:url`, `og:image:alt` sono coerenti. Parametri assenti o non validi: pagina invariata. Il dominio resta scritto solo in `index.html`. La cartella `anteprime/` serve solo file `.jpg`.
- [x] E5. `CLAUDE.md`: sezioni "Pubblicazione" e "Condivisione", elenco dei file, decisione "solo frontend" (il server ora sceglie i meta tag dell'anteprima).

## Task R — Ros'ka: gioco di conquista a turni in rete

Stato: approvato dall'utente il 2026-12-08 ed eseguito sul branch `roska`. Resta solo R7.11 (verifica sul server vero).

Vincolo di contenuto: Ros'ka è un gioco originale. Usa le meccaniche del genere (dadi, rinforzi, carte, obiettivi segreti). Non usa il nome, il planisfero, i disegni, i testi delle carte del gioco in commercio.

### R0. Decisioni

Prese dall'utente (2026-12-08):

- Nome: "Ros'ka".
- Mappa: gli 86 comuni più 11 comuni del cratere del sisma 2016. I comuni nuovi valgono anche per Lentà.
- Zone: le 9 della bozza, più una per i comuni nuovi.
- Rotte di mare: sì. Rotte di fiume: sì (Tronto, Aso, Castellano).
- Ritmo: si sceglie per ogni stanza (dal vivo o a turni lenti).
- Il gioco si organizza per stanze.

Non confermate dall'utente. Il codice usa la proposta indicata; ogni scelta è una costante facile da cambiare:

- [ ] R0.1 Numero minimo di giocatori. La risposta "minimo 7" non è chiara. Il codice usa 2.
- [ ] R0.2 Massimo 8 giocatori (proposta: sì, scelta per stanza, predefinito 6).
- [ ] R0.3 Lista degli 11 comuni nuovi (R2) e nome della decima zona (proposta: "Oltre i Sibillini").
- [ ] R0.4 Regola dei fiumi (R3) e liste dei comuni di ogni fiume.
- [ ] R0.5 Le 3 rotte di mare (R3).
- [ ] R0.6 Obiettivi: 20 carte, senza "elimina un giocatore" (R4). Regola aggiunta dopo le simulazioni: la vittoria per obiettivo vale dal giro 3.
- [ ] R0.7 Test: scritti 3 test (R7.9). Dire se ne servono altri.

### R1. Regole di base

Fonte: regolamento ufficiale Editrice Giochi / Spin Master, letto il 2026-12-08.

- Territori distribuiti a caso, uno alla volta. Un'armata su ogni territorio. Poi 3 armate per giro fino alla fine della dotazione.
- Turno in 3 fasi: rinforzi, combattimenti (facoltativi), spostamento strategico (facoltativo).
- Rinforzi: territori / 3, per difetto. Nessun minimo. Più i bonus delle zone e dei fiumi posseduti per intero.
- Tris: 3 cannoni 4, 3 fanti 6, 3 cavalieri 8, uno per tipo 10, jolly + 2 uguali 12. Più 2 armate per ogni carta del tris con un territorio posseduto.
- Carte: una per comune (97), divise tra i tre simboli, più 4 jolly (il regolamento ne ha 2 su 42).
- Attacco: massimo 3 dadi, mai da un territorio con 1 armata. Difesa: massimo 3 dadi. Confronto dal dado più alto. Parità: vince la difesa.
- Conquista: entrano almeno le armate dell'ultimo lancio, al massimo tutte meno una.
- Una carta a fine turno se il giocatore ha conquistato almeno un territorio.
- Spostamento: uno solo per turno, tra due territori propri collegati (confine, rotta di mare, fiume), almeno 1 armata resta. Chiude il turno.
- Eliminazione: chi elimina prende le carte. Non prima della fine del quarto turno.
- Vittoria: il primo che raggiunge il proprio obiettivo segreto.

Adattamento a 97 comuni e fino a 8 giocatori (bozza, da tarare con partite di prova):

| Giocatori | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|
| Regolamento (42 territori) | - | 35 | 30 | 25 | 20 | - | - |
| Ros'ka (97 comuni) | 100 | 80 | 70 | 60 | 45 | 40 | 35 |
| Comuni a testa | 48 | 32 | 24 | 19 | 16 | 13 | 12 |

Scelte per il gioco in rete (non sono nel regolamento):

- Il server tira i dadi. Il difensore usa sempre il massimo dei dadi.
- Un giocatore assente perde il turno a tempo scaduto. Dopo 3 turni persi di seguito diventa neutrale: i suoi comuni restano difesi e non attaccano.
- Servono 8 colori distinguibili anche senza colore (segno o motivo diverso).

### R2. Mappa: 97 comuni, 10 zone

- Confini calcolati dai dati openpolis: 253 confini tra i 97 comuni, grafo connesso.
- I comuni nuovi entrano tutti nel riquadro 1600x1409 (verificato con la proiezione di `strumenti/aggiungi-comuni.mjs`, scala 9,95 unità SVG per km).
- Comuni nuovi (11). Tutti nel cratere secondo Wikipedia, non verificato sul testo del decreto 189/2016:
  Accumoli (RI), Amatrice (RI), Cittareale (RI), Norcia (PG), Cascia (PG), Preci (PG), Castelsantangelo sul Nera (MC), Visso (MC), Ussita (MC), Bolognola (MC), Sarnano (MC).
- Altri candidati confinanti e nel cratere, se l'utente preferisce: Rocca Santa Maria (TE), Cortino (TE), Campotosto (AQ), Montereale (AQ), Gualdo (MC), Campli (TE), Torricella Sicura (TE).
- Decima zona: gli 11 comuni nuovi. È connessa. Confina solo con "Laga e Sibillini" (Arquata del Tronto, Valle Castellana, Montemonaco, Montefortino, Amandola).

| Zona | Comuni | Comuni di confine | Bonus (bozza) |
|---|---|---|---|
| Val Vibrata | 12 | 6 | 6 |
| Laga e Sibillini | 12 | da ricalcolare | 7 |
| Valle del Tronto | 10 | 10 | 7 |
| Riviera delle Palme | 7 | 5 | 4 |
| Colline picene | 9 | 9 | 7 |
| Bassa Valdaso | 10 | 9 | 6 |
| Media valle | 10 | 8 | 6 |
| Fermo e costa nord | 10 | 4 | 5 |
| Alto Tenna | 6 | 4 | 3 |
| Oltre i Sibillini (nome da confermare) | 11 | 7 | 6 |

- Val Vibrata: Alba Adriatica, Ancarano, Civitella del Tronto, Colonnella, Controguerra, Corropoli, Martinsicuro, Nereto, Sant'Egidio alla Vibrata, Sant'Omero, Torano Nuovo, Tortoreto.
- Laga e Sibillini: Valle Castellana, Acquasanta Terme, Arquata del Tronto, Montegallo, Montemonaco, Montefortino, Amandola, Comunanza, Roccafluvione, Palmiano, Smerillo, Montefalcone Appennino.
- Valle del Tronto: Ascoli Piceno, Folignano, Maltignano, Venarotta, Appignano del Tronto, Castel di Lama, Castorano, Colli del Tronto, Spinetoli, Monsampolo del Tronto.
- Riviera delle Palme: San Benedetto del Tronto, Monteprandone, Acquaviva Picena, Grottammare, Cupra Marittima, Massignano, Ripatransone.
- Colline picene: Offida, Castignano, Cossignano, Montalto delle Marche, Montedinove, Rotella, Force, Carassai, Montefiore dell'Aso.
- Bassa Valdaso: Campofilone, Pedaso, Altidona, Lapedona, Moresco, Monterubbiano, Petritoli, Monte Vidon Combatte, Monte Giberto, Ponzano di Fermo.
- Media valle: Ortezzano, Monte Rinaldo, Montelparo, Santa Vittoria in Matenano, Monsampietro Morico, Monteleone di Fermo, Montottone, Servigliano, Belmonte Piceno, Grottazzolina.
- Fermo e costa nord: Fermo, Porto San Giorgio, Porto Sant'Elpidio, Sant'Elpidio a Mare, Monte Urano, Montegranaro, Torre San Patrizio, Monte San Pietrangeli, Rapagnano, Magliano di Tenna.
- Alto Tenna: Montegiorgio, Francavilla d'Ete, Massa Fermana, Montappone, Monte Vidon Corrado, Falerone.
- Oltre i Sibillini: gli 11 comuni nuovi.

### R3. Rotte di mare e di fiume

Rotte di mare (bozza): valgono come un confine, per attacco e spostamento.

- Tortoreto ↔ San Benedetto del Tronto.
- San Benedetto del Tronto ↔ Porto San Giorgio.
- Cupra Marittima ↔ Porto Sant'Elpidio.

Fiumi. Comuni toccati secondo OpenStreetMap, dalla sorgente alla foce (tra parentesi i tratti sotto 1 km: l'utente decide se contano):

- Tronto (16 nel gioco, senza Roccafluvione): Amatrice, Accumoli, Arquata del Tronto, Acquasanta Terme, (Roccafluvione), Ascoli Piceno, Maltignano, Sant'Egidio alla Vibrata, Ancarano, (Colli del Tronto), Spinetoli, Controguerra, (Monsampolo del Tronto), Monteprandone, Colonnella, Martinsicuro, San Benedetto del Tronto. Castel di Lama e Castorano non risultano toccati: da confermare.
- Aso (21 nel gioco, senza Rotella): Montemonaco, Montefortino, Comunanza, Montefalcone Appennino, Force, Santa Vittoria in Matenano, (Rotella), Montelparo, (Montedinove), Montalto delle Marche, (Monte Rinaldo), Ortezzano, Monte Vidon Combatte, Carassai, Petritoli, Monterubbiano, Montefiore dell'Aso, Moresco, (Lapedona), Campofilone, Altidona, Pedaso.
- Castellano (3): Valle Castellana, Acquasanta Terme, Ascoli Piceno. I tre comuni confinano già tra loro.

Regola proposta:

- Navigazione: nello spostamento strategico le armate vanno tra due comuni propri dello stesso fiume, anche lontani, se una catena di comuni propri dello stesso fiume li collega. Il fiume non cambia gli attacchi.
- Bonus di fiume: chi possiede tutti i comuni di un fiume riceve armate in più a ogni turno. Bozza: Tronto 5, Aso 6, Castellano 1.
- Per il Castellano vale solo il bonus: la navigazione non aggiunge niente a tre comuni già confinanti.

### R4. Obiettivi (bozza: 20 carte per 8 giocatori)

- 2 a numero: 50 comuni; 34 comuni con almeno 2 armate ciascuno. Con pochi giocatori la soglia sale (comuni di partenza più un margine).
- 11 a zone: 10 combinazioni di 2 o 3 zone più "tre zone a scelta".
- 7 locali: tutti i comuni sul mare; catena continua dal mare a Norcia; Ascoli Piceno, Fermo e Norcia; tutto il Tronto; tutto l'Aso; comuni in tutte le province; confine tra le province di Ascoli Piceno e Teramo. Ognuno con un numero minimo di comuni.
- Non previsti: "elimina il giocatore di colore X" (R0.6).
- Gli obiettivi sono dati, non codice: un elenco con tipo e parametri nel file dei dati.
- Soglie e testi sono costanti in `strumenti/roska-dati.mjs`. Bilanciamento misurato con 210 partite tra giocatori automatici: ogni obiettivo vince dal 5% al 37% delle volte. Da rivedere con l'utente dopo partite vere.

### R5. Stanze

- Una stanza ha un codice breve e un link: `https://lendane.tttai.it/roska.html?stanza=<codice>`.
- Chi crea la stanza sceglie: visibilità (privata con link, o pubblica in elenco), numero massimo di giocatori, ritmo, regole facoltative.
- Ritmo dal vivo: tempo per turno (60, 90 o 120 secondi). Ritmo lento: 24 ore per turno.
- Stati: attesa, in corso, finita. In attesa i giocatori scelgono nome e colore. Il creatore avvia la partita e può togliere un giocatore.
- Se il creatore esce, il ruolo passa al giocatore successivo.
- Niente account. Il browser tiene un codice casuale per rientrare nella stessa stanza con lo stesso posto.
- Scadenze: stanza in attesa senza connessioni 30 minuti; partita dal vivo ferma 24 ore; partita lenta ferma 7 giorni; partita finita 1 ora.
- Ritmo lento, limite della prima versione: nessuna notifica. Il giocatore riapre il link per vedere se tocca a lui.
- Fuori dalla prima versione: chat libera, spettatori, giocatori automatici.

### R6. Architettura (cambia la decisione "il gioco è solo frontend")

- Un solo processo, stessa porta 8795, stesso comando `python -I server.py`. `servizio/servizio.json` non cambia: dopo il pull `RIAVVIA.bat` basta, senza installazioni.
- Solo libreria standard di Python 3.12. Nessun `pip install`.
- `server.py` passa da un thread per richiesta ad `asyncio`. Serve gli stessi file, `/healthz`, l'anteprima del risultato, e in più il WebSocket `/ws`.
- Con `-I` Python non aggiunge la cartella dello script a `sys.path`: `server.py` la aggiunge da solo prima di importare il motore.
- Il server è l'arbitro: tiene lo stato, tira i dadi, controlla ogni mossa, manda l'obiettivo segreto solo al suo giocatore.
- Le stanze si salvano in `logs/partite/`, un file per stanza (l'account del servizio scrive solo in `logs/`). Una partita sopravvive al riavvio che ogni push su `main` provoca.
- Limiti per proteggere la RAM: numero massimo di connessioni e di stanze, messaggi piccoli, frequenza massima per connessione, chiusura delle connessioni ferme, scadenze di R5.
- Ping ogni 30 secondi per tenere aperto il WebSocket nel tunnel.
- Capacità: nessun numero misurato. La prova di carico R7.7 fissa i limiti.
- Sviluppo su un branch. Il merge su `main` pubblica.

### R7. Lavori (dopo l'approvazione)

Fase 1, pubblicabile da sola: comuni nuovi in Lentà.

- [x] R7.1 `strumenti/aggiungi-comuni.mjs`: province MC (043), RI (057), PG (054) e gli 11 comuni. Rigenera `dati/comuni-extra.js`. Controlla che i 97 nomi siano tutti diversi. Difficoltà 3.
- [x] R7.2 `index.html`: sigle MC, RI, PG nel lettore del foglio; numeri di `HOWTO`; screenshot della mappa su telefono (il riquadro dei comuni si allarga del 31% e i comuni diventano più piccoli). `CLAUDE.md`: numeri e province. Difficoltà 4.

Fase 2: Ros'ka.

- [x] R7.3 `strumenti/roska-dati.mjs` → `dati/roska.js` generato: confini, rotte di mare, fiumi, zone, bonus, obiettivi. Le liste scritte a mano stanno in cima allo script. Lo script si ferma se una zona non è connessa o un nome non esiste. Difficoltà 4.
- [x] R7.4 Motore di gioco in Python, puro, senza rete: preparazione, rinforzi, tris, combattimento, conquista, spostamento con fiumi, eliminazione, giocatore neutrale, controllo degli obiettivi. Difficoltà 8.
- [x] R7.5 `server.py` su `asyncio`: file statici, anteprima, WebSocket, stanze, tempi dei turni, salvataggio, limiti. I test esistenti passano senza modifiche. Difficoltà 8.
- [x] R7.6 `roska.html`: elenco e creazione delle stanze, sala d'attesa, mappa con armate e rotte, fasi del turno, carte, obiettivo, registro delle mosse, riconnessione. Uso su telefono. Difficoltà 9.
- [x] R7.7 `strumenti/carico.mjs`: prova di carico con molti client finti; misura RAM e CPU del server; fissa i limiti di R6. Difficoltà 4.
- [x] R7.8 Link a Ros'ka dalla home di Lentà. `roska.html` in `PUBBLICI`. Difficoltà 2.
- [x] R7.9 Test (massimo 3 senza altra conferma): esito di un lancio di dadi; rinforzi con zone, fiumi e tris; lo stato mandato a un giocatore non contiene l'obiettivo degli altri.
- [x] R7.10 `CLAUDE.md`: decisione "solo frontend", sezione Ros'ka, file del progetto.
- [ ] R7.11 Verifica sul server vero: WebSocket attraverso il tunnel cloudflared, scrittura in `logs/partite/`, riavvio con partita in corso.
