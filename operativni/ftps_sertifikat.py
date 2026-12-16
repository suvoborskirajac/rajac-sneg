"""Samo citanje: koji TLS sertifikat FTP server pokazuje na portu 21 (AUTH TLS).

Ne prijavljuje se, ne salje lozinku, ne koristi tajne. Ispisuje ime u sertifikatu
i da li prolazi proveru za dato ime, da bi RAJAC_FTPS_HOST bio upisan tacno.
Upotreba: python operativni/ftps_sertifikat.py ftp.piorajac.rs [drugo.ime ...]
"""
import socket
import ssl
import sys


def citaj(sock):
    odg = b''
    while True:
        deo = sock.recv(4096)
        if not deo:
            break
        odg += deo
        linije = odg.decode('latin-1').splitlines()
        if linije and len(linije[-1]) >= 4 and linije[-1][3] == ' ' and odg.endswith(b'\n'):
            break
    return odg.decode('latin-1').strip()


def proveri(host, port=21):
    s = socket.create_connection((host, port), timeout=30)
    print('POZDRAV', citaj(s).splitlines()[-1][:80])
    s.sendall(b'AUTH TLS\r\n')
    print('AUTH TLS', citaj(s)[:80])
    # prvo bez provere imena, samo da procitamo sertifikat
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    t = ctx.wrap_socket(s, server_hostname=host)
    c = t.getpeercert()
    t.close()
    subj = dict(x[0] for x in c.get('subject', ()))
    san = [v for k, v in c.get('subjectAltName', ()) if k == 'DNS']
    print('SERTIFIKAT CN', subj.get('commonName'), 'SAN', san[:12], 'vazi do', c.get('notAfter'))
    return san or [subj.get('commonName')]


def pun_test(host, port=21):
    s = socket.create_connection((host, port), timeout=30)
    citaj(s)
    s.sendall(b'AUTH TLS\r\n')
    citaj(s)
    try:
        ssl.create_default_context().wrap_socket(s, server_hostname=host).close()
        print('PASS', host, 'TLS sa proverom sertifikata i imena')
        return True
    except ssl.SSLError as e:
        print('NE PROLAZI', host, type(e).__name__, str(e)[:120])
        return False


if __name__ == '__main__':
    imena = sys.argv[1:] or ['ftp.piorajac.rs']
    kandidati = []
    for h in imena:
        print('==', h)
        try:
            kandidati += proveri(h)
            pun_test(h)
        except Exception as e:  # mrezna greska
            print('GRESKA', h, type(e).__name__, str(e)[:120])
    for k in dict.fromkeys(x for x in kandidati if x and '*' not in x):
        if k not in imena:
            print('== ime iz sertifikata', k)
            try:
                pun_test(k)
            except Exception as e:
                print('GRESKA', k, type(e).__name__, str(e)[:120])
