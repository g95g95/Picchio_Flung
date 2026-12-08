"""Riepilogo di una partita di Ros'ka: pagina HTML autonoma e PDF scritto a mano.

I due formati mostrano gli stessi dati, calcolati una volta in `_raccogli`.
A partita in corso il riepilogo non contiene segreti: niente obiettivi, niente carte, niente progresso.
"""
import json
import math
import re
import unicodedata
import zlib
from datetime import datetime
from functools import lru_cache
from html import escape as _esc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Colori dei giocatori, indice 0..7: rosso, blu, verde, giallo, viola, arancio, turchese, magenta.
# Ogni indice ha anche un segno (FORME): cerchio, quadrato, triangolo, rombo, triangolo rovesciato, croce, stella, esagono.
# Il segno distingue i giocatori anche in bianco e nero e per chi non distingue i colori. roska.html usa gli stessi valori.
COLORI = ['#c62828', '#1f5fa8', '#2e7d32', '#e8a400', '#7b3fa1', '#ef6c00', '#00939f', '#d81b78']

INK, INK2, RED, NAVY = '#2a1f17', '#5b4a3a', '#b8322a', '#22344a'
PAPER, PAPER2, LINEA = '#f4ead0', '#efe2c2', '#c9b88f'
SEA, BGLAND, BGLINE = '#a8c2c9', '#d9d3b6', '#9a917a'

FASI = {'piazzamento': 'piazzamento iniziale', 'rinforzi': 'rinforzi', 'attacco': 'attacchi'}


def _punti_forma(k):
    """Poligono del segno k in coordinate unitarie, y verso il basso."""
    if k == 0:
        return [(math.cos(a * math.pi / 12), math.sin(a * math.pi / 12)) for a in range(24)]
    if k == 1:
        return [(-.85, -.85), (.85, -.85), (.85, .85), (-.85, .85)]
    if k == 2:
        return [(0, -1.05), (1, .8), (-1, .8)]
    if k == 3:
        return [(0, -1.1), (1, 0), (0, 1.1), (-1, 0)]
    if k == 4:
        return [(0, 1.05), (1, -.8), (-1, -.8)]
    if k == 5:
        a, b = .34, 1
        return [(-a, -b), (a, -b), (a, -a), (b, -a), (b, a), (a, a), (a, b), (-a, b), (-a, a), (-b, a), (-b, -a), (-a, -a)]
    if k == 6:
        return [((1 if j % 2 == 0 else .45) * math.sin(j * math.pi / 5), -(1 if j % 2 == 0 else .45) * math.cos(j * math.pi / 5))
                for j in range(10)]
    return [(math.cos(a * math.pi / 3 + math.pi / 6), math.sin(a * math.pi / 3 + math.pi / 6)) for a in range(6)]


FORME = [_punti_forma(k) for k in range(8)]


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _mescola(c, verso, t):
    """Colore c spostato di t (0..1) verso il colore `verso`."""
    a, b = _rgb(c), _rgb(verso)
    return '#' + ''.join(f'{round((x + (y - x) * t) * 255):02x}' for x, y in zip(a, b))


def _num(x, dec=0):
    s = f'{x:.{dec}f}'.replace('.', ',')
    if s.startswith('-'):
        s = '0' + s[2:] if s.strip('-0,') == '' else '−' + s[1:]
    return s


def _segnato(x, dec=1):
    s = _num(x, dec)
    return s if s.startswith('−') or s.strip('0,') == '' else '+' + s


# ---------------------------------------------------------------- mappa

def _anelli(d):
    """Path SVG fatto solo di M, L, Z → lista di anelli di coppie (x, y) come stringhe."""
    return [re.findall(r'(-?[\d.]+),(-?[\d.]+)', parte) for parte in d.split('M') if parte]


def _bbox(anelli):
    xs = [float(x) for a in anelli for x, _ in a]
    ys = [float(y) for a in anelli for _, y in a]
    return min(xs), min(ys), max(xs), max(ys)


def _pdf_path(anelli):
    return ' '.join(' '.join([f'{a[0][0]} {a[0][1]} m'] + [f'{x} {y} l' for x, y in a[1:]] + ['h']) for a in anelli)


@lru_cache(maxsize=1)
def _mappa():
    """Path dei 97 comuni e dello sfondo da dati/mappa.js e dati/comuni-extra.js. Letto una volta sola."""
    t = (ROOT / 'dati' / 'mappa.js').read_text(encoding='utf-8')
    m = json.loads(t[t.index('{'):t.rindex('}') + 1])
    e = (ROOT / 'dati' / 'comuni-extra.js').read_text(encoding='utf-8')
    r = re.search(r'MAP\.ap\.push\((.*)\);\s*MAP\.apbb=(\[[^\]]*\])', e, re.S)
    bb = json.loads(r.group(2))
    pad = 14
    box = (bb[0] - pad, bb[1] - pad, bb[2] + pad, bb[3] + pad)
    comuni = {}
    for c in m['ap'] + json.loads('[' + r.group(1) + ']'):
        comuni[c['id']] = {'d': c['d'], 'pin': c['pin'], 'pdf': _pdf_path(_anelli(c['d']))}
    sfondo = []
    for b in m['bg']:
        an = _anelli(b['d'])
        x0, y0, x1, y1 = _bbox(an)
        if x1 > box[0] and x0 < box[2] and y1 > box[1] and y0 < box[3]:
            sfondo.append({'d': b['d'], 'pdf': _pdf_path(an)})
    return {'comuni': comuni, 'box': box, 'sfondo': sfondo}


# ---------------------------------------------------------------- dati comuni ai due formati

def _opzioni(op):
    out = []
    if op.get('ritmo') == 'lento':
        out.append('turni lenti, 24 ore per turno')
    elif op.get('ritmo') == 'vivo':
        out.append(f"dal vivo, {op.get('tempo', '?')} secondi per turno")
    if op.get('piazzamento') == 'manuale':
        out.append('piazzamento iniziale a turno')
    elif op.get('piazzamento') == 'auto':
        out.append('piazzamento iniziale automatico')
    if op.get('max'):
        out.append(f"fino a {op['max']} giocatori")
    if 'pubblica' in op:
        out.append('stanza pubblica' if op['pubblica'] else 'stanza privata')
    return out


# Controlli di direzione del testo: in un nome girerebbero anche il testo che segue.
_BIDI = re.compile('[\u200e\u200f\u202a-\u202e\u2066-\u2069]')


def _quota(rec, gid):
    """Quota di comuni e armate (0..100) in un record di storia, con i pesi dell'indice di forza."""
    tc = sum(rec['comuni'].values()) or 1
    ta = sum(rec['armate'].values()) or 1
    return 100 * (.4 * rec['comuni'].get(gid, 0) / tc + .3 * rec['armate'].get(gid, 0) / ta) / .7


