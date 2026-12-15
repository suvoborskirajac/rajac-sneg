"""РАЈАЦ — дигитална истраживачка лабораторија снежног покривача: оперативни ток.

Режими
  katalog   само попис OData каталога (FSC, GFSC, SP), без преузимања;
  backfill  попис и обрада целог оперативног периода од 1.9.2026. (или --from-date/--to-date);
            бележи и производе који су нестали из каталога;
  daily     последњих 30 дана (накнадно објављени и ревидирани FSC/GFSC) и сви годишњи SP
            од почетка оперативног периода; сезона се одређује сама (1.9–31.8);
  provera   дубља провера одредишта: свака датотека из књиге постоји и има исправан SHA-256;
  istorija  увоз већ обрађене историјске архиве (istorija-*.jsonl) у јединствену базу.

Изворни растери се не стављају у Git. Трајно чување: сервер ПИО (FTPS) или, док сервер
није спреман, привремено одредиште у GitHub артефакту (--lokalno).
Ауторско: Claude по налогу управљача, на основу кандидата v2 (ChatGPT). Децембар 2026.
"""
import argparse, hashlib, json, os, re, shutil, sys, tempfile, zipfile
from pathlib import Path
from datetime import datetime, date, timedelta, timezone
from urllib.parse import urljoin, urlparse
from collections import Counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'analiza'))
from odrediste import iz_okruzenja, digest, require  # noqa: E402
from ledger import Ledger, GOTOVO, sada, sezona  # noqa: E402

OPERATIVNI_POCETAK = date(2026, 9, 1)
POVRSINA_PIO_HA = 1768.23
PROVERA_UNAZAD_DANA = 30
ODATA = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
DATASETS = {
    'FSC': 'clms_wsi_fractional-snow-cover_europe_utm_20m_daily_v2',
    'GFSC': 'clms_wsi_gap-filled-fractional-snow-cover_europe_utm_60m_daily_v1',
    'SP': 'clms_wsi_snow-phenology-s2_europe_utm_20m_yearly_v1',
}
# Верзије за које су QA правила проверена у историјској анализи. Нова верзија се архивира,
# али анализа остаје блокирана док се не провери њен ATBD/PUM.
PROVERENE_VERZIJE = {'FSC': '_V200', 'GFSC': '_V102', 'SP': '_V100'}
AOI = 'POLYGON((20.10 44.04,20.35 44.04,20.35 44.24,20.10 44.24,20.10 44.04))'
LIMIT_BAJTOVA = 12_000_000_000
ATTR = ('Contains modified European Union Copernicus Land Monitoring Service information. '
        'Produced with funding by the European Union. Spatial subset in native resolution; '
        'source: https://land.copernicus.eu/ ; https://dataspace.copernicus.eu/ .\n')


def secret(k):
    v = os.environ.get(k, '').strip()
    require(bool(v) and not any(c.isspace() for c in v), 'Nedostaje ili nije ispravan ' + k)
    return v


def pack(root, out):
    """Детерминистички ZIP (исти садржај -> исти SHA-256)."""
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(root.rglob('*')):
            if p.is_file():
                info = zipfile.ZipInfo(p.relative_to(root).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, p.read_bytes(), compresslevel=6)
        info = zipfile.ZipInfo('IZVOR.txt', date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, ATTR, compresslevel=6)
    with zipfile.ZipFile(out) as z:
        require(z.testzip() is None, 'Neispravan ZIP')


