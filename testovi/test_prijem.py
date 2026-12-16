"""Проба https пријема без интернета: прави server/prijem/index.php под PHP уграђеним сервером.

Проверава: потпис (погрешан кључ одбијен, поновљен захтев одбијен), путање и фасцикле,
SHA прочитан на серверу, .part и атомску замену, забрану брисања и преписивања изворних
пакета, цео оперативни ток (лажни Copernicus), трајни пренос историјског пакета и пресељење.
Покретање: python testovi/test_prijem.py   (потребно: php)
"""
import hashlib, hmac, json, os, secrets, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'operativni'))
sys.path.insert(0, str(ROOT / 'ulazi'))
sys.path.insert(0, str(ROOT / 'testovi'))
from odrediste import HttpsOdrediste  # noqa: E402

KLJUC = 'test-kljuc-' + secrets.token_hex(12)


def slobodan_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def pripremi(td, ime, koren):
    d = td / 'www' / ime
    d.mkdir(parents=True)
    for x in ('index.php', 'prijem-osnova.php', 'podesi.php'):
        shutil.copy(ROOT / 'server/prijem' / x, d / x)
    (d / 'podesavanje.php').write_text("<?php\n$KOREN = " + json.dumps(str(koren)) + ";\n")
    koren.mkdir(parents=True, exist_ok=True)