def _raccogli(stanza, partita):
    adesso = datetime.now()
    op = stanza.get('opzioni') or {}
    R = {
        'codice': str(stanza.get('codice') or ''),
        'nome': _BIDI.sub('', str(stanza.get('nome') or op.get('nome') or '')),
        'generato': adesso.strftime('%d/%m/%Y %H:%M'),
        'generato_pdf': adesso.strftime('D:%Y%m%d%H%M%S'),
        'creata': datetime.fromtimestamp(stanza['creata']).strftime('%d/%m/%Y %H:%M') if stanza.get('creata') else '',
        'opzioni': _opzioni(op),
        'partita': partita is not None,
    }
    if partita is None:
        R['stato'] = 'La partita non è ancora cominciata.'
        return R

    v = partita.vista(None)
    dati = partita.dati
    finita = v['fase'] == 'finita'
    R['finita'] = finita
    tot_comuni = len(dati['comuni'])
    G = []
    for i, g in enumerate(v['giocatori']):
        st = partita.stat.get(g['id'], {})
        G.append({
            'i': i, 'id': g['id'], 'nome': _BIDI.sub('', str(g['nome'])), 'colore': g['colore'], 'hex': COLORI[g['colore']],
            'eliminato': g['eliminato'], 'neutrale': g['neutrale'], 'attivo': not g['eliminato'] and not g['neutrale'],
            'comuni': g['comuni'], 'armate': g['armate'], 'carte': g['carte'], 'rinforzi': g['rinforzi_prossimi'],
            'st': {k: st.get(k, 0) for k in ('lanci', 'uccise', 'perse', 'attese_uccise', 'attese_perse', 'conquiste',
                                              'comuni_persi', 'tris', 'armate_tris', 'rinforzi', 'somma_dadi_att',
                                              'num_dadi_att', 'somma_dadi_dif', 'num_dadi_dif')},
        })
    per_id = {p['id']: p for p in G}

    # Zone e fiumi: chi ha quanti comuni, chi li tiene per intero, a chi ne mancano 1 o 2.
    gruppi = []
    for tipo, sezione in (('zona', dati['zone']), ('fiume', dati['fiumi'])):
        for z in sezione.values():
            conta = [0] * len(G)
            for cid in z['comuni']:
                if cid in v['comuni']:
                    conta[v['comuni'][cid][0]] += 1
            tot = len(z['comuni'])
            gruppi.append({
                'tipo': tipo, 'nome': z['nome'], 'bonus': z['bonus'], 'tot': tot, 'conta': conta,
                'padrone': next((i for i, c in enumerate(conta) if c == tot), None),
                'quasi': [(i, tot - c) for i, c in enumerate(conta) if c < tot <= c + 2 and G[i]['attivo']],
            })
    R['gruppi'] = gruppi

    for p in G:
        p['zone'] = [z for z in gruppi if z['tipo'] == 'zona' and z['padrone'] == p['i']]
        p['fiumi'] = [z for z in gruppi if z['tipo'] == 'fiume' and z['padrone'] == p['i']]
        p['quasi'] = [z for z in gruppi if z['tipo'] == 'zona' and any(i == p['i'] for i, _ in z['quasi'])]
        p['r_comuni'] = p['comuni'] // 3
        p['r_zone'] = sum(z['bonus'] for z in p['zone'])
        p['r_fiumi'] = sum(z['bonus'] for z in p['fiumi'])

    # Indice di forza: quote sul totale della mappa. I rinforzi contano solo per chi gioca ancora.
    tc = sum(p['comuni'] for p in G) or 1
    ta = sum(p['armate'] for p in G) or 1
    tr = sum(p['rinforzi'] for p in G if p['attivo']) or 1
    for p in G:
        r = p['rinforzi'] if p['attivo'] else 0
        p['forza'] = 100 * (.4 * p['comuni'] / tc + .3 * p['armate'] / ta + .3 * r / tr)

    vinc = (v.get('vincitore') or {}).get('id')
    gruppo = lambda p: 0 if p['attivo'] else (1 if p['neutrale'] else 2)
    classifica = sorted(G, key=lambda p: (p['id'] != vinc, gruppo(p), -p['forza'], -p['comuni'], p['i']))
    primo = classifica[0]
    for p in G:
        p['distacco'] = primo['forza'] - p['forza']

    # Tendenza: quota di comuni e armate adesso contro la fine di un giro passato (2 giri fa, o 1 se non c'è).
    storia = list(partita.storia)
    rif = None
    for indietro in (2, 1):
        prima = [r for r in storia if r['giro'] <= v['giro'] - indietro]
        if prima:
            rif = prima[-1]
            break
    adesso_rec = {'comuni': {p['id']: p['comuni'] for p in G}, 'armate': {p['id']: p['armate'] for p in G}}
    for p in G:
        p['tendenza'] = _quota(adesso_rec, p['id']) - _quota(rif, p['id']) if rif else None
    R['rif_giro'] = rif['giro'] if rif else None

    # Testi.
    nome_di = lambda gid: per_id[gid]['nome'] if gid in per_id else '?'
    turno = nome_di(v['di_turno'])
    if finita:
        R['stato'] = f"Finita al giro {v['giro']}. Ha vinto {nome_di(vinc)}." if vinc else f"Finita al giro {v['giro']}."
    elif v['fase'] == 'piazzamento':
        R['stato'] = f'In corso: piazzamento iniziale, tocca a {turno}.'
    else:
        R['stato'] = f"In corso: giro {v['giro']}, turno di {turno} ({FASI.get(v['fase'], v['fase'])})."

    if finita and vinc:
        R['frase'] = f"Ha vinto {nome_di(vinc)}, con {per_id[vinc]['comuni']} comuni su {tot_comuni} e {per_id[vinc]['armate']} armate."
    else:
        R['frase'] = (f"In vantaggio: {primo['nome']}, con {primo['comuni']} comuni su {tot_comuni}, {primo['armate']} armate "
                      f"e {primo['rinforzi']} rinforzi al prossimo turno.")
        secondi = [p for p in classifica[1:] if p['attivo']]
        if secondi:
            s = secondi[0]
            R['frase'] += f" Secondo posto: {s['nome']}, a {_num(s['distacco'], 1)} punti di forza."

    R['giocatori'] = G
    R['classifica'] = classifica
    R['tot_comuni'] = tot_comuni
    R['mappa'] = {cid: (a[0], a[1]) for cid, a in v['comuni'].items()}

    # Righe della tabella per giocatore, già come testo, colonne in ordine di classifica.
    def rapporto(p):
        return _num(p['st']['uccise'] / p['st']['perse'], 2) if p['st']['perse'] else '—'

    def media(somma, n):
        return _num(somma / n, 2) if n else '—'

    def fortuna(p):
        s = p['st']
        return _segnato((s['uccise'] - s['attese_uccise']) - (s['perse'] - s['attese_perse']))

    def nomi(zs):
        return ', '.join(z['nome'] for z in zs) or '—'

    def quasi(p):
        return ', '.join(f"{z['nome']} (−{m})" for z in p['quasi'] for i, m in z['quasi'] if i == p['i']) or '—'

    righe = [
        ('Territorio', [
            ('Comuni', lambda p: str(p['comuni'])),
            ('Armate', lambda p: str(p['armate'])),
            ('Armate per comune', lambda p: _num(p['armate'] / p['comuni'], 1) if p['comuni'] else '—'),
            ('Zone intere', lambda p: str(len(p['zone']))),
            ('Zone quasi complete', lambda p: str(len(p['quasi']))),
            ('Fiumi interi', lambda p: str(len(p['fiumi']))),
        ]),
        ('Rinforzi al prossimo turno', [
            ('Totale', lambda p: str(p['rinforzi']) if p['attivo'] else '—'),
            ('Dai comuni (comuni / 3)', lambda p: str(p['r_comuni']) if p['attivo'] else '—'),
            ('Dalle zone', lambda p: str(p['r_zone']) if p['attivo'] else '—'),
            ('Dai fiumi', lambda p: str(p['r_fiumi']) if p['attivo'] else '—'),
            ('Rinforzi ricevuti finora', lambda p: str(p['st']['rinforzi'])),
        ]),
        ('Combattimenti', [
            ('Conquiste', lambda p: str(p['st']['conquiste'])),
            ('Comuni persi', lambda p: str(p['st']['comuni_persi'])),
            ('Lanci in attacco', lambda p: str(p['st']['lanci'])),
            ('Armate uccise', lambda p: str(p['st']['uccise'])),
            ('Armate perse', lambda p: str(p['st']['perse'])),
            ('Uccise / perse', rapporto),
            ('Fortuna', fortuna),
            ('Media dadi in attacco', lambda p: media(p['st']['somma_dadi_att'], p['st']['num_dadi_att'])),
            ('Media dadi in difesa', lambda p: media(p['st']['somma_dadi_dif'], p['st']['num_dadi_dif'])),
        ]),
        ('Carte', [
            ('Carte in mano', lambda p: str(p['carte'])),
            ('Tris giocati', lambda p: str(p['st']['tris'])),
            ('Armate dai tris', lambda p: str(p['st']['armate_tris'])),
        ]),
    ]
    R['righe'] = [(gr, [(et, [f(p) for p in classifica]) for et, f in voci]) for gr, voci in righe]
    R['dettagli'] = [(p, nomi(p['zone']), quasi(p), nomi(p['fiumi'])) for p in classifica]

    # Serie per i grafici: un punto per ogni turno chiuso.
    R['serie'] = None
    if len(storia) >= 2:
        R['serie'] = {
            'giri': [r['giro'] for r in storia],
            'comuni': [(p['i'], [r['comuni'].get(p['id'], 0) for r in storia]) for p in G],
            'armate': [(p['i'], [r['armate'].get(p['id'], 0) for r in storia]) for p in G],
        }
    R['turni'] = len(storia)

    R['finale'] = None
    if finita:
        ob = v.get('obiettivi_finali') or {}
        R['finale'] = {
            'vincitore': per_id.get(vinc),
            'obiettivo': (v.get('vincitore') or {}).get('obiettivo') or '',
            'obiettivi': [(p, ob.get(p['id'], ''), max(0.0, min(1.0, float(partita.progresso(p['id']))))) for p in classifica],
            'momenti': _momenti(storia, G, per_id, v),
        }
    return R


def _momenti(storia, G, per_id, v):
    out = []
    nome = lambda gid: per_id[gid]['nome'] if gid in per_id else '?'
    if storia:
        out.append(f"La partita è durata {v['giro']} giri e {len(storia)} turni.")
        per_giro = {}
        for r in storia:
            per_giro[r['giro']] = per_giro.get(r['giro'], 0) + r['conquiste']
        g, n = max(per_giro.items(), key=lambda kv: (kv[1], -kv[0]))
        if n:
            out.append(f'Giro con più conquiste: il giro {g}, con {n} comuni conquistati.')
        r = max(storia, key=lambda r: r['conquiste'])
        if r['conquiste']:
            out.append(f"Turno con più conquiste: {nome(r['g'])} al giro {r['giro']}, con {r['conquiste']} comuni.")
        top = max(((r['comuni'].get(p['id'], 0), -k, p, r) for k, r in enumerate(storia) for p in G), key=lambda t: t[:2])
        out.append(f"Massima estensione: {top[2]['nome']} con {top[0]} comuni alla fine del giro {top[3]['giro']}.")
    # Eliminazioni: il record in cui i comuni di un giocatore scendono a 0 è quello del turno di chi l'ha eliminato.
    visti = set()
    prima = {p['id']: 1 for p in G}
    for r in storia:
        for p in G:
            n = r['comuni'].get(p['id'], 0)
            if prima[p['id']] > 0 and n == 0 and p['id'] not in visti:
                visti.add(p['id'])
                out.append(f"{p['nome']} eliminato da {nome(r['g'])} al giro {r['giro']}.")
            prima[p['id']] = n
    for p in G:
        if p['eliminato'] and p['id'] not in visti:
            out.append(f"{p['nome']} eliminato da {nome(v['di_turno'])} al giro {v['giro']}.")
    return out