# ---------------------------------------------------------------- каталог
def catalog(start, end, kinds=('FSC', 'GFSC', 'SP'), session=None):
    """Комплетан попис производа плочице T34TDP са ContentDate/Start у [start, end)."""
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    if session is None:
        session = requests.Session()
        session.mount('https://', HTTPAdapter(max_retries=Retry(total=4, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504])))
    out = []
    for kind in kinds:
        query = ("Attributes/OData.CSC.StringAttribute/any(a:a/Name eq 'datasetIdentifier' and a/OData.CSC.StringAttribute/Value eq '"
                 + DATASETS[kind] + "') and "
                 f"OData.CSC.Intersects(area=geography'SRID=4326;{AOI}') and "
                 f"ContentDate/Start ge {start}T00:00:00.000Z and ContentDate/Start lt {end}T00:00:00.000Z")
        params = {'$filter': query, '$count': 'true', '$top': 200, '$orderby': 'ContentDate/Start asc'}
        nxt, visited, rows, count = ODATA, set(), {}, None
        while nxt:
            require(urlparse(nxt).hostname == urlparse(ODATA).hostname and nxt not in visited, 'Neispravna paginacija kataloga')
            visited.add(nxt)
            r = session.get(nxt, params=params, timeout=120)
            r.raise_for_status()
            d = r.json()
            if count is None:
                count = d.get('@odata.count')
            for p in d.get('value', []):
                rows[p['Id']] = p
            nxt = urljoin(ODATA, d['@odata.nextLink']) if d.get('@odata.nextLink') else None
            params = None
        require(count is None or len(rows) == int(count), f'Nepotpun katalog {kind}: {len(rows)} od {count}')
        for p in rows.values():
            if '_T34TDP_' not in p.get('Name', ''):
                continue
            require(re.fullmatch(r'[A-Za-z0-9_.-]+', p['Name']) is not None, 'Neispravan naziv proizvoda')
            for f in ('Id', 'ModificationDate', 'S3Path', 'ContentDate'):
                require(bool(p.get(f)), f'Katalog ne vraca {f}')
            out.append((kind, p))
    out.sort(key=lambda kp: (kp[1]['ContentDate']['Start'], kp[1]['Name'], kp[1]['ModificationDate']))
    return out


def identity(p):
    """Непроменљив кључ каталошке ревизије; ревидиран производ истог назива добија нови кључ."""
    key = json.dumps({k: p.get(k) for k in ('Id', 'Name', 'ModificationDate', 'S3Path', 'ContentDate')}, sort_keys=True, separators=(',', ':'))
    return p['Name'] + '--' + hashlib.sha256(key.encode()).hexdigest()[:24]


# ---------------------------------------------------------------- обрада једног производа
def s3_klijent():
    import boto3
    from botocore.config import Config
    return boto3.client('s3', endpoint_url='https://eodata.dataspace.copernicus.eu',
                        aws_access_key_id=secret('CDSE_ACCESS_KEY'), aws_secret_access_key=secret('CDSE_SECRET_KEY'),
                        region_name='default',
                        config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}, connect_timeout=30,
                                      read_timeout=120, retries={'max_attempts': 4, 'mode': 'standard'}))


def preuzmi_i_iseci(s3, kind, p, tmp, inputs, bounds, brojac):
    from preuzmi_sezonu import crop, LAYERS
    name = p['Name']
    root = tmp / 'data'
    root.mkdir()
    prefix = p['S3Path'].removeprefix('s3://').lstrip('/').removeprefix('eodata/').rstrip('/')
    require(prefix.startswith('CLMS/') and prefix.endswith('/' + name), 'Neocekivana S3 putanja')
    manifest = []
    for layer in LAYERS[kind]:
        fn = name + '_' + layer
        key = prefix + '/' + fn
        raw, dst = tmp / fn, root / fn
        info = s3.head_object(Bucket='eodata', Key=key)
        size = info['ContentLength']
        brojac['source_bytes'] += size
        require(brojac['source_bytes'] <= LIMIT_BAJTOVA, 'Limit 12 GB po pokretanju')
        s3.download_file('eodata', key, str(raw))
        require(raw.stat().st_size == size, 'Nepotpuna datoteka sa S3')
        rec = {'datoteka': fn, 's3_putanja': key, 'velicina_originala': size, 'sha256_originala': digest(raw), 'etag': info.get('ETag')}
        if layer.endswith('.tif'):
            rec.update(crop(raw, dst, kind, bounds))
        else:
            shutil.copy2(raw, dst)
        rec['sha256_izlaza'] = digest(dst)
        manifest.append(rec)
        raw.unlink()
    (root / 'manifest.json').write_text(json.dumps({'proizvod': kind, 'katalog': p, 'granica_sha256': digest(inputs / 'granica_radna.geojson'),
                                                    'slojevi': manifest}, ensure_ascii=False, indent=2), encoding='utf-8')
    return root


