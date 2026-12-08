import itertools
import json
import random
import unittest

from roska.motore import Partita

# Mappa di prova: 9 comuni tutti confinanti tra loro. Le carte fante sono c1, c4, c7.
COMUNI = ["c%d" % k for k in range(1, 10)]
DATI = {
    "comuni": {c: {"nome": c, "prov": "AP", "zona": "nord"} for c in COMUNI},
    "confini": [list(coppia) for coppia in itertools.combinations(COMUNI, 2)],
    "mare": [],
    "zone": {"nord": {"nome": "Nord", "bonus": 4, "comuni": ["c1", "c2", "c3"]},
             "sud": {"nome": "Sud", "bonus": 9, "comuni": ["c4", "c5", "c6"]},
             "est": {"nome": "Est", "bonus": 2, "comuni": ["c7", "c8", "c9"]}},
    "fiumi": {"rio": {"nome": "Rio", "bonus": 5, "comuni": ["c1", "c2"]},
              "torrente": {"nome": "Torrente", "bonus": 7, "comuni": ["c4", "c5"]}},
    "costa": [],
    "dotazione": {"2": 11, "3": 9},
    "obiettivi": [{"id": "ob-%s" % x, "tipo": "numero", "n": 9, "min_armate": 1, "testo": "Segreto %s" % x}
                  for x in ("uno", "due", "tre")],
}
GIOCATORI = [{"id": "g%d" % k, "nome": "G%d" % k, "colore": k} for k in range(3)]


class Dadi(random.Random):
    """rng vero per la preparazione, dadi scritti a mano per i lanci."""

    def __init__(self, dadi):
        super().__init__(1)
        self.dadi = list(dadi)

    def randint(self, a, b):
        return self.dadi.pop(0)


class Motore(unittest.TestCase):
    def test_lancio_dadi_ordinati_e_parita_al_difensore(self):
        p = Partita(DATI, GIOCATORI[:2], {"piazzamento": "manuale"},
                    Dadi([3, 6, 2, 4, 1, 5, 5, 5, 5, 5, 5, 5]))
        att, dif = (g["id"] for g in p.giocatori)
        primo = {gid: next(c for c in COMUNI if p.vista()["comuni"][c][0] == i) for i, gid in enumerate((att, dif))}
        while p.fase == "piazzamento":
            v = p.vista()
            p.applica(v["di_turno"], {"tipo": "piazza", "comune": primo[v["di_turno"]], "n": v["da_piazzare"]})
        p.applica(att, {"tipo": "rinforza", "comune": primo[att], "n": p.vista()["da_piazzare"]})
        prima = p.vista()["comuni"]
        attacco = {"tipo": "attacca", "da": primo[att], "a": primo[dif], "dadi": 3}

        lancio = p.applica(att, attacco)[0]
        self.assertEqual((lancio["att"], lancio["dif"]), ([6, 3, 2], [5, 4, 1]))
        self.assertEqual((lancio["perde_att"], lancio["perde_dif"]), (1, 2))
        lancio = p.applica(att, attacco)[0]
        self.assertEqual((lancio["perde_att"], lancio["perde_dif"]), (3, 0))
        dopo = p.vista()["comuni"]
        self.assertEqual(dopo[primo[att]][1], prima[primo[att]][1] - 4)
        self.assertEqual(dopo[primo[dif]][1], prima[primo[dif]][1] - 2)

    def test_rinforzi_con_zona_fiume_e_tris(self):
        d = Partita(DATI, GIOCATORI[:2], rng=random.Random(1)).salva()
        primo, secondo = (g["id"] for g in d["giocatori"])
        # Il secondo ha la zona nord e il fiume rio per intero, e solo un pezzo di sud e di torrente.
        d["comuni"] = {c: [1 if c in ("c1", "c2", "c3", "c5") else 0, 2] for c in COMUNI}
        d["da_piazzare"] = 0
        d["giocatori"][1]["carte"] = [{"comune": c, "simbolo": "fante"} for c in ("c1", "c4", "c7")]
        d["mazzo"] = [c for c in d["mazzo"] if c["comune"] not in ("c1", "c4", "c7")]
        p = Partita.carica(DATI, d, random.Random(1))

        eventi = p.applica(primo, {"tipo": "fine"})
        self.assertIn({"e": "rinforzi", "g": secondo, "n": 10, "comuni": 4, "zone": {"nord": 4}, "fiumi": {"rio": 5}},
                      eventi)
        # Tre fanti valgono 6, più 2 per c1 che è del giocatore.
        self.assertEqual(p.applica(secondo, {"tipo": "tris", "carte": [0, 1, 2]}),
                         [{"e": "tris", "g": secondo, "armate": 8}])
        self.assertEqual(p.vista()["da_piazzare"], 18)

    def test_vista_senza_obiettivo_e_carte_degli_altri(self):
        d = Partita(DATI, GIOCATORI, rng=random.Random(1)).salva()
        for g in d["giocatori"]:
            g["carte"] = [d["mazzo"].pop()]
        p = Partita.carica(DATI, d)

        pubblica = json.dumps(p.vista())
        self.assertNotIn("io", p.vista())
        self.assertNotIn("simbolo", pubblica)
        for g in p.giocatori:
            self.assertNotIn(g["obiettivo"]["id"], pubblica)
            self.assertNotIn(g["obiettivo"]["testo"], pubblica)
            v = p.vista(g["id"])
            testo = json.dumps(v)
            self.assertEqual(v["io"]["obiettivo"]["id"], g["obiettivo"]["id"])
            self.assertEqual(v["io"]["carte"], g["carte"])
            self.assertEqual(testo.count("simbolo"), 1)
            self.assertEqual([x["carte"] for x in v["giocatori"]], [1, 1, 1])
            for altro in p.giocatori:
                if altro is not g:
                    self.assertNotIn(altro["obiettivo"]["id"], testo)
                    self.assertNotIn(altro["obiettivo"]["testo"], testo)


if __name__ == "__main__":
    unittest.main()