def _passo(vmax):
    grezzo = vmax / 4
    e = 10 ** max(0, math.floor(math.log10(grezzo))) if grezzo > 0 else 1
    for m in (1, 2, 5, 10):
        if m * e >= grezzo:
            return int(m * e)
    return int(10 * e)


def _geo_grafico(valori, giri, w, h):
    """Geometria di un grafico a linee in coordinate locali (y verso il basso), uguale per SVG e PDF."""
    n = len(giri)
    vmax = max([max(vs) for _, vs in valori] + [1])
    passo = _passo(vmax)
    alto = passo * math.ceil(vmax / passo)
    sx, dx, su, giu = 34, 14, 8, 26
    aw, ah = w - sx - dx, h - su - giu
    X = lambda k: sx + aw * k / (n - 1)
    Y = lambda val: su + ah * (1 - val / alto)
    inizi = [(k, g) for k, g in enumerate(giri) if k == 0 or giri[k - 1] != g]
    ogni = max(1, math.ceil(len(inizi) / 8))
    return {
        'area': (sx, su, aw, ah),
        'griglia': [(Y(t), str(t)) for t in range(0, alto + 1, passo)],
        'tacche': [(X(k), str(g)) for j, (k, g) in enumerate(inizi) if j % ogni == 0],
        'linee': [(i, [(X(k), Y(val)) for k, val in enumerate(vs)]) for i, vs in valori],
    }


# ---------------------------------------------------------------- HTML

CSS = """
:root{--paper:#f4ead0;--paper2:#efe2c2;--ink:#2a1f17;--ink2:#5b4a3a;--red:#b8322a;--navy:#22344a;--line:#c9b88f}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#3a2c20;color:var(--ink);font:15px/1.45 "Segoe UI",system-ui,-apple-system,Roboto,"Helvetica Neue",Arial,sans-serif;overflow-wrap:anywhere}
.foglio{max-width:1000px;margin:0 auto;background:var(--paper);border:6px solid var(--ink);box-shadow:inset 0 0 0 2px var(--line);padding:22px 22px 30px}
.mono,h2,.sotto,th,.meta b{font-family:"Courier New",Courier,ui-monospace,monospace}
.testa{border-bottom:3px double var(--ink);padding-bottom:12px}
.marchio{font-family:"Rockwell Extra Bold","Arial Black","Segoe UI Black",Impact,sans-serif;font-weight:900;font-size:50px;letter-spacing:.06em;line-height:1;text-shadow:3px 3px 0 var(--red);margin:0}
.sotto{font-size:12px;letter-spacing:.24em;text-transform:uppercase;color:var(--red);font-weight:700;margin:6px 0 10px}
h1{font-size:24px;margin:0 0 4px;overflow-wrap:anywhere}
.meta{margin:2px 0;color:var(--ink2);font-size:13.5px}
.stato{margin:8px 0 2px;font-weight:700;font-size:16px}
.box{border:2px solid var(--ink);box-shadow:4px 4px 0 var(--ink);background:#fbf5e4;padding:12px 16px;margin:18px 0 6px;font-size:17px;font-weight:600}
.box.vince{background:var(--navy);color:#f4ead0;box-shadow:4px 4px 0 var(--red)}
.box small{display:block;font-weight:400;font-size:14px;margin-top:4px}
h2{font-size:14px;letter-spacing:.2em;text-transform:uppercase;color:var(--red);border-bottom:2px solid var(--ink);padding-bottom:4px;margin:30px 0 10px}
h3{font-size:14px;margin:14px 0 4px}
.spiega{font-size:12.5px;color:var(--ink2);margin:6px 0}
.scorri{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:5px 7px;border-bottom:1px solid var(--line);text-align:right;vertical-align:middle}
th{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2);font-weight:700;white-space:nowrap}
td{white-space:nowrap}
.t{text-align:left}
td.t{white-space:normal;min-width:7em}
tbody tr:nth-child(even) td{background:rgba(201,184,143,.18)}
.g{display:inline-flex;align-items:center;gap:6px;font-weight:600;overflow-wrap:anywhere}
.g svg{flex:none}
.fuori{color:var(--ink2);font-weight:400;font-size:12px}
.barra{height:12px;background:var(--paper2);border:1px solid var(--line);min-width:70px;width:100%}
.barra i{display:block;height:100%}
.su{color:#2e7d32}.giu{color:#b8322a}
.gruppo td{background:var(--paper2)!important;font-family:"Courier New",Courier,monospace;font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-size:12px;color:var(--red);text-align:left}
.gt th{vertical-align:bottom;white-space:normal;min-width:70px;max-width:9em;text-transform:none;letter-spacing:0;font-size:12.5px;color:var(--ink);font-family:inherit;text-align:center}
.gt th .g{flex-direction:column;gap:2px}
.gt th.t,.gt td.t{position:sticky;left:0;background:var(--paper);z-index:1;min-width:11em}
.gt tbody tr:nth-child(even) td.t{background:#ede0bf}
.mappa{border:2px solid var(--ink);background:#a8c2c9;line-height:0}
.mappa svg{width:100%;height:auto;display:block}
.attr{font-size:11px;color:var(--ink2);margin-top:4px}
.leg{display:flex;flex-wrap:wrap;gap:6px 16px;margin:8px 0;font-size:14px}
.graf{width:100%;height:auto;display:block;background:#fbf5e4;border:1px solid var(--line)}
.grafici{display:grid;gap:14px}
.grafici>div,.duo>div{min-width:0}
@media(min-width:760px){.grafici{grid-template-columns:1fr 1fr}.duo{display:grid;grid-template-columns:3fr 2fr;gap:18px;align-items:start}}
.distr{display:flex;height:14px;min-width:120px;border:1px solid var(--ink2);background:#fff}
.distr i{display:block;height:100%;border-right:1px solid rgba(0,0,0,.25)}
.distr i:last-child{border-right:0}
ul.momenti{padding-left:20px;margin:6px 0}
ul.momenti li{margin:3px 0}
.vuoto{padding:18px;border:1px dashed var(--ink2);color:var(--ink2);text-align:center;background:#fbf5e4}
footer{margin-top:28px;border-top:1px solid var(--line);padding-top:8px;font-size:12px;color:var(--ink2)}
@media(max-width:600px){body{font-size:14px}.foglio{padding:14px 10px 24px;border-width:3px}.marchio{font-size:38px}h1{font-size:20px}.box{font-size:15.5px}th,td{padding:4px 5px}}
@media print{body{background:#fff}.foglio{border:0;box-shadow:none;max-width:none;padding:0;background:#fff}
 *{-webkit-print-color-adjust:exact;print-color-adjust:exact}.blocco,tr{break-inside:avoid}h2{break-after:avoid}.scorri{overflow:visible}}
"""


def _svg_forma(k, cx, cy, r, colore, bordo=INK):
    sw = max(.12 * r, .6) if r > 2 else .16
    if k == 0:
        return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.2f}" fill="{colore}" stroke="{bordo}" stroke-width="{sw:.2f}"/>'
    pts = ' '.join(f'{cx + x * r:.2f},{cy + y * r:.2f}' for x, y in FORME[k])
    return f'<polygon points="{pts}" fill="{colore}" stroke="{bordo}" stroke-width="{sw:.2f}" stroke-linejoin="round"/>'


def _segno(k, px=14):
    return (f'<svg width="{px}" height="{px}" viewBox="-1.25 -1.25 2.5 2.5" aria-hidden="true">'
            f'{_svg_forma(k, 0, 0, 1, COLORI[k])}</svg>')


def _gioc(p, extra=True):
    nota = ''
    if extra and p['eliminato']:
        nota = ' <span class="fuori">eliminato</span>'
    elif extra and p['neutrale']:
        nota = ' <span class="fuori">neutrale</span>'
    return f'<span class="g">{_segno(p["colore"])}<span>{_esc(p["nome"])}{nota}</span></span>'