ALGORITAM_DATOTEKE = ('analiza_proizvoda.py', 'analiza_sp.py', 'atlas_boje.py')


def analiziraj(raw, boundary, out, product_key, karte=True):
    with zipfile.ZipFile(raw) as z:
        vrsta = json.loads(z.read('manifest.json'))['proizvod']
    if vrsta == 'SP':
        from analiza_sp import run as analyze
    else:
        from analiza_proizvoda import run as analyze
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        result = analyze(raw, boundary, d, karte=karte)
        files = {p.name: digest(p) for p in sorted(d.iterdir()) if p.is_file()}
        (d / 'manifest_analize.json').write_text(json.dumps({
            'schema_version': 1, 'product_key': product_key, 'source_zip': raw.name, 'source_sha256': digest(raw),
            'algorithm_sha256': algoritam(dug=True), 'files': files}, ensure_ascii=False, indent=2), encoding='utf-8')
        pack(d, out)
    return result


def algoritam(dug=False):
    """Отисак алгоритма: анализа FSC/GFSC, анализа SP, класе карата и слојева атласа.
    Свака промена покреће поновну анализу из сачуваних пакета (без поновног преузимања)."""
    h = hashlib.sha256()
    for ime in ALGORITAM_DATOTEKE:
        h.update(ime.encode() + b'\0' + bytes.fromhex(digest(HERE.parent / 'analiza' / ime)))
    h.update(b'atlas.py\0' + bytes.fromhex(digest(HERE / 'atlas.py')))
    return h.hexdigest() if dug else h.hexdigest()[:16]


def obradi(kind, p, key, rec, dest, led, s3f, inputs, bounds, brojac, novi_mapovi):
    """Враћа ознаку исхода. Изузетак = непотпун производ (бележи се, остали се настављају)."""
    alg = algoritam()
    zipname = key + '.zip'
    statname = key + '--qa-' + alg + '.zip'
    odblokirano = rec is not None and rec['stanje'] == 'blokirana_verzija' and kind in PROVERENE_VERZIJE and p['Name'].endswith(PROVERENE_VERZIJE[kind])
    # 'bez_analize' = SP сачуван пре него што је лабораторија добила SP анализу: сада се анализира из сачуваног пакета
    if rec is not None and rec['stanje'] in GOTOVO and rec['stanje'] != 'bez_analize' and not odblokirano \
            and (rec['algoritam'] == alg or rec['stanje'] != 'arhivirano'):
        if zipname in dest.names('dnevni-proizvodi') and zipname + '.sha256' in dest.names('dnevni-proizvodi'):
            return 'vec_sacuvano'
        led.azuriraj(key, stanje='nedostaje')  # датотека нестала са одредишта: поново из S3
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        out = tmp / zipname
        ishod = None
        if dest.complete('dnevni-proizvodi', zipname, rec['sirovi_sha'] if rec is not None and rec['sirovi_sha'] else None):
            dest.retrieve('dnevni-proizvodi', zipname, out)
            ishod = 'ponovna_analiza'
        else:
            require(brojac['novi_rasteri'] < brojac['limit'], 'LIMIT')
            root = preuzmi_i_iseci(s3f(), kind, p, tmp, inputs, bounds, brojac)
            pack(root, out)
            dest.upload('dnevni-proizvodi', out)
            ishod = 'novi_rasteri'
        sha = digest(out)
        led.azuriraj(key, sirovi_zip=zipname, sirovi_sha=sha, sirovi_bajtova=out.stat().st_size, greska=None)
        if not p['Name'].endswith(PROVERENE_VERZIJE[kind]):
            led.azuriraj(key, stanje='blokirana_verzija', greska='Nepotvrdjena verzija QA; raster sacuvan, analiza blokirana')
            return 'blokirana_verzija'
        stat = tmp / statname
        result = analiziraj(out, inputs / 'granica_radna.geojson', stat, key)
        import atlas
        result['oznaka'] = atlas.oznaka(p['Name'], key)
        result['atlas'] = atlas.slojevi_iz_analize(stat, result['datum_proizvoda'], kind, novi_mapovi, p['Name'], key)
        result['karte'] = atlas.karte_iz_analize(stat, result['datum_proizvoda'], kind, novi_mapovi, p['Name'], key)
        dest.upload('rezultati-ulaz', stat)
        led.azuriraj(key, analiza_zip=statname, analiza_sha=digest(stat), algoritam=alg,
                     statistika=json.dumps(result, ensure_ascii=False, allow_nan=False), stanje='arhivirano')
        return ishod if ishod == 'novi_rasteri' else 'nove_analize'


