// Genera dati/roska.js: confini, rotte di mare, fiumi, zone, bonus e obiettivi di Ros'ka.
// I confini vengono dai tracciati di dati/mappa.js + dati/comuni-extra.js. Uso: node strumenti/roska-dati.mjs
import fs from 'node:fs';

// Zone: ogni comune della mappa sta in una sola zona. Il bonus va a chi possiede la zona intera.
const ZONE={
  vibrata:{nome:'Val Vibrata',bonus:6,comuni:['Alba Adriatica','Ancarano','Civitella del Tronto','Colonnella','Controguerra','Corropoli','Martinsicuro','Nereto',"Sant'Egidio alla Vibrata","Sant'Omero",'Torano Nuovo','Tortoreto']},
  laga:{nome:'Laga e Sibillini',bonus:7,comuni:['Valle Castellana','Acquasanta Terme','Arquata del Tronto','Montegallo','Montemonaco','Montefortino','Amandola','Comunanza','Roccafluvione','Palmiano','Smerillo','Montefalcone Appennino']},
  tronto:{nome:'Valle del Tronto',bonus:7,comuni:['Ascoli Piceno','Folignano','Maltignano','Venarotta','Appignano del Tronto','Castel di Lama','Castorano','Colli del Tronto','Spinetoli','Monsampolo del Tronto']},
  riviera:{nome:'Riviera delle Palme',bonus:4,comuni:['San Benedetto del Tronto','Monteprandone','Acquaviva Picena','Grottammare','Cupra Marittima','Massignano','Ripatransone']},
  colline:{nome:'Colline picene',bonus:7,comuni:['Offida','Castignano','Cossignano','Montalto delle Marche','Montedinove','Rotella','Force','Carassai',"Montefiore dell'Aso"]},
  valdaso:{nome:'Bassa Valdaso',bonus:6,comuni:['Campofilone','Pedaso','Altidona','Lapedona','Moresco','Monterubbiano','Petritoli','Monte Vidon Combatte','Monte Giberto','Ponzano di Fermo']},
  media:{nome:'Media valle',bonus:6,comuni:['Ortezzano','Monte Rinaldo','Montelparo','Santa Vittoria in Matenano','Monsampietro Morico','Monteleone di Fermo','Montottone','Servigliano','Belmonte Piceno','Grottazzolina']},
  fermo:{nome:'Fermo e costa nord',bonus:5,comuni:['Fermo','Porto San Giorgio',"Porto Sant'Elpidio","Sant'Elpidio a Mare",'Monte Urano','Montegranaro','Torre San Patrizio','Monte San Pietrangeli','Rapagnano','Magliano di Tenna']},
  tenna:{nome:'Alto Tenna',bonus:3,comuni:['Montegiorgio',"Francavilla d'Ete",'Massa Fermana','Montappone','Monte Vidon Corrado','Falerone']},
  oltre:{nome:'Oltre i Sibillini',bonus:6,comuni:['Accumoli','Amatrice','Cittareale','Norcia','Cascia','Preci','Castelsantangelo sul Nera','Visso','Ussita','Bolognola','Sarnano']},
};
// Rotte di mare: valgono come un confine. I due capi sono comuni sul mare non confinanti.
const MARE=[['Tortoreto','San Benedetto del Tronto'],['San Benedetto del Tronto','Porto San Giorgio'],['Cupra Marittima',"Porto Sant'Elpidio"]];
// Fiumi, dalla sorgente alla foce: comuni toccati secondo OpenStreetMap (tratti di almeno 0,4 km).
const FIUMI={
  tronto:{nome:'Tronto',bonus:5,comuni:['Amatrice','Accumoli','Arquata del Tronto','Acquasanta Terme','Ascoli Piceno','Maltignano',"Sant'Egidio alla Vibrata",'Ancarano','Colli del Tronto','Spinetoli','Controguerra','Monsampolo del Tronto','Monteprandone','Colonnella','Martinsicuro','San Benedetto del Tronto']},
  aso:{nome:'Aso',bonus:6,comuni:['Montemonaco','Montefortino','Comunanza','Montefalcone Appennino','Force','Santa Vittoria in Matenano','Montelparo','Montedinove','Montalto delle Marche','Monte Rinaldo','Ortezzano','Monte Vidon Combatte','Carassai','Petritoli','Monterubbiano',"Montefiore dell'Aso",'Moresco','Lapedona','Campofilone','Altidona','Pedaso']},
  castellano:{nome:'Castellano',bonus:1,comuni:['Valle Castellana','Acquasanta Terme','Ascoli Piceno']},
};
const COSTA=['Martinsicuro','Alba Adriatica','Tortoreto','San Benedetto del Tronto','Grottammare','Cupra Marittima','Massignano','Campofilone','Pedaso','Altidona','Fermo','Porto San Giorgio',"Porto Sant'Elpidio"];
// Armate iniziali per numero di giocatori.
const DOTAZIONE={2:100,3:80,4:70,5:60,6:45,7:40,8:35};
// Comuni da conquistare oltre a quelli di partenza (97 / giocatori), se l'obiettivo non dice `piu`.
const PIU=12;
const PROV={'044':'AP','109':'FM','067':'TE','043':'MC','054':'PG','057':'RI'};
// Obiettivi segreti. I nomi di comuni e zone diventano codici nel file generato.
// `{n}` nel testo è la soglia. `n` vale con tanti giocatori. Con pochi giocatori ognuno parte con molti comuni:
// la soglia diventa comuni di partenza + `piu`, se supera `n` (campo `n_per` del file generato).
// CONFINE_AP_TE = comuni AP e TE che confinano con l'altra provincia (calcolati).
const OBIETTIVI=[
  {id:'n50',tipo:'numero',n:50,min_armate:1,piu:20,testo:'Conquista {n} comuni.'},
  {id:'n36x2',tipo:'numero',n:34,min_armate:2,piu:8,testo:'Conquista {n} comuni e tienili con almeno 2 armate ciascuno.'},
  {id:'z-vibrata-fermo',tipo:'zone',zone:['vibrata','fermo'],altre:1},
  {id:'z-laga-riviera',tipo:'zone',zone:['laga','riviera'],altre:1},
  {id:'z-tronto-media-tenna',tipo:'zone',zone:['tronto','media','tenna'],altre:0},
  {id:'z-colline-valdaso-tenna',tipo:'zone',zone:['colline','valdaso','tenna'],altre:0},
  {id:'z-vibrata-tronto-riviera',tipo:'zone',zone:['vibrata','tronto','riviera'],altre:0},
  {id:'z-oltre-laga',tipo:'zone',zone:['oltre','laga'],altre:1},
  {id:'z-fermo-valdaso-riviera',tipo:'zone',zone:['fermo','valdaso','riviera'],altre:0},
  {id:'z-oltre-colline-media',tipo:'zone',zone:['oltre','colline','media'],altre:0},
  {id:'z-vibrata-laga-tenna',tipo:'zone',zone:['vibrata','laga','tenna'],altre:0},
  {id:'z-tronto-colline-fermo',tipo:'zone',zone:['tronto','colline','fermo'],altre:0},
  {id:'z-tre',tipo:'zone',zone:[],altre:3,testo:'Conquista per intero tre zone a tua scelta.'},
  {id:'mare',tipo:'comuni',comuni:COSTA,n:30,testo:'Conquista tutti i 13 comuni sul mare e almeno {n} comuni in totale.'},
  {id:'mare-norcia',tipo:'catena',da:COSTA,a:['Norcia'],n:32,piu:18,testo:'Unisci il mare a Norcia con una catena continua di comuni tuoi e conquista almeno {n} comuni in totale.'},
  {id:'capitali',tipo:'comuni',comuni:['Ascoli Piceno','Fermo','Norcia'],n:30,piu:10,testo:'Conquista Ascoli Piceno, Fermo e Norcia e almeno {n} comuni in totale.'},
  {id:'tronto',tipo:'comuni',comuni:FIUMI.tronto.comuni,n:30,testo:'Conquista tutti i comuni del Tronto, da Amatrice alla foce, e almeno {n} comuni in totale.'},
  {id:'aso',tipo:'comuni',comuni:FIUMI.aso.comuni,n:30,testo:"Conquista tutti i comuni dell'Aso, da Montemonaco a Pedaso, e almeno {n} comuni in totale."},
  {id:'province',tipo:'province',per:{AP:8,FM:8,TE:8,MC:1,PG:1,RI:1},n:36,piu:14,testo:'Conquista almeno 8 comuni in ognuna delle province di Ascoli Piceno, Fermo e Teramo, almeno 1 in ognuna delle province di Macerata, Perugia e Rieti, e almeno {n} comuni in totale.'},
  {id:'confine',tipo:'comuni',comuni:'CONFINE_AP_TE',n:26,piu:8,testo:'Conquista tutti i comuni lungo il confine tra le province di Ascoli Piceno e Teramo e almeno {n} comuni in totale.'},
];