def _html_grafico(geo, w, h, titolo, G):
    s = [f'<svg class="graf" viewBox="0 0 {w} {h}" role="img" aria-label="{_esc(titolo)}">']
    sx, su, aw, ah = geo['area']
    for y, lab in geo['griglia']:
        s.append(f'<line x1="{sx}" x2="{sx + aw}" y1="{y:.1f}" y2="{y:.1f}" stroke="{LINEA}" stroke-width="1"/>'
                 f'<text x="{sx - 5}" y="{y + 4:.1f}" font-size="12" text-anchor="end" fill="{INK2}">{lab}</text>')
    for x, lab in geo['tacche']:
        s.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{su + ah}" y2="{su + ah + 4}" stroke="{INK2}"/>'
                 f'<text x="{x:.1f}" y="{su + ah + 16}" font-size="12" text-anchor="middle" fill="{INK2}">{lab}</text>')
    s.append(f'<text x="{sx + aw}" y="{h - 1}" font-size="11" text-anchor="end" fill="{INK2}">giro</text>')
    for i, pts in geo['linee']:
        p = G[i]
        s.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" fill="none" stroke="{p["hex"]}" '
                 f'stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    for i, pts in geo['linee']:
        x, y = pts[-1]
        s.append(_svg_forma(G[i]['colore'], x, y, 5, G[i]['hex']))
    s.append('</svg>')
    return ''.join(s)


def _html_mappa(R):
    M = _mappa()
    x0, y0, x1, y1 = M['box']
    G = R['giocatori']
    s = [f'<svg viewBox="{x0} {y0} {x1 - x0:.1f} {y1 - y0:.1f}" role="img" aria-label="Mappa dei comuni per proprietario">',
         f'<rect x="{x0}" y="{y0}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" fill="{SEA}"/>',
         f'<g fill="{BGLAND}" stroke="{BGLINE}" stroke-width=".8" stroke-dasharray="3 2">']
    s += [f'<path d="{b["d"]}"/>' for b in M['sfondo']]
    s.append(f'</g><g stroke="{INK}" stroke-width="1" stroke-linejoin="round">')
    for cid, c in M['comuni'].items():
        if cid in R['mappa']:
            p = G[R['mappa'][cid][0]]
            colore = p['hex'] if p['attivo'] else _mescola(p['hex'], '#ffffff', .55)
        else:
            colore = '#f0e1ba'
        s.append(f'<path d="{c["d"]}" fill="{colore}"/>')
    s.append(f'</g><g font-family="Arial,Helvetica,sans-serif" font-weight="700" font-size="13" text-anchor="middle" '
             f'fill="#fff" stroke="{INK}" stroke-width="3" paint-order="stroke" stroke-linejoin="round">')
    for cid, (_, armate) in R['mappa'].items():
        if cid in M['comuni']:
            px, py = M['comuni'][cid]['pin']
            s.append(f'<text x="{px}" y="{py + 4.5:.1f}">{armate}</text>')
    s.append('</g></svg>')
    return ''.join(s)


def _html_finale(R):
    F = R['finale']
    out = ['<section><h2>Fine della partita</h2>']
    out.append('<div class="scorri"><table><thead><tr><th class="t">Giocatore</th><th class="t">Obiettivo</th>'
               '<th>Progresso</th></tr></thead><tbody>')
    for p, testo, pr in F['obiettivi']:
        out.append(f'<tr><td class="t">{_gioc(p)}</td><td class="t" style="min-width:14em">{_esc(testo) or "—"}</td>'
                   f'<td><div class="barra" title="{round(pr * 100)}%"><i style="width:{pr * 100:.1f}%;background:{p["hex"]}"></i></div>'
                   f'{round(pr * 100)}%</td></tr>')
    out.append('</tbody></table></div>')
    out.append('<p class="spiega">Progresso: stima del motore di gioco di quanto ogni giocatore era vicino al suo obiettivo.</p>')
    if F['momenti']:
        out.append('<h3>Momenti chiave</h3><ul class="momenti">')
        out += [f'<li>{_esc(m)}</li>' for m in F['momenti']]
        out.append('</ul>')
    out.append('</section>')
    return ''.join(out)


def html(stanza, partita):
    """Pagina HTML autonoma del riepilogo: CSS e SVG in linea, nessuna risorsa esterna, nessun JavaScript."""
    R = _raccogli(stanza, partita)
    titolo = R['nome'] or f"Stanza {R['codice']}"
    o = ['<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width, initial-scale=1">',
         f"<title>Ros'ka — {_esc(titolo)} ({_esc(R['codice'])})</title>",
         f'<style>{CSS}</style></head><body><div class="foglio">',
         '<header class="testa"><p class="marchio">ROS&#39;KA</p><p class="sotto">Riepilogo della partita</p>',
         f'<h1>{_esc(titolo)}</h1>',
         f'<p class="meta">Stanza <b>{_esc(R["codice"])}</b>'
         + (f' · creata il {R["creata"]}' if R['creata'] else '') + f' · riepilogo del {R["generato"]}</p>']
    if R['opzioni']:
        o.append(f'<p class="meta">{_esc(" · ".join(R["opzioni"]))}</p>')
    o.append(f'<p class="stato">{_esc(R["stato"])}</p></header>')
    if not R['partita']:
        o.append('</div></body></html>')
        return ''.join(o)

    G = R['giocatori']
    F = R['finale']
    if F and F['vincitore']:
        o.append(f'<div class="box vince">{_esc(R["frase"])}<small>Obiettivo: {_esc(F["obiettivo"])}</small></div>')
    else:
        o.append(f'<div class="box">{_esc(R["frase"])}</div>')
    if F:
        o.append(_html_finale(R))

    # Classifica.
    fmax = max(p['forza'] for p in G) or 1
    o.append('<section><h2>Chi è in vantaggio</h2><div class="scorri"><table><thead><tr><th>#</th><th class="t">Giocatore</th>'
             '<th class="t">Forza</th><th></th><th>Distacco</th><th>Tendenza</th><th>Comuni</th><th>Armate</th><th>Rinforzi</th>'
             '</tr></thead><tbody>')
    for k, p in enumerate(R['classifica'], 1):
        if p['tendenza'] is None:
            tend = '—'
        else:
            cl = 'su' if p['tendenza'] >= .05 else ('giu' if p['tendenza'] <= -.05 else '')
            freccia = '▲ ' if cl == 'su' else ('▼ ' if cl == 'giu' else '')
            tend = f'<span class="{cl}">{freccia}{_segnato(p["tendenza"])}</span>'
        o.append(f'<tr><td>{k}</td><td class="t">{_gioc(p)}</td>'
                 f'<td class="t" style="min-width:80px;width:22%"><div class="barra"><i style="width:{p["forza"] / fmax * 100:.1f}%;background:{p["hex"]}"></i></div></td>'
                 f'<td><b>{_num(p["forza"], 1)}</b></td><td>{"—" if k == 1 else "−" + _num(p["distacco"], 1)}</td><td>{tend}</td>'
                 f'<td>{p["comuni"]}</td><td>{p["armate"]}</td><td>{p["rinforzi"] if p["attivo"] else "—"}</td></tr>')
    o.append('</tbody></table></div>')
    o.append('<p class="spiega">Forza = 40% quota dei comuni + 30% quota delle armate + 30% quota dei rinforzi del prossimo turno. '
             'La somma di tutti i giocatori fa 100. Neutrali ed eliminati stanno in fondo.</p>')
    if R['rif_giro']:
        o.append(f'<p class="spiega">Tendenza: variazione della quota di comuni e armate rispetto alla fine del giro {R["rif_giro"]}, in punti.</p>')
    o.append('</section>')

    # Mappa.
    o.append('<section class="blocco"><h2>Mappa</h2><div class="duo"><div><div class="mappa">' + _html_mappa(R) + '</div>'
             '<p class="attr">Confini © ISTAT / openpolis. Il numero su ogni comune sono le sue armate.</p></div><div><table><thead><tr>'
             '<th class="t">Giocatore</th><th>Comuni</th><th>Armate</th></tr></thead><tbody>')
    o += [f'<tr><td class="t">{_gioc(p)}</td><td>{p["comuni"]}</td><td>{p["armate"]}</td></tr>' for p in R['classifica']]
    o.append('</tbody></table><p class="spiega">Colori chiari: comuni di un giocatore neutrale.</p></div></div></section>')

    # Andamento.
    o.append('<section class="blocco"><h2>Andamento</h2>')
    if R['serie']:
        S = R['serie']
        o.append('<div class="leg">' + ''.join(_gioc(p, False) for p in G) + '</div><div class="grafici">')
        for chiave, tit in (('comuni', 'Comuni per giocatore'), ('armate', 'Armate per giocatore')):
            o.append(f'<div><h3>{tit}</h3>{_html_grafico(_geo_grafico(S[chiave], S["giri"], 520, 250), 520, 250, tit, G)}</div>')
        o.append('</div><p class="spiega">Un punto alla fine di ogni turno.</p>')
    else:
        o.append('<div class="vuoto">I grafici compaiono dopo i primi due turni giocati.</div>')
    o.append('</section>')

    # Tabella per giocatore.
    o.append('<section><h2>Giocatori</h2><div class="scorri"><table class="gt"><thead><tr><th class="t"></th>')
    o += [f'<th>{_gioc(p)}</th>' for p in R['classifica']]
    o.append('</tr></thead><tbody>')
    n = len(G)
    for gr, voci in R['righe']:
        o.append(f'<tr class="gruppo"><td colspan="{n + 1}">{_esc(gr)}</td></tr>')
        for et, valori in voci:
            o.append(f'<tr><td class="t">{_esc(et)}</td>' + ''.join(f'<td>{_esc(x)}</td>' for x in valori) + '</tr>')
    o.append('</tbody></table></div>')
    o.append('<p class="spiega">Fortuna = (armate uccise − uccise attese) − (armate perse − perse attese). '
             'Le attese vengono dalle probabilità esatte di ogni lancio. Sopra zero i dadi hanno dato più del previsto.</p>')
    o.append('<p class="spiega">Zone quasi complete: zone in cui mancano 1 o 2 comuni.</p>')
    o.append('<div class="scorri"><table><thead><tr><th class="t">Giocatore</th><th class="t">Zone intere</th>'
             '<th class="t">Zone quasi complete</th><th class="t">Fiumi interi</th></tr></thead><tbody>')
    o += [f'<tr><td class="t">{_gioc(p)}</td><td class="t">{_esc(z)}</td><td class="t">{_esc(q)}</td><td class="t">{_esc(f)}</td></tr>'
          for p, z, q, f in R['dettagli']]
    o.append('</tbody></table></div></section>')

    # Zone e fiumi.
    o.append('<section><h2>Zone e fiumi</h2><div class="scorri"><table><thead><tr><th class="t">Zona</th><th>Bonus</th>'
             '<th>Comuni</th><th class="t">Chi ne ha quanti</th><th class="t">Stato</th></tr></thead><tbody>')
    tipo = None
    for z in R['gruppi']:
        if z['tipo'] != tipo:
            tipo = z['tipo']
            o.append(f'<tr class="gruppo"><td colspan="5">{"Zone" if tipo == "zona" else "Fiumi"}</td></tr>')
        pezzi = ''.join(f'<i style="width:{c / z["tot"] * 100:.2f}%;background:{G[i]["hex"]}" title="{_esc(G[i]["nome"])}: {c}"></i>'
                        for i, c in enumerate(z['conta']) if c)
        dett = ', '.join(f'{G[i]["nome"]} {c}' for i, c in sorted(enumerate(z['conta']), key=lambda t: -t[1]) if c)
        o.append(f'<tr><td class="t"><b>{_esc(z["nome"])}</b></td><td>+{z["bonus"]}</td><td>{z["tot"]}</td>'
                 f'<td class="t" style="min-width:12em"><div class="distr">{pezzi}</div><span class="fuori">{_esc(dett)}</span></td>'
                 f'<td class="t">{_esc(_stato_gruppo(z, G))}</td></tr>')
    o.append('</tbody></table></div><p class="spiega">Bonus: armate in più a ogni turno per chi tiene tutti i comuni della zona o del fiume.</p></section>')

    o.append(f"<footer>Ros'ka · stanza {_esc(R['codice'])} · riepilogo del {R['generato']}. "
             'A partita in corso il riepilogo non mostra obiettivi e carte.</footer></div></body></html>')
    return ''.join(o)


