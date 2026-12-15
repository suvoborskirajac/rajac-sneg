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
IZVORI = ('operativni', 'istorijski')  # istorijski = arhiva 2016–2026 sa GitHub-a, bez ponovnog preuzimanja


def sezona(datum):
    """Снежна сезона: 1. септембар – 31. август; '2026/2027'."""
    y, m = int(str(datum)[:4]), int(str(datum)[5:7])
    g = y if m >= 9 else y - 1
    return f'{g}/{g + 1}'


def sada():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Ledger:
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SEMA)
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('schema_version','1')")
        kolone = {r[1] for r in self.db.execute('PRAGMA table_info(proizvodi)')}
        if 'izvor' not in kolone:  # schema 2: јединствена база свих сезона
            self.db.execute("ALTER TABLE proizvodi ADD COLUMN izvor TEXT NOT NULL DEFAULT 'operativni'")
            self.db.execute('ALTER TABLE proizvodi ADD COLUMN sezona TEXT')
            self.db.execute("UPDATE proizvodi SET sezona = CASE WHEN CAST(substr(datum,6,2) AS INTEGER) >= 9"
                            " THEN substr(datum,1,4) || '/' || (CAST(substr(datum,1,4) AS INTEGER)+1)"
                            " ELSE (CAST(substr(datum,1,4) AS INTEGER)-1) || '/' || substr(datum,1,4) END")
            self.db.execute('CREATE INDEX IF NOT EXISTS i_sezona ON proizvodi(sezona)')
            self.db.execute("UPDATE meta SET v='2' WHERE k='schema_version'")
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

    def videno(self, kljuc, vrsta, p, izvor='operativni'):
        cd = p.get('ContentDate') or {}
        now = sada()
        datum = cd.get('Start', '')[:10]
        self.db.execute(
            """INSERT INTO proizvodi(kljuc,katalog_id,naziv,vrsta,datum,content_start,content_end,publication,modification,s3,prvi_put,poslednji_put,u_katalogu,izvor,sezona)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)
               ON CONFLICT(kljuc) DO UPDATE SET poslednji_put=excluded.poslednji_put, u_katalogu=1""",
            (kljuc, p['Id'], p['Name'], vrsta, datum, cd.get('Start'), cd.get('End'),
             p.get('PublicationDate'), p.get('ModificationDate'), p.get('S3Path'), now, now, izvor, sezona(datum)))

    def azuriraj(self, kljuc, **polja):
        if not polja:
            return
        cols = ','.join(f'{k}=?' for k in polja)
        self.db.execute(f'UPDATE proizvodi SET {cols} WHERE kljuc=?', (*polja.values(), kljuc))

    def greska(self, kljuc, tip):
        self.db.execute("UPDATE proizvodi SET pokusaja=pokusaja+1, greska=?, stanje=CASE WHEN sirovi_sha IS NULL THEN 'greska' ELSE stanje END WHERE kljuc=?", (tip, kljuc))

    def nestali(self, videni, od, do, vrste=('FSC', 'GFSC')):
        """Ред у пописаном интервалу кога каталог више не враћа: бележи се, подаци остају."""
        rows = self.db.execute("SELECT kljuc FROM proizvodi WHERE datum>=? AND datum<? AND u_katalogu=1 AND izvor='operativni'"
                               f" AND vrsta IN ({','.join('?' * len(vrste))})", (od, do, *vrste)).fetchall()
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

    def najnovije(self, vrsta, validno=False):
        """Најновији активни производ; validno=True: најновији са бар неким валидним осматрањем (сирово правило)."""
        for r in self.db.execute(
                "SELECT * FROM proizvodi WHERE aktivna=1 AND stanje='arhivirano' AND vrsta=? ORDER BY datum DESC, naziv DESC", (vrsta,)):
            if not validno:
                return r
            s = json.loads(r['statistika'] or 'null')
            if s and any(x['pravilo'] == 'raw' and x['valid_ha'] > 0 for x in s['statistika']):
                return r
        return None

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
            'po_sezoni_aktivnih': {r[0]: r[1] for r in self.db.execute('SELECT sezona, COUNT(*) FROM proizvodi WHERE aktivna=1 GROUP BY sezona ORDER BY sezona')},
            'po_izvoru_aktivnih': {r[0]: r[1] for r in self.db.execute('SELECT izvor, COUNT(*) FROM proizvodi WHERE aktivna=1 GROUP BY izvor')},
        }