# ---------------------------------------------------------------- јавни изводи
def javni_izvodi(led, dest, end, status, izvestaj, novi_mapovi):
    """Изведени резултати и JSON интерфејс (API.md); оригинални растери остају приватни."""
    import izvodi, dijagnostika
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        agg = td / 'agg'
        agg.mkdir()
        diag = {}

        def dfn():
            diag.update(dijagnostika.napravi(led, izvestaj))
            return diag
        izvodi.napravi(led, end, status, izvestaj, agg, td, dijagnostika_fn=dfn)
        for f in sorted(agg.iterdir()):
            dest.replace('javno', f, f.name)
        for f in sorted(Path(novi_mapovi).iterdir()):  # карте и слојеви атласа настали у овом извршењу
            dest.replace('javno', f, f.name)
    izvestaj['dijagnostika'] = {'nivo': diag.get('nivo'), 'nalazi': [n['kod'] for n in diag.get('nalazi', [])]}
    for n in diag.get('nalazi', []):  # у јавни лог: само кодови, бројеви и називи производа
        print('DIJAGNOSTIKA', n['nivo'], n['kod'], n.get('broj'), '|', '; '.join(map(str, n.get('primeri') or [])), flush=True)
    return diag


# ---------------------------------------------------------------- књига на одредишту
def ucitaj_knjigu(dest, local, vrati=None):
    if vrati:
        require(re.fullmatch(r'\d{8}', vrati) is not None, 'Neispravan datum rezervne kopije')
        dest.retrieve('backup', f'ledger-{vrati}.sqlite', local)
        Ledger(local).close()  # провера целовитости
        dest.replace('baza', local, 'ledger.sqlite')
        print('BAZA VRACENA IZ REZERVE', vrati, flush=True)
    elif 'ledger.sqlite' in dest.names('baza'):
        dest.retrieve('baza', 'ledger.sqlite', local)
    else:
        require('ledger.sqlite.sha256' not in dest.names('baza'), 'Baza nedostaje, a marker postoji; vratiti iz rezerve')
        print('NOVA BAZA (prvo pokretanje na ovom odredistu)', flush=True)
    return Ledger(local)


def sacuvaj_knjigu(led, dest, local):
    led.db.commit()
    snap = Path(str(local) + '.snap')
    if snap.exists():
        snap.unlink()
    led.db.execute('VACUUM INTO ?', (str(snap),))
    dest.replace('baza', snap, 'ledger.sqlite')
    dest.replace('backup', snap, 'ledger-' + datetime.now(timezone.utc).strftime('%Y%m%d') + '.sqlite')
    snap.unlink()