def _stato_gruppo(z, G):
    if z['padrone'] is not None:
        return f"Tutta di {G[z['padrone']]['nome']}"
    if z['quasi']:
        return '; '.join(f"a {G[i]['nome']} manca{'no' if m > 1 else ''} {m}" for i, m in sorted(z['quasi'], key=lambda t: t[1]))
    return '—'


# ---------------------------------------------------------------- PDF

def _larghezze(ascii_, speciali):
    t = []
    for b in range(256):
        try:
            ch = bytes([b]).decode('cp1252')
        except UnicodeDecodeError:
            t.append(0)
            continue
        if b < 128:
            t.append(ascii_[b - 32] if 32 <= b < 127 else 0)
        elif ch in speciali:
            t.append(speciali[ch])
        else:
            base = unicodedata.normalize('NFKD', ch)[0]
            t.append(ascii_[ord(base) - 32] if 32 <= ord(base) < 127 else 556)
    return t


# Larghezze dei glifi (1/1000 di em) dalle metriche AFM standard, caratteri da 32 a 126.
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778,
    722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222,
    222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_HELVB = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778,
    722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278,
    278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
_SPEC = {'\u2019': 222, '\u2018': 222, '\u201c': 333, '\u201d': 333, '\u2013': 556, '\u2014': 1000, '\u2026': 1000,
         '\u00b7': 278, '\u2022': 350, '\u00ab': 556, '\u00bb': 556, '\u20ac': 556, '\u00b0': 400, '\u00d7': 584, '\u00a0': 278}
# Glifi senza lettera base da cui prendere la larghezza, e le i accentate (senza puntino, più larghe di i).
_SPEC.update({'\u0153': 944, '\u0152': 1000, '\u00e6': 889, '\u00c6': 1000, '\u00df': 611, '\u00f8': 611,
              '\u00d8': 778, '\u00a9': 737, '\u00ae': 737, '\u2122': 1000, '\u2030': 1000, '\u00bf': 611,
              '\u00bc': 834, '\u00bd': 834, '\u00be': 834, '\u00b1': 584, '\u00f7': 584, '\u201e': 333,
              '\u201a': 222, '\u02c6': 333, '\u2039': 333, '\u02dc': 333, '\u203a': 333, '\u00a1': 333,
              '\u00a8': 333, '\u00aa': 370, '\u00ac': 584, '\u00af': 333, '\u00b2': 333, '\u00b3': 333,
              '\u00b4': 333, '\u00b8': 333, '\u00b9': 333, '\u00ba': 365, '\u00d0': 722, '\u00de': 667,
              '\u00a6': 260, '\u00b6': 537, '\u00ec': 278, '\u00ed': 278, '\u00ee': 278, '\u00ef': 278})
_SPECB = dict(_SPEC, **{'\u201e': 500, '\u201a': 278, '\u2019': 278, '\u2018': 278, '\u201c': 500, '\u201d': 500,
                        '\u00a6': 280, '\u00b6': 556, '\u00b5': 611, '\u00f0': 611, '\u00fe': 611})
_LARG = {'F1': _larghezze(_HELV, _SPEC), 'F2': _larghezze(_HELVB, _SPECB), 'F3': [600] * 256, 'F4': _larghezze(_HELV, _SPEC)}
_FONT = {'F1': 'Helvetica', 'F2': 'Helvetica-Bold', 'F3': 'Courier-Bold', 'F4': 'Helvetica-Oblique'}
_SOSTITUTI = {'\u2212': '-', '\u2192': '->', '\u2190': '<-', '\u25b2': '+', '\u25bc': '-'}


def _cp(s):
    """Testo in byte cp1252 (WinAnsiEncoding). I caratteri che mancano diventano la lettera base o '?'."""
    out = bytearray()
    for ch in str(s):
        if ch in _SOSTITUTI:
            out += _SOSTITUTI[ch].encode('ascii')
            continue
        if ord(ch) < 32:
            out += b' '
            continue
        if unicodedata.category(ch) in ('Mn', 'Me', 'Cf'):
            continue
        try:
            out += ch.encode('cp1252')
            continue
        except UnicodeEncodeError:
            pass
        base = unicodedata.normalize('NFKD', ch).encode('cp1252', 'ignore')
        out += base if base else b'?'
    return bytes(out)


def _larg(b, font, size):
    t = _LARG[font]
    return sum(t[c] for c in b) * size / 1000


def _taglia(s, font, size, maxw):
    b = _cp(s)
    if _larg(b, font, size) <= maxw:
        return b
    while b and _larg(b + b'\x85', font, size) > maxw:
        b = b[:-1]
    return b.rstrip() + b'\x85'


def _a_capo(s, font, size, maxw):
    """Divide il testo in righe larghe al massimo maxw. Una parola troppo lunga viene tagliata."""
    righe, cur = [], b''
    for parola in _cp(s).split(b' '):
        prova = cur + b' ' + parola if cur else parola
        if _larg(prova, font, size) <= maxw:
            cur = prova
        else:
            if cur:
                righe.append(cur)
            cur = parola if _larg(parola, font, size) <= maxw else _taglia(parola.decode('cp1252'), font, size, maxw)
    if cur:
        righe.append(cur)
    return righe or [b'']


def _pdf_str(b):
    return b'(' + b.replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)') + b')'


