"""FTPS проба без интернета: локални FTPS сервер (pyftpdlib, TLS), сопствени сертификат.

Проверава: explicit TLS са провером сертификата и PROT P, одбијање непознатог сертификата,
SHA прочитан на одредишту, .part и атомску замену, одбијање тихог преписивања,
и цео оперативни ток (лажни Copernicus) са FTPS одредиштем, два пута без дупликата.
Покретање: python testovi/test_ftps.py   (потребно: pip install pyftpdlib pyopenssl)
"""
import datetime as dt, io, ipaddress, json, os, ssl, sys, tempfile, threading, time
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import TLS_FTPHandler
from pyftpdlib.servers import FTPServer
import logging
logging.getLogger('pyftpdlib').setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'operativni'))
sys.path.insert(0, str(ROOT / 'ulazi'))
sys.path.insert(0, str(ROOT / 'testovi'))
from odrediste import FtpsOdrediste  # noqa: E402


def sertifikat(d):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .sign(key, hashes.SHA256()))
    (d / 'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (d / 'key.pem').write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return d / 'cert.pem', d / 'key.pem'


def server(d, cert, key):
    home = d / 'ftp-koren'
    home.mkdir()
    auth = DummyAuthorizer()
    auth.add_user('laboratorija', 'test-lozinka', str(home), perm='elradfmw')

    class H(TLS_FTPHandler):
        pass
    H.authorizer = auth
    H.certfile = str(cert)
    H.keyfile = str(key)
    H.tls_control_required = True
    H.tls_data_required = True
    H.passive_ports = range(50000, 50100)
    srv = FTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, kwargs={'timeout': 0.2}, daemon=True).start()
    return srv, home


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        cert, key = sertifikat(td)
        srv, home = server(td, cert, key)
        port = srv.address[1]
        try:
            # непознат сертификат се одбија
            try:
                with FtpsOdrediste('localhost', 'laboratorija', 'test-lozinka', port):
                    pass
                raise AssertionError('nepoznat sertifikat je prihvacen')
            except ssl.SSLCertVerificationError:
                pass
            print('PASS TLS: nepoznat sertifikat odbijen')

            f = td / 'proba.txt'
            f.write_text('neosetljiva proba ' + time.strftime('%Y-%m-%d'))
            with FtpsOdrediste('localhost', 'laboratorija', 'test-lozinka', port, cafile=str(cert)) as d:
                assert d.f.sock.version() and isinstance(d.f.sock, ssl.SSLSocket)
                assert {'dnevni-proizvodi', 'baza', 'javno'} <= {p.name for p in home.iterdir()}
                sha = d.upload('logovi', f)
                assert (home / 'logovi/proba.txt.sha256').read_text().split()[0] == sha == d.hash('logovi', 'proba.txt')
                assert d.upload('logovi', f) == sha  # поновљено: без промене
                g = td / 'drugo' / 'proba.txt'
                g.parent.mkdir()
                g.write_text('drugi sadrzaj')
                try:
                    d.upload('logovi', g)
                    raise AssertionError('tiho prepisivanje')
                except RuntimeError as e:
                    assert 'ne prepisujem' in str(e)
                (home / 'logovi/novo.txt.part').write_bytes(b'prekinut prenos')
                d.upload('logovi', g, 'novo.txt')
                assert not (home / 'logovi/novo.txt.part').exists()
                d.replace('javno', g, 'status.json')
                d.replace('javno', f, 'status.json')
                assert (home / 'javno/status.json').read_bytes() == f.read_bytes()
                d.retrieve('javno', 'status.json', td / 'nazad.json')
            print('PASS FTPS: PROT P, SHA na odredistu, .part, atomska zamena, bez tihog prepisivanja')

            # цео ток преко FTPS-а
            import test_operativni as t
            import operativni as op
            os.environ.pop('RAJAC_PRIJEM_KLJUC', None)
            os.environ.update({'RAJAC_FTPS_HOST': 'localhost', 'RAJAC_FTPS_USER': 'laboratorija', 'RAJAC_FTPS_PASSWORD': 'test-lozinka',
                               'RAJAC_FTPS_PORT': str(port), 'RAJAC_FTPS_CAFILE': str(cert)})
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
            assert len(list((home / 'dnevni-proizvodi').glob('*.zip'))) == 2 and (home / 'baza/ledger.sqlite').is_file()
            assert json.loads((home / 'javno/status.json').read_text())['najnovije']['GFSC']['datum_proizvoda'] == '2026-12-01'
            print('PASS FTPS ceo tok: 2 nova proizvoda, ponovo 0 novih, provera 4 datoteke')

            # трајни пренос историјског пакета (стварни формат провере, синтетички садржај)
            sys.path.insert(0, str(ROOT / 'arhiva'))
            import cuvanje, hashlib
            pk = td / 'RAJAC-DNEVNI-SNEG-2016-2026.zip'
            pk.write_bytes(os.urandom(300_000))
            stari = cuvanje.otisci
            cuvanje.otisci = lambda: {**stari(), 'RAJAC-DNEVNI-SNEG-2016-2026': {'sha256': hashlib.sha256(pk.read_bytes()).hexdigest(), 'bajtova': pk.stat().st_size, 'red': None}}
            try:
                s1 = cuvanje.prenos('RAJAC-DNEVNI-SNEG-2016-2026', pk)
                s2 = cuvanje.prenos('RAJAC-DNEVNI-SNEG-2016-2026', pk)  # поновљено: без преписивања
                assert s1 == s2 and (home / 'istorijska-arhiva/RAJAC-DNEVNI-SNEG-2016-2026.zip.sha256').is_file()
                ok, tab = cuvanje.stanje_servera()
                assert not ok and [x for x in tab if x['na_serveru_ispravno']] == [{'naziv': 'RAJAC-DNEVNI-SNEG-2016-2026', 'na_serveru_ispravno': True}]
                lose = td / 'lose.zip'; lose.write_bytes(b'x' * 10)
                try:
                    cuvanje.prenos('RAJAC-DNEVNI-SNEG-2016-2026', lose)
                    raise AssertionError('neproveren paket prenet')
                except SystemExit:
                    pass
            finally:
                cuvanje.otisci = stari
            print('PASS FTPS trajni prenos istorijskog paketa: SHA sa servera, bez prepisivanja, stanje servera')

            # пресељење привременог одредишта (артефакт) на сервер, без поновног преузимања
            from odrediste import LokalnoOdrediste, FtpsOdrediste as F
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
            (loc / 'logovi' / 'bez-markera.txt').write_text('x')
            at = td / 'atlas-ist'; at.mkdir(); (at / 'sloj-2017-01-10-GFSC-qa1.png').write_bytes(b'\x89PNG proba')
            try:  # сервер већ има своју базу: ништа се не мења
                seli.seli(loc, F('localhost', 'laboratorija', 'test-lozinka', port, cafile=str(cert)), at, ispis=lambda *a, **k: None)
                raise AssertionError('preseljenje preko druge baze')
            except RuntimeError as e:
                assert 'druga bazu' in str(e) or 'drugu bazu' in str(e), e
            (home / 'seli').mkdir()
            nov = lambda: F('localhost', 'laboratorija', 'test-lozinka', port, root='/seli', cafile=str(cert))
            stari_srv = set()
            r = seli.seli(loc, nov(), at, ispis=lambda *a, **k: None)
            assert r['counts']['preneto'] > 5 and r['counts']['atlas_preneto'] == 1 and r['greske'] == ['logovi/bez-markera.txt: izvor bez ispravnog markera'], r
            import zipfile as _z
            assert _z.ZipFile(home / 'seli/atlas/atlas-2016-2017.zip').namelist() == ['sloj-2017-01-10-GFSC-qa1.png']
            assert len(list((home / 'seli/dnevni-proizvodi').glob('*.zip'))) == 3 and len(list((home / 'dnevni-proizvodi').glob('*.zip'))) == 2
            (loc / 'logovi' / 'bez-markera.txt').unlink()
            r2 = seli.seli(loc, nov(), at, ispis=lambda *a, **k: None)
            assert r2['status'] == 'success' and r2['counts'].get('vec_na_serveru', 0) > 5 and r2['counts']['atlas_vec_na_serveru'] == 1, r2
            os.environ['RAJAC_FTPS_ROOT'] = '/seli'
            os.chdir(td)
            try:
                r4 = op.rad('provera', ROOT / 'ulazi', None, katalog_fn=k2, s3f=lambda: s3b)
            finally:
                os.chdir(cwd)
            assert r4['status'] == 'success' and r4['counts'].get('provereno') >= 6, r4['counts']
            print('PASS FTPS preseljenje artefakta na server: SHA sa servera, bez brisanja, ponovljeno bez prenosa, provera na serveru')
        finally:
            srv.close_all()
    print('FTPS TESTOVI PROSLI')


if __name__ == '__main__':
    main()
