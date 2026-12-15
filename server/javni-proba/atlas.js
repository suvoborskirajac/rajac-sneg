'use strict';
(function () {
  const P = 'podaci.php?f=';
  const KLASA = {
    nema_proizvoda: 'нема сателитског производа',
    nema_pouzdanih_osmatranja: 'нема поузданог осматрања (облаци, QA)',
    nedovoljno_osmatranja: 'осмотрено мање од 80 % парка',
    bez_snega: 'без снега (испод 5 %)',
    delimicno: 'делимичан снег (5–50 %)',
    sneg: 'снег (50 % и више)'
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
  let sloj = null, meta = null, sezona = null, datumi = [];

  function info(cvorovi) { $('info').replaceChildren(...cvorovi); }

  function legenda(lg) {
    const ul = el('ul', { class: 'legenda' });
    lg.klase.forEach(k => {
      const li = el('li');
      li.append(el('span', { class: 'boja', style: 'background:' + k.boja }), document.createTextNode(k.opis));
      ul.append(li);
    });
    const li = el('li');
    li.append(el('span', { class: 'boja srafura' }), document.createTextNode(lg.bez_osmatranja.opis));
    ul.append(li);
    $('legenda').replaceChildren(ul, el('p', { class: 'napomena' }, lg.jedinica + '. ' + lg.napomena));
  }

  function prikazi() {
    if (sloj) { karta.removeLayer(sloj); sloj = null; }
    const d = $('datum').value, vrsta = $('proizvod').value, pr = $('pravilo').value;
    if (!sezona || !d) return;
    const dan = sezona.datumi[d];
    const pro = dan && dan[vrsta] && dan[vrsta][0];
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
    if (pro.osmatranje_utc && pro.osmatranje_utc.length) {
      const o = pro.osmatranje_utc;
      red(dl, 'Осматрање', o.length === 1 ? vreme(o[0]) : `${vreme(o[0])} – ${vreme(o[o.length - 1])}`);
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
    if (!a) {
      cvor.push(el('p', { class: 'napomena' }, 'Слој карте за овај производ још није направљен.'));
    } else {
      sloj = L.imageOverlay(P + encodeURIComponent(a.png), a.granice, { opacity: $('providnost').value / 100, alt: `Снежна фракција ${dmy(d)}` });
      sloj.on('error', () => {
        if (sloj) { karta.removeLayer(sloj); sloj = null; }
        $('info').append(el('p', { class: 'oznaka upozorenje' }, 'Слој за овај датум још није постављен на сервер.'));
      });
      if ($('vidljiv').checked) sloj.addTo(karta);
    }
    info(cvor);
  }

  function korak(smer) {
    const d = $('datum').value;
    const i = smer > 0 ? datumi.findIndex(x => x > d) : datumi.map(x => x < d).lastIndexOf(true);
    if (i >= 0) { $('datum').value = datumi[i]; prikazi(); }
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
    legenda(m.legenda);
    const sel = $('sezona');
    m.sezone.forEach((s, i) => sel.append(el('option', { value: String(i) }, `${s.sezona} (${s.broj_datuma} датума)`)));
    if (!m.sezone.length) { info([el('p', {}, 'Атлас још нема обрађених датума.')]); return; }
    sel.value = String(m.sezone.length - 1);
    sel.addEventListener('change', () => izaberiSezonu(m.sezone[Number(sel.value)]));
    izaberiSezonu(m.sezone[m.sezone.length - 1]);
  }).catch(() => info([el('p', { class: 'oznaka upozorenje' }, 'Атлас још није постављен на сервер.')]));

  ['datum', 'proizvod', 'pravilo'].forEach(id => $(id).addEventListener('change', prikazi));
  $('pre').addEventListener('click', () => korak(-1));
  $('posle').addEventListener('click', () => korak(1));
  $('vidljiv').addEventListener('change', e => { if (!sloj) return; if (e.target.checked) sloj.addTo(karta); else karta.removeLayer(sloj); });
  $('providnost').addEventListener('input', e => { $('providnost-vr').textContent = e.target.value + ' %'; if (sloj) sloj.setOpacity(e.target.value / 100); });
})();
