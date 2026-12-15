"""Трајно одредиште снежне лабораторије: сервер ПИО (FTPS) или локална фасцикла.

Правила која важе за оба одредишта:
- изворни пакети се никад не преписују: исти назив са другачијим садржајем је грешка;
- свака датотека има пар <назив>.sha256 и сматра се потпуном тек кад се хеш
  прочитан са одредишта поклопи са маркером;
- пренос иде преко <назив>.part, па тек после провере добија прави назив;
- променљиве датотеке (база, јавни изводи) мењају се исто тако, уз проверу.
"""
import ftplib, hashlib, io, os, re, shutil, ssl
from pathlib import Path

IME = re.compile(r'[A-Za-z0-9_.-]+')
FASCIKLE = ('dnevni-proizvodi', 'rezultati-ulaz', 'baza', 'backup', 'logovi', 'javno', 'istorijska-arhiva', 'atlas')


def require(c, msg):
    if not c:
        raise RuntimeError(msg)


def digest(p):
    with Path(p).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _proveri_ime(folder, name):
    require(folder in FASCIKLE, 'Nepoznata fascikla odredista')
    require(IME.fullmatch(name) is not None and not name.startswith('.'), 'Neispravan naziv datoteke')


class Odrediste:
    """Заједничка логика; подкласе дају пет основних операција."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    # --- основне операције (подкласе) ---
    def names(self, folder): raise NotImplementedError
    def read_bytes(self, folder, name): raise NotImplementedError
    def write_stream(self, folder, name, fileobj): raise NotImplementedError
    def hash(self, folder, name): raise NotImplementedError
    def rename(self, folder, old, new): raise NotImplementedError
    def delete(self, folder, name): raise NotImplementedError

    # --- изведене операције ---
    def marker(self, folder, name):
        if name + '.sha256' not in self.names(folder):
            return None
        val = self.read_bytes(folder, name + '.sha256').decode('ascii', 'replace').split()
        require(bool(val) and re.fullmatch('[0-9a-f]{64}', val[0]) is not None, 'Neispravan marker ' + name)
        return val[0]

    def complete(self, folder, name, sha=None):
        """Потпуна датотека: постоји, има маркер и хеш одредишта = маркер (= sha ако је дат)."""
        _proveri_ime(folder, name)
        n = self.names(folder)
        if name not in n or name + '.sha256' not in n:
            return False
        m = self.marker(folder, name)
        if sha is not None and m != sha:
            return False
        return self.hash(folder, name) == m

    def retrieve(self, folder, name, target):
        _proveri_ime(folder, name)
        expected = self.marker(folder, name)
        require(expected is not None, 'Nedostaje marker ' + name)
        Path(target).write_bytes(self.read_bytes(folder, name))
        require(digest(target) == expected, 'Neispravan paket preuzet sa odredista: ' + name)
        return expected

    def _postavi(self, folder, name, p, sha):
        with Path(p).open('rb') as f:
            self.write_stream(folder, name + '.part', f)
        require(self.hash(folder, name + '.part') == sha, 'Neispravan prenos ' + name)
        if name in self.names(folder):
            self.delete(folder, name)
        self.rename(folder, name + '.part', name)

    def _postavi_marker(self, folder, name, sha):
        self.write_stream(folder, name + '.sha256.part', io.BytesIO((sha + '  ' + name + '\n').encode()))
        if name + '.sha256' in self.names(folder):
            self.delete(folder, name + '.sha256')
        self.rename(folder, name + '.sha256.part', name + '.sha256')

    def upload(self, folder, p, name=None):
        """Непроменљива датотека: ако већ постоји, мора бити иста; иначе грешка."""
        name = name or Path(p).name
        _proveri_ime(folder, name)
        sha = digest(p)
        n = self.names(folder)
        if name in n:
            require(self.hash(folder, name) == sha, 'Postojeca datoteka se razlikuje; ne prepisujem: ' + name)
        else:
            self._postavi(folder, name, p, sha)
        m = self.marker(folder, name) if name + '.sha256' in self.names(folder) else None
        if m is None:
            self._postavi_marker(folder, name, sha)
        else:
            require(m == sha, 'Marker se razlikuje: ' + name)
        require(self.complete(folder, name, sha), 'Prenos nije potvrdjen: ' + name)
        return sha

    def replace(self, folder, p, name=None):
        """Променљива датотека (база, јавни изводи): атомска замена уз проверу."""
        name = name or Path(p).name
        _proveri_ime(folder, name)
        sha = digest(p)
        if self.complete(folder, name, sha):
            return sha
        if name + '.sha256' in self.names(folder):
            self.delete(folder, name + '.sha256')
        self._postavi(folder, name, p, sha)
        self._postavi_marker(folder, name, sha)
        require(self.complete(folder, name, sha), 'Zamena nije potvrdjena: ' + name)
        return sha


class LokalnoOdrediste(Odrediste):
    """Фасцикла на диску: за тестове и за привремено одредиште у GitHub артефакту."""

    def __init__(self, root):
        self.root = Path(root)
        for f in FASCIKLE:
            (self.root / f).mkdir(parents=True, exist_ok=True)

    def _p(self, folder, name):
        p = self.root / folder / name
        require(p.parent.resolve() == (self.root / folder).resolve() and not p.is_symlink(), 'Neispravna putanja')
        return p

    def names(self, folder):
        return {x.name for x in (self.root / folder).iterdir() if x.is_file()}

    def read_bytes(self, folder, name):
        return self._p(folder, name).read_bytes()

    def write_stream(self, folder, name, fileobj):
        with self._p(folder, name).open('wb') as out:
            shutil.copyfileobj(fileobj, out, 1024 * 1024)

    def hash(self, folder, name):
        return digest(self._p(folder, name))

    def rename(self, folder, old, new):
        os.replace(self._p(folder, old), self._p(folder, new))

    def delete(self, folder, name):
        self._p(folder, name).unlink()


class FtpsOdrediste(Odrediste):
    """Сервер ПИО: explicit FTPS (AUTH TLS), провера сертификата и PROT P.

    Налог треба да буде посебан FTP налог са коренским директоријумом
    ван public_html (нпр. snezna-laboratorija/). Главни cPanel приступ се не користи.
    """

    def __init__(self, host, user, password, port=21, root='/', cafile=None):
        self.cfg = (host, user, password, int(port), root or '/')
        self.ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
        self._cache = {}

    def __enter__(self):
        host, user, password, port, root = self.cfg
        self.f = ftplib.FTP_TLS(context=self.ctx, timeout=120)
        self.f.connect(host, port)
        self.f.auth()
        self.f.login(user, password)
        self.f.prot_p()
        self.f.set_pasv(True)
        self.f.cwd(root)
        self.root = self.f.pwd()
        postoje = {Path(x.rstrip('/')).name for x in self.f.nlst()}
        for d in FASCIKLE:
            if d not in postoje:
                self.f.mkd(d)
        return self

    def __exit__(self, *a):
        try:
            self.f.quit()
        except Exception:
            self.f.close()

    def _cd(self, folder):
        require(folder in FASCIKLE, 'Nepoznata fascikla')
        self.f.cwd(self.root.rstrip('/') + '/' + folder)

    def names(self, folder):
        if folder not in self._cache:
            self._cd(folder)
            try:
                lst = self.f.nlst()
            except ftplib.error_perm as e:  # празан директоријум на неким серверима
                if str(e).startswith('550'):
                    lst = []
                else:
                    raise
            self._cache[folder] = {Path(x.rstrip('/')).name for x in lst}
        return set(self._cache[folder])

    def read_bytes(self, folder, name):
        self._cd(folder)
        buf = io.BytesIO()
        self.f.retrbinary('RETR ' + name, buf.write, blocksize=1024 * 1024)
        return buf.getvalue()

    def write_stream(self, folder, name, fileobj):
        self._cd(folder)
        self.f.storbinary('STOR ' + name, fileobj, blocksize=1024 * 1024)
        if folder in self._cache:  # попис се допуњује, без новог NLST после сваког преноса
            self._cache[folder].add(name)

    def hash(self, folder, name):
        self._cd(folder)
        h = hashlib.sha256()
        self.f.retrbinary('RETR ' + name, h.update, blocksize=1024 * 1024)
        return h.hexdigest()

    def rename(self, folder, old, new):
        self._cd(folder)
        self.f.rename(old, new)
        if folder in self._cache:
            self._cache[folder].discard(old)
            self._cache[folder].add(new)

    def delete(self, folder, name):
        self._cd(folder)
        self.f.delete(name)
        if folder in self._cache:
            self._cache[folder].discard(name)


def iz_okruzenja(lokalno=None):
    """Бира одредиште: локална фасцикла ако је задата, иначе FTPS из GitHub Secrets."""
    if lokalno:
        return LokalnoOdrediste(lokalno)
    vals = {k: os.environ.get(k, '').strip() for k in ('RAJAC_FTPS_HOST', 'RAJAC_FTPS_USER', 'RAJAC_FTPS_PASSWORD')}
    require(all(vals.values()), 'Server nije podesen: nedostaju RAJAC_FTPS_HOST, RAJAC_FTPS_USER ili RAJAC_FTPS_PASSWORD u GitHub Secrets')
    return FtpsOdrediste(vals['RAJAC_FTPS_HOST'], vals['RAJAC_FTPS_USER'], vals['RAJAC_FTPS_PASSWORD'],
                         port=os.environ.get('RAJAC_FTPS_PORT', '').strip() or 21,
                         root=os.environ.get('RAJAC_FTPS_ROOT', '').strip() or '/',
                         cafile=os.environ.get('RAJAC_FTPS_CAFILE', '').strip() or None)