class _Pdf:
    W, H, M = 595.28, 841.89, 40.0
    L = W - 2 * M
    FONDO = H - M - 14

    def __init__(self):
        self.pagine = []
        self.nuova()

    def nuova(self):
        self.op = []
        self.pagine.append(self.op)
        self.y = self.M

    def spazio(self, h):
        if self.y + h > self.FONDO:
            self.nuova()

    def o(self, s):
        self.op.append(s.encode('ascii') if isinstance(s, str) else s)

    @staticmethod
    def col(c, tratto=False):
        r, g, b = _rgb(c)
        return f'{r:.3f} {g:.3f} {b:.3f} {"RG" if tratto else "rg"}'

    def rett(self, x, y, w, h, riemp=None, bordo=None, lw=.6):
        s = ['q']
        if riemp:
            s.append(self.col(riemp))
        if bordo:
            s += [self.col(bordo, True), f'{lw:.2f} w']
        s.append(f'{x:.2f} {self.H - y - h:.2f} {w:.2f} {h:.2f} re {"B" if riemp and bordo else ("f" if riemp else "S")} Q')
        self.o(' '.join(s))

    def linea(self, punti, colore, lw=.6, tratt=None):
        s = ['q', self.col(colore, True), f'{lw:.2f} w 1 j 1 J', f'[{tratt}] 0 d' if tratt else '']
        s.append(f'{punti[0][0]:.2f} {self.H - punti[0][1]:.2f} m')
        s += [f'{x:.2f} {self.H - y:.2f} l' for x, y in punti[1:]]
        s.append('S Q')
        self.o(' '.join(s))

    def testo(self, x, y, s, size=9, font='F1', colore=INK, allinea='s', tc=0, contorno=None):
        b = s if isinstance(s, bytes) else _cp(s)
        w = _larg(b, font, size) + tc * max(0, len(b) - 1)
        if allinea == 'd':
            x -= w
        elif allinea == 'c':
            x -= w / 2
        pos = f'BT /{font} {size:.2f} Tf {tc:.2f} Tc {x:.2f} {self.H - y:.2f} Td '.encode('ascii')
        if contorno:
            self.o(b'q ' + self.col(contorno, True).encode('ascii') + b' 1.1 w 1 j 1 Tr ' + pos + _pdf_str(b) + b' Tj ET Q')
        self.o(self.col(colore).encode('ascii') + b' ' + pos + _pdf_str(b) + b' Tj ET')
        return w

    def forma(self, k, cx, cy, r, colore):
        pts = FORME[k]
        s = ['q', self.col(colore), self.col(INK, True), f'{max(.35, r * .14):.2f} w 1 j',
             f'{cx + pts[0][0] * r:.2f} {self.H - cy - pts[0][1] * r:.2f} m']
        s += [f'{cx + x * r:.2f} {self.H - cy - y * r:.2f} l' for x, y in pts[1:]]
        s.append('h B Q')
        self.o(' '.join(s))

    def chiudi(self, titolo, piede, data):
        n = len(self.pagine)
        for k, op in enumerate(self.pagine, 1):
            self.op = op
            y = self.H - self.M + 4
            self.linea([(self.M, y - 10), (self.W - self.M, y - 10)], LINEA, .6)
            self.testo(self.M, y, piede, 7.5, 'F1', INK2)
            self.testo(self.W - self.M, y, f'Pagina {k} di {n}', 7.5, 'F1', INK2, 'd')
        oggetti = []

        def nuovo(contenuto):
            oggetti.append(contenuto)
            return len(oggetti)

        nuovo(b'')  # 1: catalogo, scritto alla fine
        nuovo(b'')  # 2: albero delle pagine
        font = {f: nuovo(f'<< /Type /Font /Subtype /Type1 /BaseFont /{b} /Encoding /WinAnsiEncoding >>'.encode('ascii'))
                for f, b in _FONT.items()}
        risorse = ('<< /Font << ' + ' '.join(f'/{f} {k} 0 R' for f, k in font.items()) + ' >> >>').encode('ascii')
        titolo16 = ('<FEFF' + titolo.encode('utf-16-be').hex().upper() + '>').encode('ascii')
        info = nuovo(b'<< /Title ' + titolo16 + b" /Producer (Ros'ka) /CreationDate (" + data.encode('ascii') + b') >>')
        kids = []
        for op in self.pagine:
            dati = zlib.compress(b'\n'.join(op), 6)
            cont = nuovo(f'<< /Length {len(dati)} /Filter /FlateDecode >>\nstream\n'.encode('ascii') + dati + b'\nendstream')
            kids.append(nuovo(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.W} {self.H}] /Contents {cont} 0 R /Resources '.encode('ascii')
                              + risorse + b' >>'))
        oggetti[0] = b'<< /Type /Catalog /Pages 2 0 R >>'
        oggetti[1] = f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'.encode('ascii')
        out = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
        offs = []
        for k, ob in enumerate(oggetti, 1):
            offs.append(len(out))
            out += f'{k} 0 obj\n'.encode('ascii') + ob + b'\nendobj\n'
        xref = len(out)
        out += f'xref\n0 {len(oggetti) + 1}\n0000000000 65535 f \n'.encode('ascii')
        out += b''.join(f'{o:010d} 00000 n \n'.encode('ascii') for o in offs)
        out += f'trailer\n<< /Size {len(oggetti) + 1} /Root 1 0 R /Info {info} 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode('ascii')
        return bytes(out)


def _pdf_titolo(d, t, primo):
    """Titolo di sezione. `primo` è l'altezza del primo blocco della sezione: il titolo non resta solo a fondo pagina."""
    d.spazio(44 + primo)
    d.y += 14
    d.testo(d.M, d.y + 12, t.upper(), 10, 'F3', RED, tc=1.2)
    d.linea([(d.M, d.y + 17), (d.M + d.L, d.y + 17)], INK, 1.4)
    d.y += 30


def _pdf_spiega(d, s):
    righe = _a_capo(s, 'F4', 7.5, d.L)
    d.spazio(10 * len(righe))
    for r in righe:
        d.testo(d.M, d.y + 7, r, 7.5, 'F4', INK2)
        d.y += 10


def _pdf_nome(d, p, x, y, maxw, size=8.5, font='F2'):
    """Segno e nome del giocatore; y è la linea di base."""
    d.forma(p['colore'], x + 4, y - size * .35, 3.6, p['hex'])
    nota = ' (eliminato)' if p['eliminato'] else (' (neutrale)' if p['neutrale'] else '')
    nome = _taglia(p['nome'], font, size, maxw - 12 - (_larg(_cp(nota), 'F1', size - 1) if nota else 0))
    w = d.testo(x + 11, y, nome, size, font)
    if nota:
        d.testo(x + 11 + w, y, nota, size - 1, 'F1', INK2)


def _pdf_barra(d, x, y, w, h, frazione, colore):
    d.rett(x, y, w, h, PAPER2, LINEA, .5)
    if frazione > 0:
        d.rett(x, y, w * min(1, frazione), h, colore)


def _pdf_testa(d, R):
    titolo = R['nome'] or f"Stanza {R['codice']}"
    d.testo(d.M + 2.2, d.y + 30.2, "ROS'KA", 32, 'F2', RED)
    d.testo(d.M, d.y + 28, "ROS'KA", 32, 'F2', INK)
    d.testo(d.M + d.L, d.y + 10, 'RIEPILOGO DELLA PARTITA', 8.5, 'F3', RED, 'd', tc=1)
    d.testo(d.M + d.L, d.y + 28, _taglia(titolo, 'F2', 14, 300), 14, 'F2', INK, 'd')
    d.linea([(d.M, d.y + 40), (d.M + d.L, d.y + 40)], INK, 2)
    d.y += 56
    meta = f"Stanza {R['codice']}" + (f" · creata il {R['creata']}" if R['creata'] else '') + f" · riepilogo del {R['generato']}"
    d.testo(d.M, d.y, meta, 8.5, 'F1', INK2)
    d.y += 12
    if R['opzioni']:
        for r in _a_capo(' · '.join(R['opzioni']), 'F1', 8.5, d.L):
            d.testo(d.M, d.y, r, 8.5, 'F1', INK2)
            d.y += 12
    d.y += 4
    d.testo(d.M, d.y, R['stato'], 10.5, 'F2', INK)
    d.y += 10


def _pdf_frase(d, R):
    F = R['finale']
    vince = F and F['vincitore']
    righe = _a_capo(R['frase'], 'F2', 11, d.L - 24)
    sotto = _a_capo('Obiettivo: ' + F['obiettivo'], 'F1', 9, d.L - 24) if vince else []
    h = 14 + 14 * len(righe) + 12 * len(sotto)
    d.y += 6
    d.rett(d.M + 3, d.y + 3, d.L, h, RED if vince else INK)
    d.rett(d.M, d.y, d.L, h, NAVY if vince else '#fbf5e4', INK, 1.2)
    y = d.y + 18
    for r in righe:
        d.testo(d.M + 12, y, r, 11, 'F2', PAPER if vince else INK)
        y += 14
    for r in sotto:
        d.testo(d.M + 12, y, r, 9, 'F1', PAPER)
        y += 12
    d.y += h + 4


def _pdf_tabella_testa(d, colonne, h=14):
    """colonne: (x, larghezza, titolo, allineamento)."""
    d.spazio(h + 14)
    for x, w, t, al in colonne:
        if t:
            d.testo(x + (w - 3 if al == 'd' else 3), d.y + 9, t.upper(), 6.5, 'F3', INK2, al)
    d.linea([(d.M, d.y + h - 1), (d.M + d.L, d.y + h - 1)], INK, .8)
    d.y += h