const leggi=f=>fs.readFileSync(new URL('../dati/'+f,import.meta.url),'utf8');
const MAP=JSON.parse(leggi('mappa.js').trim().replace(/^const MAP=/,'').replace(/;$/,''));
new Function('MAP',leggi('comuni-extra.js'))(MAP);
const idDi=Object.fromEntries(MAP.ap.map(c=>[c.nome,c.id]));
const id=n=>{ if(!(n in idDi)) throw new Error(`"${n}": comune non presente nella mappa`); return idDi[n]; };

// Due comuni confinano se i loro tracciati hanno almeno 2 vertici in comune (tolleranza 0,5 unità SVG).
const TOL=.5,P=MAP.ap.map(c=>[...c.d.matchAll(/(-?[\d.]+),(-?[\d.]+)/g)].map(m=>[+m[1],+m[2]]));
const confini=[],vicini=Object.fromEntries(MAP.ap.map(c=>[c.id,new Set()]));
for(let i=0;i<P.length;i++) for(let j=i+1;j<P.length;j++){
  const a=MAP.ap[i].bb,b=MAP.ap[j].bb;
  if(a[0]>b[2]+TOL||b[0]>a[2]+TOL||a[1]>b[3]+TOL||b[1]>a[3]+TOL) continue;
  let n=0;
  for(const p of P[i]){ if(P[j].some(q=>Math.abs(p[0]-q[0])<=TOL&&Math.abs(p[1]-q[1])<=TOL)&&++n>=2) break; }
  if(n>=2){ confini.push([MAP.ap[i].id,MAP.ap[j].id]); vicini[MAP.ap[i].id].add(MAP.ap[j].id); vicini[MAP.ap[j].id].add(MAP.ap[i].id); }
}
const connesso=ids=>{ const S=new Set(ids),visti=new Set([ids[0]]),pila=[ids[0]];
  while(pila.length) for(const v of vicini[pila.pop()]) if(S.has(v)&&!visti.has(v)){ visti.add(v); pila.push(v); }
  return visti.size===S.size; };
