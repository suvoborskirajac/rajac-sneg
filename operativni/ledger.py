"""Трајна књига производа (SQLite) снежне лабораторије.

Један ред по каталошкој ревизији производа (кључ = назив + хеш Id/ModificationDate/S3Path/ContentDate).
Ревизија се никад не брише нити тихо преписује; активна је највише једна по (врста, назив),
она са најновијим ModificationDate међу исправно архивираним ревизијама.
"""
import json, sqlite3
from datetime import datetime, timezone

SEMA = """
CREATE TABLE IF NOT EXISTS proizvodi(
  kljuc TEXT PRIMARY KEY,
  katalog_id TEXT NOT NULL,
  naziv TEXT NOT NULL,
  vrsta TEXT NOT NULL,
  datum TEXT NOT NULL,
  content_start TEXT, content_end TEXT,
  publication TEXT, modification TEXT,
  s3 TEXT,
  sirovi_zip TEXT, sirovi_sha TEXT, sirovi_bajtova INTEGER,
  analiza_zip TEXT, analiza_sha TEXT, algoritam TEXT,
  statistika TEXT,
  stanje TEXT NOT NULL DEFAULT 'novo',
  aktivna INTEGER NOT NULL DEFAULT 0,
  u_katalogu INTEGER NOT NULL DEFAULT 1,
  pokusaja INTEGER NOT NULL DEFAULT 0,
  greska TEXT,
  prvi_put TEXT, poslednji_put TEXT
);
CREATE INDEX IF NOT EXISTS i_naziv ON proizvodi(vrsta, naziv);
CREATE INDEX IF NOT EXISTS i_datum ON proizvodi(datum);
CREATE TABLE IF NOT EXISTS izvrsenja(
  run TEXT, pocetak TEXT, kraj TEXT, rezim TEXT, od TEXT, do_iskljucivo TEXT, status TEXT, izvestaj TEXT
);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""
GOTOVO = ('arhivirano', 'blokirana_verzija', 'bez_analize')


def sada():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Ledger:
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SEMA)
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('schema_version','1')")
        self.db.commit()
        ok = self.db.execute('PRAGMA integrity_check').fetchone()[0]
        if ok != 'ok':
            raise RuntimeError('Baza nije ispravna: ' + ok)

    def close(self):
        self.db.commit()
        self.db.execute('PRAGMA wal_checkpoint')
        self.db.close()

    def get(self, kljuc):
        return self.db.execute('SELECT * FROM proizvodi WHERE kljuc=?', (kljuc,)).fetchone()

    def videno(self, kljuc, vrsta, p):
        cd = p.get('ContentDate') or {}
        now = sada()
        self.db.execute(
            """INSERT INTO proizvodi(kljuc,katalog_id,naziv,vrsta,datum,content_start,content_end,publication,modification,s3,prvi_put,poslednji_put,u_katalogu)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1)
               ON CONFLICT(kljuc) DO UPDATE SET poslednji_put=excluded.poslednji_put, u_katalogu=1""",
            (kljuc, p['Id'], p['Name'], vrsta, cd.get('Start', '')[:10], cd.get('Start'), cd.get('End'),
             p.get('PublicationDate'), p.get('ModificationDate'), p.get('S3Path'), now, now))

    def azuriraj(self, kljuc, **polja):
        if not polja:
            return
        cols = ','.join(f'{k}=?' for k in polja)
        self.db.execute(f'UPDATE proizvodi SET {cols} WHERE kljuc=?', (*polja.values(), kljuc))

    def greska(self, kljuc, tip):
        self.db.execute("UPDATE proizvodi SET pokusaja=pokusaja+1, greska=?, stanje=CASE WHEN sirovi_sha IS NULL THEN 'greska' ELSE stanje END WHERE kljuc=?", (tip, kljuc))

    def nestali(self, videni, od, do):
        """Ред у пописаном интервалу кога каталог више не враћа: бележи се, подаци остају."""
        rows = self.db.execute('SELECT kljuc FROM proizvodi WHERE datum>=? AND datum<? AND u_katalogu=1', (od, do)).fetchall()
        n = 0
        for r in rows:
            if r['kljuc'] not in videni:
                self.db.execute('UPDATE proizvodi SET u_katalogu=0 WHERE kljuc=?', (r['kljuc'],))
                n += 1
        return n

    def preracunaj_aktivne(self):
        self.db.execute('UPDATE proizvodi SET aktivna=0')
        rows = self.db.execute(
            "SELECT kljuc, vrsta, naziv, modification FROM proizvodi WHERE stanje IN ('arhivirano','bez_analize','blokirana_verzija')"
            " ORDER BY vrsta, naziv, modification DESC, kljuc").fetchall()
        seen = set()
        for r in rows:
            if (r['vrsta'], r['naziv']) in seen:
                continue
            seen.add((r['vrsta'], r['naziv']))
            self.db.execute('UPDATE proizvodi SET aktivna=1 WHERE kljuc=?', (r['kljuc'],))
        self.db.commit()
        return len(seen)

    def aktivne_statistike(self):
        rows = self.db.execute("SELECT kljuc, statistika FROM proizvodi WHERE aktivna=1 AND stanje='arhivirano' AND statistika IS NOT NULL ORDER BY datum, naziv")
        return [(r['kljuc'], json.loads(r['statistika'])) for r in rows]

    def najnovije(self, vrsta):
        return self.db.execute(
            "SELECT * FROM proizvodi WHERE aktivna=1 AND stanje='arhivirano' AND vrsta=? ORDER BY datum DESC, naziv DESC LIMIT 1", (vrsta,)).fetchone()

    def sve(self):
        return self.db.execute('SELECT * FROM proizvodi ORDER BY datum, naziv, modification').fetchall()

    def zabelezi_izvrsenje(self, run, pocetak, rezim, od, do, status, izvestaj):
        self.db.execute('INSERT INTO izvrsenja VALUES(?,?,?,?,?,?,?,?)',
                        (run, pocetak, sada(), rezim, od, do, status, json.dumps(izvestaj, ensure_ascii=False)))
        self.db.commit()

    def pregled(self):
        q = lambda s: self.db.execute(s).fetchone()[0]
        return {
            'ukupno_revizija': q('SELECT COUNT(*) FROM proizvodi'),
            'aktivnih': q('SELECT COUNT(*) FROM proizvodi WHERE aktivna=1'),
            'po_stanju': {r[0]: r[1] for r in self.db.execute('SELECT stanje, COUNT(*) FROM proizvodi GROUP BY stanje')},
            'po_vrsti_aktivnih': {r[0]: r[1] for r in self.db.execute('SELECT vrsta, COUNT(*) FROM proizvodi WHERE aktivna=1 GROUP BY vrsta')},
            'nestalo_iz_kataloga': q('SELECT COUNT(*) FROM proizvodi WHERE u_katalogu=0'),
            'sirovi_bajtova': q('SELECT COALESCE(SUM(sirovi_bajtova),0) FROM proizvodi'),
            'poslednji_datum_proizvoda': q("SELECT MAX(datum) FROM proizvodi WHERE aktivna=1"),
        }