def uvoz_istorije(led, dest, folder, counts, failed, novi_mapovi=None):
    """Уписује обрађену историјску архиву (istorija-*.jsonl и пакете анализа) у јединствену базу."""
    redovi = 0
    for jl in sorted(folder.glob('istorija-*.jsonl')):
        poslato = set()
        for line in jl.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            redovi += 1
            rec = led.get(r['kljuc'])
            if rec is not None and rec['stanje'] == 'arhivirano' and rec['algoritam'] == r['algoritam'] and rec['analiza_sha'] == r['analiza_sha']:
                counts['istorija_vec_upisano'] += 1
                continue
            try:
                if r['analiza_zip'] not in poslato:
                    z = folder / r['analiza_zip']
                    require(digest(z) == r['analiza_sha'], 'SHA paketa analiza')
                    if not dest.complete('rezultati-ulaz', r['analiza_zip'], r['analiza_sha']):
                        dest.upload('rezultati-ulaz', z)
                    poslato.add(r['analiza_zip'])
                led.videno(r['kljuc'], r['vrsta'], r['katalog'], izvor='istorijski')
                led.azuriraj(r['kljuc'], sirovi_zip=r['sirovi_zip'], sirovi_sha=r['sirovi_sha'], sirovi_bajtova=r['sirovi_bajtova'],
                             analiza_zip=r['analiza_zip'], analiza_sha=r['analiza_sha'], algoritam=r['algoritam'],
                             statistika=json.dumps(r['statistika'], ensure_ascii=False, allow_nan=False), stanje='arhivirano', greska=None)
                counts['istorija_upisano'] += 1
            except Exception as e:
                failed.append({'product': r['katalog']['Name'], 'type': type(e).__name__, 'poruka': str(e)[:160]})
        led.db.commit()
    require(redovi > 0, 'Nema istorija-*.jsonl u ' + str(folder))
    # карте и слојеви годишње фенологије (SP): мало датотека, иду директно у javno/
    if novi_mapovi is not None:
        for f in sorted(folder.glob('sp-javno/*.png')):
            require(re.fullmatch(r'(karta|sloj)-\d{4}-09-01-SP-P1Y-V\d{3}-[0-9a-f]{8}-(scd|sco|scm|qa)\.png', f.name) is not None, 'Neocekivana datoteka ' + f.name)
            shutil.copyfile(f, Path(novi_mapovi) / f.name)
            counts['istorija_sp_slike'] += 1
    return 'partial' if failed else 'success'


# ---------------------------------------------------------------- режими
def granica(inputs):
    from shapely.geometry import shape
    from shapely.ops import transform
    from pyproj import Transformer
    g = shape(json.loads((inputs / 'granica_radna.geojson').read_text())['features'][0]['geometry'])
    q = transform(Transformer.from_crs(4326, 32634, always_xy=True).transform, g)
    # потврђена GIS површина ПИО: 1.768,23 ha (ПИО РАЈАЦ.kmz, „Граница заштићеног предела“; видети granica_meta.json)
    require(q.is_valid and abs(q.area / 10000 - POVRSINA_PIO_HA) < 0.05, 'Neispravna granica: povrsina se ne slaze sa potvrdjenom GIS povrsinom')
    return q.buffer(1000).bounds


def interval(mode, from_date, to_date):
    today = datetime.now(timezone.utc).date()
    if from_date:
        start = date.fromisoformat(from_date)
    elif mode == 'daily':  # накнадно објављени и ревидирани производи претходних 30 дана
        start = max(OPERATIVNI_POCETAK, today - timedelta(days=PROVERA_UNAZAD_DANA))
    else:
        start = OPERATIVNI_POCETAK
    end = date.fromisoformat(to_date) if to_date else today + timedelta(days=1)
    require(OPERATIVNI_POCETAK <= start < end <= today + timedelta(days=1), 'Van operativnog perioda; kraj je iskljuciv')
    return start, end