if(!connesso(MAP.ap.map(c=>c.id))) throw new Error('la mappa non è connessa');

const comuni={},zone={};
for(const [z,{nome,bonus,comuni:l}] of Object.entries(ZONE)){
  zone[z]={nome,bonus,comuni:l.map(id)};
  if(!connesso(zone[z].comuni)) throw new Error(`zona ${z}: non è connessa`);
  for(const c of zone[z].comuni){ if(comuni[c]) throw new Error(`${c}: in due zone`); comuni[c]={zona:z}; }
}
for(const c of MAP.ap){
  if(!comuni[c.id]) throw new Error(`${c.nome}: senza zona`);
  const prov=PROV[c.id.slice(0,3)]; if(!prov) throw new Error(`${c.nome}: provincia sconosciuta`);
  comuni[c.id]={nome:c.nome,prov,zona:comuni[c.id].zona};
}
const costa=COSTA.map(id);
const mare=MARE.map(([a,b])=>{ const p=[id(a),id(b)];
  if(!costa.includes(p[0])||!costa.includes(p[1])) throw new Error(`rotta ${a} - ${b}: un capo non è sul mare`);
  if(vicini[p[0]].has(p[1])) throw new Error(`rotta ${a} - ${b}: i comuni confinano già`);
  return p; });
const fiumi={};
for(const [f,{nome,bonus,comuni:l}] of Object.entries(FIUMI)){
  fiumi[f]={nome,bonus,comuni:l.map(id)};
  if(!connesso(fiumi[f].comuni)) throw new Error(`fiume ${f}: i comuni non formano una catena continua`);
}
const confineApTe=MAP.ap.filter(c=>{ const p=c.id.slice(0,3),altro=p==='044'?'067':p==='067'?'044':null;
  return altro&&[...vicini[c.id]].some(v=>v.startsWith(altro)); }).map(c=>c.id);
const elenco=a=>a.length>1?a.slice(0,-1).join(', ')+' e '+a.at(-1):a[0];
const obiettivi=OBIETTIVI.map(o=>{ const r={...o};
  if(o.tipo==='zone'){ for(const z of o.zone) if(!zone[z]) throw new Error(`obiettivo ${o.id}: zona ${z} sconosciuta`);
    r.testo??=`Conquista per intero ${elenco(o.zone.map(z=>zone[z].nome))}`+(o.altre?`, più ${o.altre===1?"un'altra zona":o.altre+' altre zone'} a tua scelta.`:'.'); }
  if(o.comuni) r.comuni=o.comuni==='CONFINE_AP_TE'?confineApTe:o.comuni.map(id);
  if(o.da) r.da=o.da.map(id);
  if(o.a) r.a=o.a.map(id);
  if(!r.testo) throw new Error(`obiettivo ${o.id}: manca il testo`);
  if('n' in o){ if(!r.testo.includes('{n}')) throw new Error(`obiettivo ${o.id}: il testo non ha {n}`);
    delete r.piu; r.n_per={};
    for(const k of Object.keys(DOTAZIONE)){ const n=Math.ceil(MAP.ap.length/k)+(o.piu??PIU); if(n>o.n) r.n_per[k]=Math.min(n,MAP.ap.length); } }
  return r; });
if(new Set(obiettivi.map(o=>o.id)).size!==obiettivi.length) throw new Error('obiettivi: id doppi');

const dati={comuni,confini,mare,zone,fiumi,costa,dotazione:DOTAZIONE,obiettivi};
fs.writeFileSync(new URL('../dati/roska.js',import.meta.url),`// Generato da strumenti/roska-dati.mjs. Non modificare a mano.\nconst ROSKA=${JSON.stringify(dati)};\n`);
console.log(`${Object.keys(comuni).length} comuni, ${confini.length} confini, ${mare.length} rotte di mare, ${Object.keys(zone).length} zone, ${Object.keys(fiumi).length} fiumi, ${obiettivi.length} obiettivi → dati/roska.js`);
console.log('confine AP-TE:',confineApTe.map(c=>comuni[c].nome).join(', '));
for(const [z,v] of Object.entries(zone)){ const S=new Set(v.comuni);
  console.log(`${v.nome}: ${v.comuni.length} comuni, ${v.comuni.filter(c=>[...vicini[c]].some(x=>!S.has(x))).length} di confine, bonus ${v.bonus}`); }
