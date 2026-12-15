'use strict';
(function () {
  const P = 'podaci.php?f=';
  const STATUS = {
    novi_podaci: ['Нови подаци су обрађени.', ''],
    nema_novih: ['Нема нових сателитских производа од последње провере.', ''],
    delimican_uvoz: ['Део производа није обрађен; биће поново покушано при следећем покретању.', 'upozorenje'],
    izvor_nedostupan: ['Copernicus тренутно није доступан; приказани су последњи сачувани подаци.', 'upozorenje'],
    zastareli_podaci: ['Последњи производ је старији од 5 дана (могућ застој код извора).', 'upozorenje']
  };
  const RULE = { raw: 'пре QA филтра', qa1: 'строга контрола квалитета' };
  const STATUS_DANA = {
    prihvatljiva_pokrivenost: 'довољно видљиво',
    nedovoljna_pokrivenost: 'мало видљиво',
    nema_validnih: 'облаци / нема осматрања',
    nema_proizvoda: 'нема производа'
  };

  const el = (tag, attrs, text) => {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const datum = s => { const [y, m, d] = s.slice(0, 10).split('-'); return `${d}.${m}.${y}.`; };
  const vreme = s => new Date(s).toLocaleString('sr-RS', { timeZone: 'Europe/Belgrade', dateStyle: 'medium', timeStyle: 'short' });
  const broj = v => (v === null || v === undefined || v === '') ? '—' : Number(v).toLocaleString('sr-RS', { maximumFractionDigits: 1 });
  const slika = (f, opis) => {
    const fig = el('figure');
    const img = el('img', { src: P + encodeURIComponent(f), alt: opis, loading: 'lazy' });
    img.addEventListener('error', () => { fig.replaceChildren(el('figcaption', {}, opis + ': још није доступно.')); });
    fig.append(img, el('figcaption', {}, opis));
    return fig;
  };
  const ucitaj = f => fetch(P + f, { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error(r.status); return f.endsWith('.json') ? r.json() : r.text(); });

  ucitaj('status.json').then(s => {
    const [tekst, klasa] = STATUS[s.status] || ['Стање није познато.', 'upozorenje'];
    const st = document.getElementById('stanje-tekst');
    st.replaceChildren(el('span', { class: 'oznaka ' + klasa }, tekst), document.createTextNode(' Последња провера: ' + vreme(s.azurirano_utc) + '.'));

    const naj = document.getElementById('najnovije'), karte = document.getElementById('karte');
    ['FSC', 'GFSC'].forEach(k => {
      const n = s.najnovije && s.najnovije[k];
      const d = el('div');
      d.append(el('h3', {}, k === 'FSC' ? 'FSC · 20 m' : 'GFSC · 60 m'));
      if (!n) { d.append(el('p', {}, 'Још нема обрађеног производа.')); naj.append(d); return; }
      d.append(el('p', {}, 'Датум производа: ' + datum(n.datum_proizvoda)));
      (n.statistika || []).filter(r => r.pravilo in RULE).forEach(r => {
        const p = el('p');
        p.append(el('span', { class: 'broj' }, r.snow_pct_valid === null ? '—' : broj(r.snow_pct_valid) + ' %'),
          document.createTextNode(` снега на видљивих ${broj(r.valid_pct)} % парка (${RULE[r.pravilo]})`));
        d.append(p);
      });
      naj.append(d);
      const kt = n.karte || {};
      if (kt.qa1) karte.append(slika(kt.qa1, `${k}, ${datum(n.datum_proizvoda)}, строга контрола квалитета`));
      if (kt.raw) karte.append(slika(kt.raw, `${k}, ${datum(n.datum_proizvoda)}, пре QA филтра`));
    });
    document.getElementById('grafovi').append(
      slika('graf_FSC.png', 'FSC: дневне процене од почетка оперативног праћења'),
      slika('graf_GFSC.png', 'GFSC: дневне процене од почетка оперативног праћења'),
      slika('graf_poredjenje_sezona.png', 'Текућа сезона према претходним сезонама (GFSC, дани са поузданим осматрањем)'));
  }).catch(() => {
    document.getElementById('stanje-tekst').replaceChildren(el('span', { class: 'oznaka greska' }, 'Подаци још нису постављени на сервер.'));
  });

  ucitaj('api-sp.json').then(sp => {
    const tb = document.querySelector('#sp tbody');
    (sp.sezone || []).forEach(z => {
      const r = z.pravila && z.pravila.raw;
      if (!r || !r.scd_dana) return;  // нема валидних пиксела
      const q = (z.kvalitet && z.kvalitet.scd_qa_pct_povrsine) || {};
      const o = r.pocetak_SCO || {}, m = r.kraj_SCM || {};
      const tr = el('tr');
      tr.append(el('td', {}, z.sezona), el('td', { class: 'br' }, broj(r.scd_dana.sredina)),
        el('td', { class: 'br' }, `${broj(r.scd_dana.p10)}–${broj(r.scd_dana.p90)}`), el('td', { class: 'br' }, broj(r.ha_scd_ge_60)),
        el('td', {}, o.medijana_datum ? datum(o.medijana_datum) : '—'), el('td', {}, m.medijana_datum ? datum(m.medijana_datum) : '—'),
        el('td', { class: 'br' }, q['0'] === undefined ? '—' : broj(Number(q['0']) + Number(q['1']))));
      tb.append(tr);
    });
    const g = document.getElementById('sp-grafovi');
    g.append(slika('graf_sp_trajanje.png', 'Трајање снежног покривача по сезонама'),
      slika('graf_sp_fenologija.png', 'Почетак и крај најдужег снежног периода'));
    const posl = (sp.sezone || [])[sp.sezone.length - 1];
    if (posl && posl.karte) {
      if (posl.karte.scd) g.append(slika(posl.karte.scd, `Трајање снега, сезона ${posl.sezona}`));
      if (posl.karte.sco) g.append(slika(posl.karte.sco, `Почетак најдужег снежног периода, сезона ${posl.sezona}`));
    }
  }).catch(() => {
    document.querySelector('#sp tbody').replaceChildren(el('tr', {}, ''));
  });

  ucitaj('index.json').then(ix => {
    const tb = document.querySelector('#dani tbody');
    const rows = (ix.daily || []).filter(r => r.pravilo === 'qa1');
    const dani = [...new Set(rows.map(r => r.datum))].sort().slice(-30).reverse();
    dani.forEach(dn => rows.filter(r => r.datum === dn).forEach(r => {
      const tr = el('tr');
      tr.append(el('td', {}, datum(r.datum)), el('td', {}, r.proizvod), el('td', { class: 'br' }, broj(r.valid_pct)),
        el('td', { class: 'br' }, broj(r.snow_pct_valid)), el('td', {}, STATUS_DANA[r.status] || r.status));
      tb.append(tr);
    }));
  }).catch(() => {});
})();