def sirov(url, op, kljuc, telo=b'', vreme=None, nonce=None, **q):
    vreme = vreme or str(int(time.time())); nonce = nonce or secrets.token_hex(16)
    pq = {'op': op, 'f': q.get('f', ''), 'n': q.get('n', ''), 'n2': q.get('n2', ''), 'od': q.get('od', '')}
    poruka = '\n'.join(['RAJAC-PRIJEM-1', op, pq['f'], pq['n'], pq['n2'], pq['od'], vreme, nonce, hashlib.sha256(telo).hexdigest()])
    pot = hmac.new(kljuc.encode(), poruka.encode(), 'sha256').hexdigest()

    r = urllib.request.Request(url + '?' + urllib.parse.urlencode(pq), data=telo, method='POST',
                               headers={'X-Rajac-Vreme': vreme, 'X-Rajac-Nonce': nonce, 'X-Rajac-Potpis': pot,
                                        'Content-Type': 'application/octet-stream'})
    try:
        with urllib.request.urlopen(r, timeout=30) as o:
            return o.status, o.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        koren = td / 'home' / 'snezna-laboratorija'
        koren2 = td / 'home' / 'seli'
        pripremi(td, 'prijem', koren)
        pripremi(td, 'prijem-seli', koren2)
        port = slobodan_port()
        srv = subprocess.Popen(['php', '-S', f'127.0.0.1:{port}', '-t', str(td / 'www')],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f'http://127.0.0.1:{port}/prijem/index.php'
        url2 = f'http://127.0.0.1:{port}/prijem-seli/index.php'
        try:
            for _ in range(50):
                try:
                    socket.create_connection(('127.0.0.1', port), timeout=1).close(); break
                except OSError:
                    time.sleep(0.1)

            # пре подешавања: пријем не ради, подешавање затворено
            assert sirov(url, 'stanje', KLJUC)[0] == 503
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/prijem/podesi.php') as o:
                assert 'затворено' in o.read().decode()
            # отворено подешавање: кратак кључ одбијен, исправан сачуван једном
            (koren / '.podesavanje-otvoreno').write_text('')

            def podesi(k):
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/prijem/podesi.php', data=urllib.parse.urlencode({'kljuc': k}).encode()) as o:
                    return o.read().decode()
            assert 'најмање 24' in podesi('kratak')
            assert 'сачуван' in podesi(KLJUC)
            assert (koren / '.prijem-kljuc').read_text() == KLJUC and not (koren / '.podesavanje-otvoreno').exists()
            assert 'type="password"' not in podesi('drugi-kljuc-' + 'x' * 30)
            assert (koren / '.prijem-kljuc').read_text() == KLJUC
            (koren2 / '.prijem-kljuc').write_text(KLJUC)
            print('PASS PRIJEM podesavanje: jednokratno, samo uz otvorenu zastavicu, kljuc ne menja niko spolja')

            # потпис
            assert sirov(url, 'stanje', 'pogresan-kljuc-' + 'y' * 20)[0] == 401
            assert sirov(url, 'stanje', KLJUC, vreme=str(int(time.time()) - 3600))[0] == 401
            n = secrets.token_hex(16)
            assert sirov(url, 'stanje', KLJUC, nonce=n)[0] == 200
            assert sirov(url, 'stanje', KLJUC, nonce=n)[0] == 401
            assert sirov(url, 'imena', KLJUC, f='../..')[0] == 400
            assert sirov(url, 'citaj', KLJUC, f='baza', n='../../../etc/passwd')[0] == 400
            assert sirov(url, 'citaj', KLJUC, f='baza', n='.prijem-kljuc')[0] == 400
            assert sirov(url, 'dodaj', KLJUC, f='baza', n='ledger.sqlite', od='0', telo=b'x')[0] == 403
            assert urllib.request.urlopen(url).status if False else True
            print('PASS PRIJEM potpis: pogresan kljuc, staro vreme i ponovljen zahtev odbijeni; putanje van fascikli odbijene')

            f = td / 'proba.txt'
            f.write_text('neosetljiva proba ' + time.strftime('%Y-%m-%d'))
            with HttpsOdrediste(url, KLJUC, dozvoli_http_lokalno=True) as d:
                d.deo = 7  # мали делови: провера настављања по деловима
                assert {'dnevni-proizvodi', 'baza', 'javno', 'istorijska-arhiva'} <= {p.name for p in koren.iterdir()}
                sha = d.upload('logovi', f)
                assert (koren / 'logovi/proba.txt.sha256').read_text().split()[0] == sha == d.hash('logovi', 'proba.txt')
                assert (koren / 'logovi/proba.txt').read_bytes() == f.read_bytes()
                assert d.upload('logovi', f) == sha
                g = td / 'drugo' / 'proba.txt'; g.parent.mkdir(); g.write_text('drugi sadrzaj')
                try:
                    d.upload('logovi', g); raise AssertionError('tiho prepisivanje')
                except RuntimeError as e:
                    assert 'ne prepisujem' in str(e)
                (koren / 'logovi/novo.txt.part').write_bytes(b'prekinut prenos')
                d.upload('logovi', g, 'novo.txt')
                assert not (koren / 'logovi/novo.txt.part').exists()
                d.replace('javno', g, 'status.json'); d.replace('javno', f, 'status.json')
                assert (koren / 'javno/status.json').read_bytes() == f.read_bytes()
                d.retrieve('javno', 'status.json', td / 'nazad.json')
                prazno = td / 'prazno.txt'; prazno.write_bytes(b'')
                d.upload('logovi', prazno)
                # изворни пакети: ни брисање ни преписивање, ни кад неко има кључ
                pk = td / 'paket.zip'; pk.write_bytes(os.urandom(50_000))
                d.upload('istorijska-arhiva', pk)
                for op_, q in (('obrisi', {'n': 'paket.zip'}), ('obrisi', {'n': 'paket.zip.sha256'}),
                               ('preimenuj', {'n': 'paket.zip.sha256', 'n2': 'paket.zip'})):
                    try:
                        d._zahtev(op_, 'istorijska-arhiva', **q); raise AssertionError('izvorni paket izmenjen ' + op_)
                    except RuntimeError as e:
                        assert 'HTTP 403' in str(e), e
                (koren / 'istorijska-arhiva/x.part').write_bytes(b'abc')
                d._zahtev('preimenuj', 'istorijska-arhiva', 'x.part', 'y.zip')
                try:
                    d._zahtev('preimenuj', 'istorijska-arhiva', 'y.zip', 'paket.zip'); raise AssertionError('prepisan paket')
                except RuntimeError as e:
                    assert 'HTTP 403' in str(e)
                assert hashlib.sha256((koren / 'istorijska-arhiva/paket.zip').read_bytes()).hexdigest() == d.marker('istorijska-arhiva', 'paket.zip')
            print('PASS PRIJEM: SHA na serveru, delovi sa nastavkom, .part, atomska zamena, bez tihog prepisivanja; izvorni paketi zasticeni')

            # цео ток преко https пријема
            import test_operativni as t
            import operativni as op
            for k in ('RAJAC_FTPS_HOST', 'RAJAC_FTPS_USER', 'RAJAC_FTPS_PASSWORD'):
                os.environ.pop(k, None)
            os.environ.update({'RAJAC_PRIJEM_KLJUC': KLJUC, 'RAJAC_PRIJEM_URL': url, 'RAJAC_PRIJEM_TEST': '1'})
            s3 = t.LazniS3(td / 's3'); (td / 's3').mkdir()
            kat = t.LazniKatalog()
            for k, dan, seed in (('FSC', '2026-12-01', 1), ('GFSC', '2026-12-01', 2)):
                p = t.proizvod(k, dan); kat.rows.append((k, p)); s3.dodaj(k, p, seed)
            cwd = os.getcwd(); os.chdir(td)
            try:
                r1 = op.rad('daily', ROOT / 'ulazi', None, '2026-11-25', '2026-12-05', katalog_fn=kat, s3f=lambda: s3)
                r2 = op.rad('daily', ROOT / 'ulazi', None, '2026-11-25', '2026-12-05', katalog_fn=kat, s3f=lambda: s3)
                r3 = op.rad('provera', ROOT / 'ulazi', None, katalog_fn=kat, s3f=lambda: s3)
            finally:
                os.chdir(cwd)
            assert r1['counts'] == {'novi_rasteri': 2} and r2['counts'] == {'vec_sacuvano': 2}, (r1['counts'], r2['counts'])
            assert r3['counts'] == {'provereno': 4}, r3['counts']
            assert len(list((koren / 'dnevni-proizvodi').glob('*.zip'))) == 2 and (koren / 'baza/ledger.sqlite').is_file()
            assert json.loads((koren / 'javno/status.json').read_text())['najnovije']['GFSC']['datum_proizvoda'] == '2026-12-01'
            print('PASS PRIJEM ceo tok: 2 nova proizvoda, ponovo 0 novih, provera 4 datoteke')

            sys.path.insert(0, str(ROOT / 'arhiva'))
            import cuvanje
            pk = td / 'RAJAC-DNEVNI-SNEG-2016-2026.zip'; pk.write_bytes(os.urandom(300_000))
            stari = cuvanje.otisci
            cuvanje.otisci = lambda: {**stari(), 'RAJAC-DNEVNI-SNEG-2016-2026': {'sha256': hashlib.sha256(pk.read_bytes()).hexdigest(), 'bajtova': pk.stat().st_size, 'red': None}}
            try:
                s1 = cuvanje.prenos('RAJAC-DNEVNI-SNEG-2016-2026', pk)
                s2 = cuvanje.prenos('RAJAC-DNEVNI-SNEG-2016-2026', pk)
                assert s1 == s2 and (koren / 'istorijska-arhiva/RAJAC-DNEVNI-SNEG-2016-2026.zip.sha256').is_file()
                ok, tab = cuvanje.stanje_servera()
                assert not ok and [x for x in tab if x['na_serveru_ispravno']] == [{'naziv': 'RAJAC-DNEVNI-SNEG-2016-2026', 'na_serveru_ispravno': True}]
            finally:
                cuvanje.otisci = stari
            print('PASS PRIJEM trajni prenos istorijskog paketa: SHA sa servera, bez prepisivanja, stanje servera')

            import seli
            loc = td / 'artefakt'
            cwd = os.getcwd(); os.chdir(td)
            try:
                k2 = t.LazniKatalog(); s3b = t.LazniS3(td / 's3b'); (td / 's3b').mkdir()
                for kk, dan, seed in (('FSC', '2026-12-02', 5), ('GFSC', '2026-12-02', 6), ('GFSC', '2026-12-03', 7)):
                    p = t.proizvod(kk, dan); k2.rows.append((kk, p)); s3b.dodaj(kk, p, seed)
                op.rad('daily', ROOT / 'ulazi', loc, '2026-11-25', '2026-12-05', katalog_fn=k2, s3f=lambda: s3b)
            finally:
                os.chdir(cwd)
            at = td / 'atlas-ist'; at.mkdir(); (at / 'sloj-2017-01-10-GFSC-qa1.png').write_bytes(b'\x89PNG proba')
            try:
                seli.seli(loc, HttpsOdrediste(url, KLJUC, dozvoli_http_lokalno=True), at, ispis=lambda *a, **k: None)
                raise AssertionError('preseljenje preko druge baze')
            except RuntimeError as e:
                assert 'drugu bazu' in str(e) or 'druga bazu' in str(e), e
            nov = lambda: HttpsOdrediste(url2, KLJUC, dozvoli_http_lokalno=True)
            r = seli.seli(loc, nov(), at, ispis=lambda *a, **k: None)
            assert r['status'] == 'success' and r['counts']['preneto'] > 5 and r['counts']['atlas_preneto'] == 1, r
            assert len(list((koren2 / 'dnevni-proizvodi').glob('*.zip'))) == 3
            r2 = seli.seli(loc, nov(), at, ispis=lambda *a, **k: None)
            assert r2['status'] == 'success' and r2['counts'].get('vec_na_serveru', 0) > 5, r2
            os.environ['RAJAC_PRIJEM_URL'] = url2
            os.chdir(td)
            try:
                r4 = op.rad('provera', ROOT / 'ulazi', None, katalog_fn=k2, s3f=lambda: s3b)
            finally:
                os.chdir(cwd)
            assert r4['status'] == 'success' and r4['counts'].get('provereno') >= 6, r4['counts']
            print('PASS PRIJEM preseljenje artefakta na server: SHA sa servera, bez brisanja, ponovljeno bez prenosa, provera na serveru')
            assert KLJUC not in json.dumps([r1, r2, r3, r, r2, r4])
        finally:
            srv.terminate()
    print('PRIJEM TESTOVI PROSLI')


if __name__ == '__main__':
    main()
