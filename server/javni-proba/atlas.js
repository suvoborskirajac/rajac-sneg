'use strict';
(function () {
  const P = 'podaci.php?f=';
  const KLASA = {
    nema_proizvoda: 'нема сателитског производа',
    nema_pouzdanih_osmatranja: 'нема поузданог осматрања (облаци, QA)',
    nedovoljno_osmatranja: 'осмотрено мање од 80 % парка',
    ispod_5_pct: 'снежна фракција испод 5 % (не значи сигурно без снега)',
    bez_snega: 'снежна фракција испод 5 % (не значи сигурно без снега)', // назив из шеме 1
    delimicno: 'делимичан снег (5–50 %)',
    sneg: 'снег (50 % и више)'
  };
  const PRAVILA = {
    dnevni: [['raw', 'пре QA филтра'], ['qa1', 'строга контрола квалитета']],
    SP: [['scd', 'трајање снега (дана)'], ['sco', 'почетак најдужег снежног периода'], ['scm', 'крај најдужег снежног периода'], ['qa', 'квалитет процене трајања']]
  };
  const $ = id => document.getElementById(id);
  const el = (tag, attrs, text) => {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const broj = (v, d) => (v === null || v === undefined) ? '—' : Number(v).toLocaleString('sr-RS', { maximumFractionDigits: d === undefined ? 1 : d });
  const dmy = s => { const [y, m, d] = s.slice(0, 10).split('-'); return `${d}.${m}.${y}.`; };
  const vreme = s => new Date(s).toLocaleString('sr-RS', { timeZone: 'Europe/Belgrade', dateStyle: 'medium', timeStyle: 'short' });
  const ucitaj = f => fetch(P + encodeURIComponent(f), { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error(String(r.status)); return r.json(); });
  const red = (dl, k, v) => { dl.append(el('dt', {}, k), el('dd', {}, v)); };

  const karta = L.map('karta', { zoomControl: true }).setView([44.10, 20.24], 13);
  let sloj = null, meta = null, sezona = null, datumi = [], rezim = null;

  function info(cvorovi) { $('info').replaceChildren(...cvorovi); }

  function legenda(lg, sp) {
    const ul = el('ul', { class: 'legenda' });
    lg.klase.forEach(k => {
      const li = el('li');
      const sr = sp && k.opis === 'нема податка';
      li.append(el('span', { class: 'boja' + (sr ? ' srafura' : ''), style: sr ? '' : 'background:' + k.boja }), document.createTextNode(k.opis));
      ul.append(li);
    });
    if (lg.bez_osmatranja) {
      const li = el('li');
      li.append(el('span', { class: 'boja srafura' }), document.createTextNode(lg.bez_osmatranja.opis));
      ul.append(li);
    }
    $('legenda').replaceChildren(ul, el('p', { class: 'napomena' }, lg.jedinica + (lg.napomena ? '. ' + lg.napomena : '.')));
  }

  function postaviPravila() {
    const sp = $('proizvod').value === 'SP';
    const novi = sp ? 'SP' : 'dnevni';
    if (rezim === novi) return;
    rezim = novi;
    $('pravilo').replaceChildren(...PRAVILA[novi].map(([v, t]) => el('option', { value: v }, t)));
    $('pravilo-naziv').textContent = sp ? 'Слој' : 'Квалитет';
    ['datum', 'pre', 'posle'].forEach(id => { $(id).disabled = sp; });
  }

  function dodajSloj(a, opis) {
    sloj = L.imageOverlay(P + encodeURIComponent(a.png), a.granice, { opacity: $('providnost').value / 100, alt: opis });
    sloj.on('error', () => {
      if (sloj) { karta.removeLayer(sloj); sloj = null; }
      $('info').append(el('p', { class: 'oznaka upozorenje' }, 'Слој још није постављен на сервер.'));
    });
    if ($('vidljiv').checked) sloj.addTo(karta);
  }

  function prikaziSP() {
    const pr = $('pravilo').value;
    $('osmatranje-polje').hidden = true;
    if (meta && meta.legende_SP && meta.legende_SP[pr]) legenda(meta.legende_SP[pr], true);
    const sp = sezona && sezona.godisnji_SP;
    if (!sp) {
      info([el('p', { class: 'oznaka upozorenje' }, `За сезону ${sezona ? sezona.sezona : ''} нема годишњег SP производа у бази.`)]);
      return;
    }
    const s = sp.pravila && sp.pravila.raw;
    const dl = el('dl');
    red(dl, 'Сезона', `${sp.sezona} (1. септембар – 31. август)`);
    red(dl, 'Производ', 'SP · 20 m, годишња фенологија снега');
    if (s && s.scd_dana) {
      red(dl, 'Трајање снега, просек ПИО', `${broj(s.scd_dana.sredina)} дана (медијана ${broj(s.scd_dana.medijana, 0)}, P10–P90 ${broj(s.scd_dana.p10, 0)}–${broj(s.scd_dana.p90, 0)})`);
      red(dl, 'Површина са ≥ 60 дана снега', `${broj(s.ha_scd_ge_60, 1)} ha`);
      const o = s.pocetak_SCO || {}, k = s.kraj_SCM || {};
      red(dl, 'Почетак најдужег периода', o.medijana_datum ? `медијана ${dmy(o.medijana_datum)} (P10–P90 ${dmy(o.p10_datum)} – ${dmy(o.p90_datum)})` : '— (нигде SCD ≥ 60 дана)');
      red(dl, 'Крај најдужег периода', k.medijana_datum ? `медијана ${dmy(k.medijana_datum)} (P10–P90 ${dmy(k.p10_datum)} – ${dmy(k.p90_datum)})` : '— (нигде SCD ≥ 60 дана)');
    }
    const q = sp.kvalitet && sp.kvalitet.scd_qa_pct_povrsine;
    if (q) red(dl, 'Квалитет (SCD-QA)', `висок ${broj(q['0'])} %, средњи ${broj(q['1'])} %, низак ${broj(q['2'])} %, минималан ${broj(q['3'])} %`);
    const cvor = [dl];
    if (sp.upozorenje) cvor.push(el('p', { class: 'napomena' }, sp.upozorenje));
    const a = sp.atlas && sp.atlas[pr];
    if (a) dodajSloj(a, `SP ${pr} ${sp.sezona}`);
    else cvor.push(el('p', { class: 'napomena' }, 'Слој овог SP производа још није направљен.'));
    info(cvor);
  }

  function prikazi() {
    if (sloj) { karta.removeLayer(sloj); sloj = null; }
    postaviPravila();
    const vrsta = $('proizvod').value, pr = $('pravilo').value;
    if (vrsta === 'SP') { prikaziSP(); return; }
    if (meta) legenda(meta.legenda, false);
    const d = $('datum').value;
    if (!sezona || !d) return;
    const dan = sezona.datumi[d];
    const lista = (dan && dan[vrsta]) || [];
    // више осматрања истог дана: бира се засебно, ниједно не преписује друго
    const osel = $('osmatranje');
    let izbor = 0;
    if (lista.length > 1) {
      const pre = Number(osel.value) || 0;
      osel.replaceChildren(...lista.map((p, i) => el('option', { value: String(i) },
        (p.osmatranje_utc && p.osmatranje_utc.start_utc ? vreme(p.osmatranje_utc.start_utc) : 'осматрање ' + (i + 1)) + (p.oznaka ? ` · ${p.oznaka}` : ''))));
      izbor = pre < lista.length ? pre : 0;
      osel.value = String(izbor);
      $('osmatranje-polje').hidden = false;
    } else {
      $('osmatranje-polje').hidden = true;
    }
    const pro = lista[izbor];
    if (!pro) {
      const drugi = dan ? Object.keys(dan).filter(k => k !== vrsta) : [];
      info([el('p', { class: 'oznaka upozorenje' }, `За ${dmy(d)} нема производа ${vrsta}.`),
            el('p', {}, 'То није дан без снега: за тај датум једноставно нема сателитског снимка у бази.'),
            el('p', { class: 'napomena' }, drugi.length ? `Тог дана постоји производ: ${drugi.join(', ')}.` : 'Најближи датуми са производом: дугмад ◀ и ▶.')]);
      return;
    }
    const s = pro.pravila && pro.pravila[pr];
    const dl = el('dl');
    red(dl, 'Датум производа', dmy(pro.datum_proizvoda));
    red(dl, 'Производ', `${vrsta} · ${pro.rezolucija_m || (vrsta === 'FSC' ? 20 : 60)} m`);
    if (lista.length > 1) red(dl, 'Осматрања тог дана', `${lista.length} (приказано ${izbor + 1}.)`);
    const o = pro.osmatranje_utc; // {start_utc, end_utc, source}: за GFSC распон старости осматрања по пикселима
    if (o && o.start_utc) {
      red(dl, 'Осматрање', o.start_utc === o.end_utc ? vreme(o.start_utc) : `${vreme(o.start_utc)} – ${vreme(o.end_utc)}`);
    }
    if (s) {
      red(dl, 'Оцена дана', KLASA[s.klasa_dana] || s.klasa_dana);
      red(dl, 'Осмотрено', `${broj(s.valid_pct)} % парка (${broj(s.valid_ha, 0)} ha)`);
      red(dl, 'Без поузданог осматрања', `${broj(s.bez_osmatranja_pct)} %`);
      red(dl, 'Снег на осмотреној површини', s.snow_pct_valid === null ? '— (нема осматрања)' : `${broj(s.snow_pct_valid)} %`);
      red(dl, 'Еквивалентна површина под снегом', s.snow_ha_ekvivalentno === null ? '—' : `${broj(s.snow_ha_ekvivalentno, 0)} ha`);
      if (s.starost_dana && s.starost_dana.medijana !== null && s.starost_dana.medijana !== undefined) {
        red(dl, 'Старост GFSC осматрања', `медијана ${broj(s.starost_dana.medijana, 0)} дана, највише ${broj(s.starost_dana.max, 0)}`);
      }
    } else {
      red(dl, 'Статистика', 'није израчуната за ово правило');
    }
    const cvor = [dl];
    const a = pro.atlas && pro.atlas[pr];
    if (!a) cvor.push(el('p', { class: 'napomena' }, 'Слој карте за овај производ још није направљен.'));
    else dodajSloj(a, `Снежна фракција ${dmy(d)}`);
    info(cvor);
  }

  function korak(smer) {
    const d = $('datum').value;
    const i = smer > 0 ? datumi.findIndex(x => x > d) : datumi.map(x => x < d).lastIndexOf(true);
    if (i >= 0) { $('datum').value = datumi[i]; $('osmatranje').value = '0'; prikazi(); }
  }

  function izaberiSezonu(s) {
    ucitaj(s.datoteka).then(j => {
      sezona = j;
      datumi = Object.keys(j.datumi).sort();
      const [g1, g2] = j.sezona.split('/');
      $('datum').min = `${g1}-09-01`;
      $('datum').max = `${g2}-08-31`;
      if (!datumi.includes($('datum').value)) $('datum').value = datumi[datumi.length - 1] || `${g1}-09-01`;
      prikazi();
    }).catch(() => info([el('p', { class: 'oznaka upozorenje' }, 'Подаци за ову сезону још нису постављени.')]));
  }

  ucitaj('api-atlas.json').then(m => {
    meta = m;
    L.tileLayer(m.podloga.url, { maxZoom: 18, attribution: m.podloga.atribucija + ' · Copernicus CLMS' }).addTo(karta);
    legenda(m.legenda, false);
    const sel = $('sezona');
    m.sezone.forEach((s, i) => sel.append(el('option', { value: String(i) },
      `${s.sezona} (${s.broj_datuma} датума${s.godisnji_SP ? ', SP' : ''})`)));
    if (!m.sezone.length) { info([el('p', {}, 'Атлас још нема обрађених датума.')]); return; }
    sel.value = String(m.sezone.length - 1);
    sel.addEventListener('change', () => izaberiSezonu(m.sezone[Number(sel.value)]));
    izaberiSezonu(m.sezone[m.sezone.length - 1]);
  }).catch(() => info([el('p', { class: 'oznaka upozorenje' }, 'Атлас још није постављен на сервер.')]));

  $('proizvod').addEventListener('change', () => { $('osmatranje').value = '0'; prikazi(); });
  $('datum').addEventListener('change', () => { $('osmatranje').value = '0'; prikazi(); });
  ['pravilo', 'osmatranje'].forEach(id => $(id).addEventListener('change', prikazi));
  $('pre').addEventListener('click', () => korak(-1));
  $('posle').addEventListener('click', () => korak(1));
  $('vidljiv').addEventListener('change', e => { if (!sloj) return; if (e.target.checked) sloj.addTo(karta); else karta.removeLayer(sloj); });
  $('providnost').addEventListener('input', e => { $('providnost-vr').textContent = e.target.value + ' %'; if (sloj) sloj.setOpacity(e.target.value / 100); });
})();
