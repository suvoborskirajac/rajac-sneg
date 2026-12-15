"""Провера пробних веб страница над стварним јавним изводима теста (без мреже).

1. podaci.php (PHP уграђени сервер): бела листа прихвата нове јединствене називе слојева и карата,
   SP датотеке и api-sp.json; одбија путање, сирове растере и непознате датотеке.
2. atlas.html у jsdom-у (ако је инсталиран): SP режим, избор више осматрања истог дана,
   преименована класа испод 5 %, легенде.

Покретање: RAJAC_TEST_JAVNO=/tmp/javno python testovi/test_operativni.py
           python testovi/test_veb.py /tmp/javno
jsdom: npm install --prefix /tmp/jsd jsdom  (NODE_PATH=/tmp/jsd/node_modules)
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
JS = r"""
const { JSDOM } = require('jsdom');
const baza = process.argv[2];
const cekaj = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const dom = await JSDOM.fromURL(baza + 'atlas.html', { runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
    beforeParse(w) { w.fetch = (u, o) => fetch(new URL(u, baza), o); } });
  const w = dom.window, d = w.document, out = {};
  const txt = id => d.getElementById(id).textContent.replace(/\s+/g, ' ').trim();
  const promeni = (id, v) => { d.getElementById(id).value = v; d.getElementById(id).dispatchEvent(new w.Event('change')); };
  const slojevi = () => [...d.querySelectorAll('img.leaflet-image-layer')].map(i => decodeURIComponent(i.getAttribute('src')));
  await cekaj(2500);
  out.sezone = [...d.querySelectorAll('#sezona option')].map(o => o.textContent);
  promeni('sezona', String(out.sezone.findIndex(s => s.startsWith('2026/2027'))));
  await cekaj(1200);
  promeni('proizvod', 'FSC'); promeni('datum', '2026-12-03');
  out.vise = { vidljivo: !d.getElementById('osmatranje-polje').hidden, opcije: d.querySelectorAll('#osmatranje option').length,
               sloj1: slojevi(), info: txt('info') };
  promeni('osmatranje', '1');
  out.vise.sloj2 = slojevi();
  promeni('datum', '2026-12-01');
  out.jedno = { vidljivo: !d.getElementById('osmatranje-polje').hidden, info: txt('info') };
  promeni('proizvod', 'SP');
  out.sp = { pravila: [...d.querySelectorAll('#pravilo option')].map(o => o.value), datum_iskljucen: d.getElementById('datum').disabled,
             naziv: txt('pravilo-naziv'), info: txt('info'), sloj: slojevi(), legenda: txt('legenda') };
  promeni('pravilo', 'sco');
  out.sp.sco = slojevi(); out.sp.legenda_sco = txt('legenda');
  promeni('proizvod', 'GFSC');
  out.nazad = { pravila: [...d.querySelectorAll('#pravilo option')].map(o => o.value), legenda: txt('legenda') };
  const ix = await JSDOM.fromURL(baza + 'index.html', { runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
    beforeParse(w2) { w2.fetch = (u, o) => fetch(new URL(u, baza), o); } });
  await cekaj(2000);
  const di = ix.window.document;
  out.index = { sp_redovi: [...di.querySelectorAll('#sp tbody tr')].map(t => [...t.children].map(c => c.textContent)),
                sp_slike: [...di.querySelectorAll('#sp-grafovi img')].map(i => decodeURIComponent(i.getAttribute('src'))),
                karte: [...di.querySelectorAll('#karte img')].map(i => decodeURIComponent(i.getAttribute('src'))) };
  ix.window.close();
  console.log(JSON.stringify(out));
  w.close();
})().catch(e => { console.error(e); process.exit(1); });
"""


def slobodan_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main(javno):
    javno = Path(javno).resolve()
    assert (javno / 'api-atlas.json').is_file(), 'Prvo pokrenuti test_operativni.py sa RAJAC_TEST_JAVNO'
    with tempfile.TemporaryDirectory() as td:
        veb = Path(td) / 'snezni-pokrivac-proba'
        shutil.copytree(KOREN / 'server/javni-proba', veb)
        (veb / 'podesavanje.php').write_text(f"<?php\nreturn ['javno' => {json.dumps(str(javno))}];\n")
        port = slobodan_port()
        baza = f'http://127.0.0.1:{port}/'
        srv = subprocess.Popen(['php', '-S', f'127.0.0.1:{port}', '-t', str(veb)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    get(baza + 'index.html'); break
                except OSError:
                    time.sleep(0.1)
            at = json.loads((javno / 'atlas-2026-2027.json').read_text())
            fsc = at['datumi']['2026-12-03']['FSC']
            sp = at['godisnji_SP']
            dozvoljeno = ['api-sp.json', 'sp-sezone.csv', 'graf_sp_trajanje.png', 'graf_sp_fenologija.png',
                          fsc[0]['atlas']['raw']['png'], fsc[1]['atlas']['qa1']['png'], sp['atlas']['scd']['png'], sp['karte']['sco']]
            for f in dozvoljeno:
                kod, telo = get(baza + 'podaci.php?f=' + f)
                assert kod == 200 and telo, (f, kod)
            for f in ('../ledger.sqlite', 'sloj_raw.tif', 'karta-2026-12-03-FSC-T093819-S2A-V200-zzzzzzzz-raw.png',
                      'sloj-2026-12-03-FSC-T093819-S2A-V200-12345678-raw.png.php', 'api-tajno.json', 'sp-javno/x.png'):
                kod, _ = get(baza + 'podaci.php?f=' + urllib.request.quote(f))
                assert kod == 404, (f, kod)
            print('PASS V1 podaci.php: jedinstveni nazivi, SP datoteke i api-sp.json prihvaceni; putanje i nepoznato odbijeno')

            node = shutil.which('node')
            jsdom_ok = node and subprocess.run([node, '-e', "require('jsdom')"], capture_output=True).returncode == 0
            if not jsdom_ok:
                print('PRESKOCENO V2: jsdom nije instaliran (npm install jsdom)')
                return
            sk = Path(td) / 'atlas-test.js'
            sk.write_text(JS)
            r = subprocess.run([node, str(sk), baza], capture_output=True, text=True, timeout=120)
            assert r.returncode == 0, r.stderr[-2000:]
            o = json.loads(r.stdout.strip().splitlines()[-1])
            v = o['vise']
            assert v['vidljivo'] and v['opcije'] == 2 and 'Осматрања тог дана2 (приказано 1.)' in v['info'], v
            assert 'Осматрање3. 12. 2026. 10:38' in v['info'], v['info']  # време осматрања (Београд) се приказује
            assert len(v['sloj1']) == 1 and len(v['sloj2']) == 1 and v['sloj1'] != v['sloj2'], v
            assert 'T093819-S2A' in v['sloj1'][0] and 'T094751-S2B' in v['sloj2'][0], v
            assert not o['jedno']['vidljivo'], o['jedno']
            s = o['sp']
            assert s['pravila'] == ['scd', 'sco', 'scm', 'qa'] and s['datum_iskljucen'] and s['naziv'] == 'Слој', s
            assert 'Трајање снега, просек ПИО' in s['info'] and 'Површина са ≥ 60 дана снега' in s['info'], s['info']
            assert '-SP-P1Y-V100-' in s['sloj'][0] and s['sloj'][0].endswith('-scd.png') and s['sco'][0].endswith('-sco.png'), s
            assert '120 дана и више' in s['legenda'] and 'није дефинисано: SCD < 60 дана' in s['legenda_sco'], s
            assert o['nazad']['pravila'] == ['raw', 'qa1'] and 'Испод 5 % не значи сигурно без снега' in o['nazad']['legenda'], o['nazad']
            ix = o['index']
            assert [r[0] for r in ix['sp_redovi']] == ['2024/2025', '2025/2026', '2026/2027'], ix['sp_redovi']
            assert ix['sp_redovi'][0][4:6] == ['—', '—'], ix['sp_redovi'][0]  # сезона без снега ≥ 60 дана (тест 19): нема почетка ни краја
            assert any(x.endswith('graf_sp_trajanje.png') for x in ix['sp_slike']) and any(x.endswith('-scd.png') for x in ix['sp_slike']), ix
            assert len(ix['karte']) == 4 and all('-P7D-' in x or '-S2' in x for x in ix['karte']), ix['karte']
            print('PASS V3 pocetna strana: tabela godisnjeg SP, grafikoni i karte sa novim nazivima')
            print('PASS V2 atlas: vise osmatranja istog dana bira se zasebno, SP rezim (trajanje, pocetak, legenda), klasa ispod 5 %')
        finally:
            srv.terminate()
            srv.wait()


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.environ.get('RAJAC_TEST_JAVNO', 'test-javno'))
    print('VEB TESTOVI PROSLI')