def _pdf_classifica(d, R):
    _pdf_titolo(d, 'Chi è in vantaggio', 14 + 16 * len(R['classifica']))
    x = d.M
    cols = []
    for w, t, al in ((18, '#', 'd'), (142, 'Giocatore', 's'), (92, 'Forza', 's'), (34, '', 'd'), (48, 'Distacco', 'd'),
                     (52, 'Tendenza', 'd'), (42, 'Comuni', 'd'), (42, 'Armate', 'd'), (45.28, 'Rinforzi', 'd')):
        cols.append((x, w, t, al))
        x += w
    _pdf_tabella_testa(d, cols)
    fmax = max(p['forza'] for p in R['giocatori']) or 1
    rh = 16
    for k, p in enumerate(R['classifica'], 1):
        d.spazio(rh)
        if k % 2 == 0:
            d.rett(d.M, d.y, d.L, rh, '#f7f0dd')
        b = d.y + 11
        c = cols
        d.testo(c[0][0] + c[0][1] - 3, b, str(k), 8.5, 'F1', INK, 'd')
        _pdf_nome(d, p, c[1][0] + 2, b, c[1][1] - 4)
        _pdf_barra(d, c[2][0] + 3, d.y + 4, c[2][1] - 6, 8, p['forza'] / fmax, p['hex'])
        d.testo(c[3][0] + c[3][1] - 3, b, _num(p['forza'], 1), 8.5, 'F2', INK, 'd')
        d.testo(c[4][0] + c[4][1] - 3, b, '—' if k == 1 else '-' + _num(p['distacco'], 1), 8.5, 'F1', INK, 'd')
        if p['tendenza'] is None:
            d.testo(c[5][0] + c[5][1] - 3, b, '—', 8.5, 'F1', INK, 'd')
        else:
            colore = '#2e7d32' if p['tendenza'] >= .05 else (RED if p['tendenza'] <= -.05 else INK)
            w = d.testo(c[5][0] + c[5][1] - 3, b, _segnato(p['tendenza']), 8.5, 'F1', colore, 'd')
            if colore != INK:
                xt, su = c[5][0] + c[5][1] - 3 - w - 6, p['tendenza'] > 0
                d.forma(2 if su else 4, xt, b - 3, 2.6, colore)
        d.testo(c[6][0] + c[6][1] - 3, b, str(p['comuni']), 8.5, 'F1', INK, 'd')
        d.testo(c[7][0] + c[7][1] - 3, b, str(p['armate']), 8.5, 'F1', INK, 'd')
        d.testo(c[8][0] + c[8][1] - 3, b, str(p['rinforzi']) if p['attivo'] else '—', 8.5, 'F1', INK, 'd')
        d.y += rh
    d.linea([(d.M, d.y), (d.M + d.L, d.y)], LINEA, .6)
    d.y += 6
    _pdf_spiega(d, 'Forza = 40% quota dei comuni + 30% quota delle armate + 30% quota dei rinforzi del prossimo turno. '
                   'La somma di tutti i giocatori fa 100. Neutrali ed eliminati stanno in fondo.')
    if R['rif_giro']:
        _pdf_spiega(d, f"Tendenza: variazione della quota di comuni e armate rispetto alla fine del giro {R['rif_giro']}, in punti.")


def _pdf_mappa(d, R):
    M = _mappa()
    x0, y0, x1, y1 = M['box']
    w = 340
    s = w / (x1 - x0)
    h = (y1 - y0) * s
    _pdf_titolo(d, 'Mappa', h + 20)
    d.spazio(h + 20)
    X, Y = d.M, d.y
    G = R['giocatori']
    op = ['q', f'{X:.2f} {d.H - Y - h:.2f} {w:.2f} {h:.2f} re W n', d.col(SEA), f'{X:.2f} {d.H - Y - h:.2f} {w:.2f} {h:.2f} re f',
          f'{s:.5f} 0 0 {-s:.5f} {X - x0 * s:.3f} {d.H - Y + y0 * s:.3f} cm', '1 j',
          d.col(BGLAND), d.col(BGLINE, True), f'{.4 / s:.3f} w [{3 / s * .5:.2f} {2 / s * .5:.2f}] 0 d']
    op += [b['pdf'] + ' B' for b in M['sfondo']]
    op += ['[] 0 d', d.col(INK, True), f'{.45 / s:.3f} w']
    for cid, c in M['comuni'].items():
        if cid in R['mappa']:
            p = G[R['mappa'][cid][0]]
            colore = p['hex'] if p['attivo'] else _mescola(p['hex'], '#ffffff', .55)
        else:
            colore = '#f0e1ba'
        op += [d.col(colore), c['pdf'] + ' B']
    op.append('Q')
    d.o('\n'.join(op))
    d.rett(X, Y, w, h, None, INK, 1.2)
    for cid, (_, armate) in R['mappa'].items():
        if cid in M['comuni']:
            px, py = M['comuni'][cid]['pin']
            d.testo(X + (px - x0) * s, Y + (py - y0) * s + 2, str(armate), 5.2, 'F2', '#ffffff', 'c', contorno=INK)
    # Legenda a destra della mappa.
    lx, ly = X + w + 16, Y + 4
    d.testo(lx, ly + 8, 'GIOCATORE', 6.5, 'F3', INK2)
    d.testo(d.M + d.L - 40, ly + 8, 'COMUNI', 6.5, 'F3', INK2, 'd')
    d.testo(d.M + d.L, ly + 8, 'ARMATE', 6.5, 'F3', INK2, 'd')
    ly += 22
    for p in R['classifica']:
        _pdf_nome(d, p, lx, ly, d.M + d.L - 80 - lx, 8)
        d.testo(d.M + d.L - 40, ly, str(p['comuni']), 8, 'F1', INK, 'd')
        d.testo(d.M + d.L, ly, str(p['armate']), 8, 'F1', INK, 'd')
        ly += 14
    ly += 6
    for r in _a_capo('Il numero su ogni comune sono le sue armate. Colori chiari: comuni di un giocatore neutrale. '
                     'Confini © ISTAT / openpolis.', 'F4', 7.5, d.M + d.L - lx):
        d.testo(lx, ly, r, 7.5, 'F4', INK2)
        ly += 10
    d.y = Y + h + 8


def _pdf_grafico(d, geo, x, y, w, h, G):
    sx, su, aw, ah = geo['area']
    d.rett(x, y, w, h, '#fbf5e4', LINEA, .5)
    for gy, lab in geo['griglia']:
        d.linea([(x + sx, y + gy), (x + sx + aw, y + gy)], LINEA, .5)
        d.testo(x + sx - 4, y + gy + 2.5, lab, 7, 'F1', INK2, 'd')
    for tx, lab in geo['tacche']:
        d.linea([(x + tx, y + su + ah), (x + tx, y + su + ah + 3)], INK2, .5)
        d.testo(x + tx, y + su + ah + 11, lab, 7, 'F1', INK2, 'c')
    d.testo(x + sx + aw, y + h - 3, 'giro', 6.5, 'F4', INK2, 'd')
    for i, pts in geo['linee']:
        d.linea([(x + px, y + py) for px, py in pts], G[i]['hex'], 1.3)
    for i, pts in geo['linee']:
        px, py = pts[-1]
        d.forma(G[i]['colore'], x + px, y + py, 3.2, G[i]['hex'])


