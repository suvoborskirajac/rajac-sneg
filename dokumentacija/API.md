# JSON интерфејс снежне лабораторије (schema_version 1)

Све датотеке настају на GitHub-у после сваког извршења и чувају се у `snezna-laboratorija/javno/`
на серверу, свака са `.sha256` маркером. Јавно се читају само преко `podaci.php?f=<назив>`
(бела листа, датотека се служи само ако се поклапа са маркером). Дизајн насловне ради ChatGPT;
овде је само уговор о подацима.

## Заједничка правила

| Правило | Значење |
|---|---|
| Време | `azurirano_utc`, `osmatranje_utc` су ISO 8601 у UTC. Приказ: Europe/Belgrade. |
| Датум производа | `YYYY-MM-DD`, датум из назива Copernicus производа. |
| Површине | хектари (ha), стварна граница ПИО (≈1.780 ha), изворна мрежа производа. |
| Проценти | 0–100. `valid_pct` је удео парка који је поуздано осмотрен; `snow_pct_valid` је удео снега у осмотреној површини. |
| `null` | вредност није позната (нема осматрања или нема производа). Никад се не приказује као 0. |
| Сезона | од 1. септембра до 31. августа, запис `2026/2027`, у називима датотека `2026-2027`. |
| Правила квалитета | `raw` = пре QA филтра; `qa1` = строга контрола (QA 0–1; за GFSC и старост осматрања ≤ 3 дана). |
| Ажурирање | сваки пут кад GitHub ток заврши (дневни распоред је искључен док сервер не прође проверу). |

### Оцена дана (`klasa_dana`)

| Код | Значење | Приказ |
|---|---|---|
| `nema_proizvoda` | за датум нема сателитског производа | „нема производа“, никако „без снега“ |
| `nema_pouzdanih_osmatranja` | производ постоји, ниједан пиксел није поуздано осмотрен | сива шрафура |
| `nedovoljno_osmatranja` | осмотрено мање од 80 % парка | вредност уз ознаку непотпуности |
| `bez_snega` | ≥80 % осмотрено, снег < 5 % | без снега |
| `delimicno` | ≥80 % осмотрено, снег 5–50 % | делимичан снег |
| `sneg` | ≥80 % осмотрено, снег ≥ 50 % | снег |

## 1. Актуелни снежни покривач — `api-aktuelno.json`

```json
{"schema_version":1,"azurirano_utc":"…","status":"novi_podaci|nema_novih|delimican_uvoz|izvor_nedostupan|zastareli_podaci",
 "sezona":"2026/2027",
 "najnovije":{"FSC":PROIZVOD|null,"GFSC":PROIZVOD|null},
 "najnovije_sa_osmatranjem":{"FSC":PROIZVOD|null,"GFSC":PROIZVOD|null},
 "opis_klasa":{"kod":"опис"},"atribucija":"…"}
```

`PROIZVOD`:
```json
{"vrsta":"GFSC","naziv":"CLMS_WSI_GFSC_060m_T34TDP_20261214P7D_COMB_V102","datum_proizvoda":"2026-12-14","rezolucija_m":60,
 "osmatranje_utc":{"raw":{"start_utc":"…","end_utc":"…","source":"AT"}},"objavljeno_utc":"…","izmenjeno_utc":"…",
 "pravila":{"raw":STAT,"qa1":STAT|null},
 "karte":{"raw":"karta-2026-12-14-GFSC-raw.png","qa1":"…"},
 "atlas":{"raw":{"png":"sloj-2026-12-14-GFSC-raw.png","granice":[[S,W],[N,E]]},"qa1":{…}}}
```

`STAT`: `valid_ha`, `valid_pct`, `bez_osmatranja_pct`, `snow_pct_valid`, `snow_ha_ekvivalentno`,
`donja_granica_pct_ukupno` (снег само на осмотреном), `gornja_granica_pct_ukupno` (сав неосмотрени део под снегом),
`klasa_dana`, а за GFSC и `starost_dana` `{medijana, p90, max, udeo_do_1_dan_pct}` (дани, пондерисано површином).

`najnovije_sa_osmatranjem` је последњи производ са бар једним поуздано осмотреним пикселом: за насловну, кад је најновији дан облачан.

## 2. Интерактивни атлас — `api-atlas.json` и `atlas-YYYY-YYYY.json`

`api-atlas.json`: `sezone[]` (`sezona`, `datoteka`, `broj_datuma`, `od`, `do`, `slojeva`), `legenda`
(5 фиксних класа снежне фракције и `bez_osmatranja`), `pravila`, `podloga` (Esri World Imagery, URL и атрибуција), `napomena`.