def rad(mode, inputs, lokalno=None, from_date=None, to_date=None, limit=400, vrati=None, katalog_fn=catalog, s3f=None, run_id=None):
    pocetak = sada()
    run_id = run_id or os.environ.get('GITHUB_RUN_ID', 'lokalno')
    s3f = s3f or (lambda cache={}: cache.setdefault('c', s3_klijent()))
    izvestaj = {'mode': mode, 'run_id': run_id, 'counts': {}, 'failed': []}
    status_file = Path('operativni-status.json')

    if mode == 'katalog':
        start, end = interval(mode, from_date, to_date)
        rows = katalog_fn(start, end, ('FSC', 'GFSC'))
        sp = katalog_fn(date(2025, 9, 1), end, ('SP',))
        izvestaj.update({'start': str(start), 'end_exclusive': str(end), 'po_vrsti': dict(Counter(k for k, _ in rows)),
                         'datumi': sorted({p['ContentDate']['Start'][:10] for _, p in rows}),
                         'poslednji_proizvod': rows[-1][1]['Name'] if rows else None,
                         'sp_od_2025': [p['Name'] for _, p in sp], 'polja': sorted(rows[0][1].keys()) if rows else [],
                         'status': 'success'})
        status_file.write_text(json.dumps(izvestaj, ensure_ascii=False, indent=2), encoding='utf-8')
        print('KATALOG:', json.dumps({k: v for k, v in izvestaj.items() if k != 'datumi'}, ensure_ascii=False), flush=True)
        return izvestaj

    bounds = granica(inputs)
    dest = iz_okruzenja(lokalno)
    with dest, tempfile.TemporaryDirectory() as work:
        work = Path(work)
        local = work / 'ledger.sqlite'
        led = ucitaj_knjigu(dest, local, vrati)
        counts = Counter()
        failed = []
        novi_mapovi = work / 'karte'
        novi_mapovi.mkdir()
        try:
            if mode == 'istorija':
                start, end = date(2016, 9, 1), datetime.now(timezone.utc).date() + timedelta(days=1)
                status = uvoz_istorije(led, dest, Path(os.environ.get('RAJAC_ISTORIJA_DIR', 'istorija')), counts, failed, novi_mapovi)
            elif mode == 'provera':
                start, end = OPERATIVNI_POCETAK, datetime.now(timezone.utc).date() + timedelta(days=1)
                vec = {}
                for r in led.sve():
                    parovi = [('dnevni-proizvodi', r['sirovi_zip'], r['sirovi_sha']), ('rezultati-ulaz', r['analiza_zip'], r['analiza_sha'])]
                    if r['izvor'] == 'istorijski':  # изворни слојеви су у годишњем пакету архиве
                        parovi = [parovi[1]]
                    for folder, name, sha in parovi:
                        if not name:
                            continue
                        if (folder, name) not in vec:
                            vec[folder, name] = dest.complete(folder, name, sha)
                        if vec[folder, name]:
                            counts['provereno'] += 1
                        else:
                            counts['nedostaje_ili_neispravno'] += 1
                            failed.append({'product': r['naziv'], 'type': 'nedostaje_' + folder})
                            led.azuriraj(r['kljuc'], stanje='nedostaje')
                status = 'partial' if failed else 'success'
            else:
                start, end = interval(mode, from_date, to_date)
                try:
                    rows = katalog_fn(start, end, ('FSC', 'GFSC'))
                    # годишњи SP: сваки нови од почетка оперативног периода (објављује се после краја сезоне)
                    rows += [kp for kp in katalog_fn(OPERATIVNI_POCETAK, end, ('SP',)) if kp[0] == 'SP']
                except Exception as e:
                    izvestaj.update({'start': str(start), 'end_exclusive': str(end), 'status': 'source_error', 'error_type': type(e).__name__})
                    javni_izvodi(led, dest, end, 'source_error', izvestaj, novi_mapovi)
                    raise
                print('KATALOG:', start, end, len(rows), dict(Counter(k for k, _ in rows)), flush=True)
                brojac = Counter(limit=limit)
                videni = set()
                for i, (kind, p) in enumerate(rows, 1):
                    key = identity(p)
                    videni.add(key)
                    rec = led.get(key)
                    led.videno(key, kind, p)
                    try:
                        ishod = obradi(kind, p, key, rec, dest, led, s3f, inputs, bounds, brojac, novi_mapovi)
                        counts[ishod] += 1
                        if ishod == 'novi_rasteri':
                            brojac['novi_rasteri'] += 1
                        if ishod != 'vec_sacuvano':
                            print(f'{i}/{len(rows)} {ishod}: {p["Name"]}', flush=True)
                    except Exception as e:
                        if str(e) == 'LIMIT':
                            counts['odlozeno_limit'] += 1
                            continue
                        led.greska(key, type(e).__name__)
                        failed.append({'product': p['Name'], 'type': type(e).__name__, 'poruka': str(e)[:160] if isinstance(e, RuntimeError) else ''})
                        print('NEPOTPUN PROIZVOD:', p['Name'], type(e).__name__, flush=True)
                        if brojac['source_bytes'] > LIMIT_BAJTOVA:
                            break
                    if i % 10 == 0:
                        led.preracunaj_aktivne()
                        sacuvaj_knjigu(led, dest, local)
                nestalo = led.nestali(videni, str(start), str(end)) if mode == 'backfill' and not from_date and not to_date else 0
                if nestalo:
                    counts['nestalo_iz_kataloga'] += nestalo
                izvestaj['catalog_products'] = len(rows)
                izvestaj['sezona'] = sezona(str(end - timedelta(days=1)))
                izvestaj['source_bytes'] = brojac['source_bytes']
                status = 'partial' if failed or counts['odlozeno_limit'] else 'success' if rows else 'no_products'
            led.preracunaj_aktivne()
            izvestaj.update({'start': str(start), 'end_exclusive': str(end), 'counts': dict(counts), 'failed': failed,
                             'status': status, 'knjiga': led.pregled()})
            izvestaj['algoritam'] = algoritam()
            diag = javni_izvodi(led, dest, end, 'partial' if status == 'partial' else 'success', izvestaj, novi_mapovi)
            led.zabelezi_izvrsenje(run_id, pocetak, mode, str(start), str(end), status, izvestaj)
        finally:
            sacuvaj_knjigu(led, dest, local)
            led.close()
        status_file.write_text(json.dumps(izvestaj, ensure_ascii=False, indent=2), encoding='utf-8')
        log = work / f'izvrsenje-{run_id}-{mode}.json'
        shutil.copyfile(status_file, log)
        dest.replace('logovi', log, log.name)
    print('REZULTAT:', json.dumps(izvestaj, ensure_ascii=False), flush=True)
    require(izvestaj['status'] != 'partial', 'Delimicna obrada; proveriti operativni-status.json')
    if izvestaj.get('dijagnostika', {}).get('nivo') == 'kriticno':
        raise RuntimeError('Dijagnostika: kriticno stanje ' + ','.join(izvestaj['dijagnostika']['nalazi']))
    return izvestaj


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument('mode', choices=['katalog', 'backfill', 'daily', 'provera', 'istorija'])
    a.add_argument('--input', type=Path, default=Path('ulazi'))
    a.add_argument('--lokalno', type=Path, help='privremeno odrediste u fascikli umesto servera')
    a.add_argument('--from-date')
    a.add_argument('--to-date')
    a.add_argument('--limit', type=int, default=400, help='najvise novih proizvoda sa S3 po pokretanju')
    a.add_argument('--vrati-bazu', help='YYYYMMDD: vrati bazu iz rezervne kopije pre rada')
    a = a.parse_args(argv)
    sys.path.insert(0, str(a.input.resolve()))
    try:
        rad(a.mode, a.input, a.lokalno, a.from_date, a.to_date, a.limit, a.vrati_bazu)
    except Exception as e:
        # Јавни логови не смеју да садрже потписане захтеве ни приступне податке.
        print('GRESKA:', type(e).__name__, flush=True)
        # само датотека, ред и функција (без вредности и порука), да би грешка могла да се нађе
        import traceback
        for fr in traceback.extract_tb(e.__traceback__)[-6:]:
            print('  u', Path(fr.filename).name, fr.lineno, fr.name, flush=True)
        if isinstance(e, RuntimeError):
            print(str(e), flush=True)
        if hasattr(e, 'response') and isinstance(getattr(e, 'response'), dict):
            print('S3 kod:', e.response.get('Error', {}).get('Code', 'nepoznat'))
        if not Path('operativni-status.json').exists():
            Path('operativni-status.json').write_text(json.dumps({'status': 'failed', 'error_type': type(e).__name__}, ensure_ascii=False), encoding='utf-8')
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