def _pdf_andamento(d, R):
    _pdf_titolo(d, 'Andamento', 192 if R['serie'] else 32)
    G = R['giocatori']
    if not R['serie']:
        d.spazio(30)
        d.rett(d.M, d.y, d.L, 26, '#fbf5e4', INK2, .5)
        d.testo(d.M + d.L / 2, d.y + 16, 'I grafici compaiono dopo i primi due turni giocati.', 9, 'F4', INK2, 'c')
        d.y += 32
        return
    S = R['serie']
    hg = 170
    for chiave, tit in (('comuni', 'Comuni per giocatore'), ('armate', 'Armate per giocatore')):
        d.spazio(hg + 18)
        d.testo(d.M, d.y + 9, tit, 9.5, 'F2', INK)
        d.y += 14
        _pdf_grafico(d, _geo_grafico(S[chiave], S['giri'], d.L, hg), d.M, d.y, d.L, hg, G)
        d.y += hg + 8
    d.spazio(14 * math.ceil(len(G) / 4) + 4)
    lw = d.L / 4
    for k, p in enumerate(G):
        _pdf_nome(d, p, d.M + (k % 4) * lw, d.y + 9 + (k // 4) * 14, lw - 6, 8, 'F1')
    d.y += 14 * math.ceil(len(G) / 4)
    _pdf_spiega(d, 'Un punto alla fine di ogni turno.')


def _pdf_giocatori(d, R):
    _pdf_titolo(d, 'Giocatori', 86)
    C = R['classifica']
    lab = 150
    cw = (d.L - lab) / len(C)
    # Intestazione: segno e nome su due righe.
    d.spazio(40)
    hh = 30
    for k, p in enumerate(C):
        x = d.M + lab + k * cw
        d.forma(p['colore'], x + cw / 2, d.y + 5, 3.6, p['hex'])
        righe = _a_capo(p['nome'], 'F2', 7, cw - 4)
        if len(righe) > 2:
            righe = [righe[0], _taglia(b' '.join(righe[1:]).decode('cp1252'), 'F2', 7, cw - 4)]
        for j, r in enumerate(righe):
            d.testo(x + cw / 2, d.y + 17 + j * 8.5, r, 7, 'F2', INK, 'c')
    d.y += hh + (8 if any(len(_a_capo(p['nome'], 'F2', 7, cw - 4)) > 1 for p in C) else 0)
    d.linea([(d.M, d.y), (d.M + d.L, d.y)], INK, .8)
    rh = 12.5
    for gr, voci in R['righe']:
        d.spazio(rh * 3)
        d.rett(d.M, d.y, d.L, rh, PAPER2)
        d.testo(d.M + 3, d.y + 9, gr.upper(), 7, 'F3', RED, tc=.6)
        d.y += rh
        for j, (et, valori) in enumerate(voci):
            d.spazio(rh)
            if j % 2:
                d.rett(d.M, d.y, d.L, rh, '#f7f0dd')
            d.testo(d.M + 3, d.y + 9, et, 8, 'F1', INK)
            for k, val in enumerate(valori):
                d.testo(d.M + lab + (k + 1) * cw - 4, d.y + 9, _taglia(val, 'F1', 8, cw - 6), 8, 'F1', INK, 'd')
            d.y += rh
    d.linea([(d.M, d.y), (d.M + d.L, d.y)], LINEA, .6)
    d.y += 6
    _pdf_spiega(d, 'Fortuna = (armate uccise - uccise attese) - (armate perse - perse attese). Le attese vengono dalle '
                   'probabilità esatte di ogni lancio. Sopra zero i dadi hanno dato più del previsto.')
    _pdf_spiega(d, 'Zone quasi complete: zone in cui mancano 1 o 2 comuni.')
    # Nomi delle zone per giocatore.
    d.y += 6
    cols = [(d.M, 130, 'Giocatore', 's'), (d.M + 130, 130, 'Zone intere', 's'), (d.M + 260, 165, 'Zone quasi complete', 's'),
            (d.M + 425, d.L - 425, 'Fiumi interi', 's')]
    _pdf_tabella_testa(d, cols)
    for k, (p, z, q, f) in enumerate(R['dettagli']):
        celle = [_a_capo(t, 'F1', 7.5, cols[j + 1][1] - 6) for j, t in enumerate((z, q, f))]
        h = 6 + 9.5 * max(1, *(len(c) for c in celle))
        d.spazio(h)
        if k % 2:
            d.rett(d.M, d.y, d.L, h, '#f7f0dd')
        _pdf_nome(d, p, d.M + 2, d.y + 10, 126, 8)
        for j, c in enumerate(celle):
            for r, riga in enumerate(c):
                d.testo(cols[j + 1][0] + 3, d.y + 10 + r * 9.5, riga, 7.5, 'F1', INK)
        d.y += h
    d.linea([(d.M, d.y), (d.M + d.L, d.y)], LINEA, .6)
    d.y += 4


def _pdf_zone(d, R):
    _pdf_titolo(d, 'Zone e fiumi', 57)
    G = R['giocatori']
    cols = [(d.M, 118, 'Zona', 's'), (d.M + 118, 34, 'Bonus', 'd'), (d.M + 152, 40, 'Comuni', 'd'),
            (d.M + 192, 190, 'Chi ne ha quanti', 's'), (d.M + 382, d.L - 382, 'Stato', 's')]
    _pdf_tabella_testa(d, cols)
    tipo = None
    for k, z in enumerate(R['gruppi']):
        if z['tipo'] != tipo:
            tipo = z['tipo']
            d.spazio(14 + 24)
            d.rett(d.M, d.y, d.L, 13, PAPER2)
            d.testo(d.M + 3, d.y + 9.5, 'ZONE' if tipo == 'zona' else 'FIUMI', 7, 'F3', RED, tc=.6)
            d.y += 13
        dett = ', '.join(f'{G[i]["nome"]} {c}' for i, c in sorted(enumerate(z['conta']), key=lambda t: -t[1]) if c)
        drighe = _a_capo(dett, 'F1', 6.5, cols[3][1] - 6)[:2]
        srighe = _a_capo(_stato_gruppo(z, G), 'F1', 7.5, cols[4][1] - 6)[:3]
        h = max(16 + 8 * len(drighe), 6 + 10 * len(srighe))
        d.spazio(h)
        if k % 2:
            d.rett(d.M, d.y, d.L, h, '#f7f0dd')
        d.testo(cols[0][0] + 3, d.y + 11, _taglia(z['nome'], 'F2', 8, cols[0][1] - 6), 8, 'F2', INK)
        d.testo(cols[1][0] + cols[1][1] - 3, d.y + 11, f"+{z['bonus']}", 8, 'F1', INK, 'd')
        d.testo(cols[2][0] + cols[2][1] - 3, d.y + 11, str(z['tot']), 8, 'F1', INK, 'd')
        bx, bw = cols[3][0] + 3, cols[3][1] - 6
        d.rett(bx, d.y + 4, bw, 8, '#ffffff')
        for i, c in enumerate(z['conta']):
            if c:
                d.rett(bx, d.y + 4, bw * c / z['tot'], 8, G[i]['hex'])
                bx += bw * c / z['tot']
        d.rett(cols[3][0] + 3, d.y + 4, bw, 8, None, INK2, .5)
        for r, riga in enumerate(drighe):
            d.testo(cols[3][0] + 3, d.y + 19 + r * 8, riga, 6.5, 'F1', INK2)
        for r, riga in enumerate(srighe):
            d.testo(cols[4][0] + 3, d.y + 11 + r * 10, riga, 7.5, 'F1', INK)
        d.y += h
    d.linea([(d.M, d.y), (d.M + d.L, d.y)], LINEA, .6)
    d.y += 6
    _pdf_spiega(d, 'Bonus: armate in più a ogni turno per chi tiene tutti i comuni della zona o del fiume.')


def _pdf_finale(d, R):
    F = R['finale']
    _pdf_titolo(d, 'Fine della partita', 54)
    cols = [(d.M, 140, 'Giocatore', 's'), (d.M + 140, 285, 'Obiettivo', 's'), (d.M + 425, d.L - 425, 'Progresso', 's')]
    _pdf_tabella_testa(d, cols)
    for k, (p, testo, pr) in enumerate(F['obiettivi']):
        righe = _a_capo(testo or '—', 'F1', 8, cols[1][1] - 8)
        h = 7 + 10 * len(righe)
        d.spazio(h)
        if k % 2:
            d.rett(d.M, d.y, d.L, h, '#f7f0dd')
        _pdf_nome(d, p, d.M + 2, d.y + 11, 136, 8.5)
        for r, riga in enumerate(righe):
            d.testo(cols[1][0] + 3, d.y + 11 + r * 10, riga, 8, 'F1', INK)
        _pdf_barra(d, cols[2][0] + 3, d.y + 4, 50, 8, pr, p['hex'])
        d.testo(d.M + d.L - 3, d.y + 11, f'{round(pr * 100)}%', 8.5, 'F2', INK, 'd')
        d.y += h
    d.linea([(d.M, d.y), (d.M + d.L, d.y)], LINEA, .6)
    d.y += 6
    _pdf_spiega(d, 'Progresso: stima del motore di gioco di quanto ogni giocatore era vicino al suo obiettivo.')
    if F['momenti']:
        d.spazio(30)
        d.y += 8
        d.testo(d.M, d.y + 8, 'Momenti chiave', 9.5, 'F2', INK)
        d.y += 16
        for m in F['momenti']:
            righe = _a_capo(m, 'F1', 8.5, d.L - 14)
            d.spazio(11 * len(righe))
            d.forma(3, d.M + 4, d.y + 5, 2.4, RED)
            for r in righe:
                d.testo(d.M + 12, d.y + 8, r, 8.5, 'F1', INK)
                d.y += 11
            d.y += 2


def pdf(stanza, partita):
    """PDF A4 del riepilogo, scritto a mano: font standard Helvetica con WinAnsiEncoding, grafici e mappa come vettori."""
    R = _raccogli(stanza, partita)
    d = _Pdf()
    _pdf_testa(d, R)
    if R['partita']:
        _pdf_frase(d, R)
        if R['finale']:
            _pdf_finale(d, R)
        _pdf_classifica(d, R)
        _pdf_mappa(d, R)
        _pdf_andamento(d, R)
        _pdf_giocatori(d, R)
        _pdf_zone(d, R)
    titolo = f"Ros'ka — {R['nome'] or 'Stanza ' + R['codice']} ({R['codice']})"
    piede = f"Ros'ka · stanza {R['codice']} · riepilogo del {R['generato']}"
    return d.chiudi(titolo, piede, R['generato_pdf'])