`atlas-2026-2027.json`: `datumi` → `"YYYY-MM-DD"` → `"FSC"|"GFSC"` → листа `PROIZVOD` (као горе, без `karte`).
Датум кога нема у `datumi` = нема производа. Слој је PNG у WGS84 (EPSG:3857 приказ), провидан изван ПИО,
сива шрафура = нема осматрања. `granice` су за `L.imageOverlay`. Слојеви старијих сезона стоје на серверу
као један проверени пакет по сезони (`atlas/atlas-2017-2018.zip`), а `podaci.php` из њега служи тражени PNG;
ако слој није постављен, враћа 404 и страница то јасно каже.
Готова компонента: `server/javni-proba/atlas.html` + `atlas.js` (Leaflet 1.9.4 локално).

## 3. Климатолошка статистика — `api-klimatologija.json`

`tekuca_sezona`, `sezone[]` (2016/2017 → текућа), `pragovi` (80 / 5 / 50 %),
`sezonski_pregled.GFSC_raw[]` и `sezonski_pregled.FSC_qa1[]` по сезони:
`dana_u_intervalu`, `po_klasi_dana`, `prihvaceni_dani`, `snezni_dani_prihvaceni`, `udeo_sneznih_medju_prihvacenim_pct`,
`prvi_snezni_dan`, `poslednji_snezni_dan`, `max_snow_ha_ekvivalentno`, `srednja_snezna_frakcija_prihvaceni_pct`, `potpuna_sezona`.
`mesecno_poredjenje_GFSC_raw[]` по месецу (09…08): текућа сезона према медијани, минимуму и максимуму претходних.
Пратеће: `klimatologija-sezone.csv`, `graf_poredjenje_sezona.png`, `dnevni_kalendar.csv`, `mesecni_pregled.csv`, `sezonski_pregled.csv`, `graf_FSC.png`, `graf_GFSC.png`.

## 4. Научна студија — `api-studija.json`

`status` (`u_pripremi` → `objavljeno`), `naslov`, `autori`, `link` (уписује се после одобрења), `skupovi_podataka[]`, `slike[]`.

## 5. Зимски туризам — `api-turizam.json`

`aktuelno` `{datum, klasa, opis, snezna_frakcija_pct, osmotreno_pct_parka}` из последњег GFSC са осматрањем,
`snezni_dani_u_sezoni`, `poslednji_snezni_dan`. Није висина снега, стање стаза ни прогноза.

## 6. Видео-мониторинг снега — `api-kamere.json`

`status` (`nije_povezano` | `povezano`), `kamere[]` само са пољима `oznaka`, `javni_naziv`, `zona_opis`, `odobreno`,
`osmatranja[]` (празно до повезивања). Извор: `konfiguracija/kamere.json`; камера се приказује само ако је `odobreno: true`.
Интерни називи и адресе се никад не објављују (тест 15). Постојећи камерски систем није мењан.

## 7. Топоклиматски картони парцела — `api-parcele.json`

`status: ceka_granice_parcela`, `parcele: []`. Рачуна се кад управник одобри приватни слој парцела.

## 8. Виртуелна лабораторија — `api-laboratorija.json`

`baza` (укупно ревизија, по стању, по врсти, по сезони, по извору `operativni|istorijski`), `metode`
(алгоритам и његов SHA, мрежа, формула еквивалентне површине), `skupovi[]`, `izvrsenje`.

## 9. Дијагностика — `api-dijagnostika.json`

`nivo` `ok|upozorenje|kriticno`, `nalazi[]` `{nivo, kod, opis, broj, primeri[≤5]}`, `izvrsenje`, `baza`.

| Код | Ниво |
|---|---|
| `neuspesno_preuzimanje` | упозорење; критично после 3 покушаја |
| `ostecene_ili_nestale_datoteke` | критично |
| `nepotpuna_obrada` | упозорење |
| `nova_verzija_proizvoda` | упозорење (анализа чека проверу QA правила) |
| `greska_u_statistici` | критично (толеранција 0,01 ha) |
| `prekid_azuriranja` | упозорење (последњи производ старији од 5 дана; спољни узрок) |
| `nema_dnevnog_izvrsenja` | упозорење (више од 36 сати) |
| `neuspesan_prenos` | критично |
| `neuspeh_u_izvrsenju` | упозорење |

Критично стање обара GitHub извршење (црвено), па GitHub власнику репозиторијума шаље обавештење.
Ова датотека није за јавну насловну; служи управнику и ChatGPT-у.

## Компатибилност

`status.json` и `index.json` остају у облику прве верзије за постојећу пробну страницу.
Свака промена структуре повећава `schema_version`.
