# JSON интерфејс снежне лабораторије (schema_version 2)

Верзија 2.1. Промене према шеми 1 су на крају, у одељку „Промене шеме 1 → 2“.

Све датотеке настају на GitHub-у после сваког извршења и чувају се у `snezna-laboratorija/javno/`
на серверу, свака са `.sha256` маркером. Јавно се читају само преко `podaci.php?f=<назив>`
(бела листа, датотека се служи само ако се поклапа са маркером). Дизајн насловне ради ChatGPT;
овде је само уговор о подацима.

## Заједничка правила

| Правило | Значење |
|---|---|
| Време | `azurirano_utc`, `osmatranje_utc` су ISO 8601 у UTC. Приказ: Europe/Belgrade. |
| Датум производа | `YYYY-MM-DD`, датум из назива Copernicus производа. |
| Површине | хектари (ha), стварна граница ПИО, потврђена GIS површина **1.768,23 ha** (радна граница 1.768,2306 ha), изворна мрежа производа. |
| Проценти | 0–100. `valid_pct` је удео парка који је поуздано осмотрен; `snow_pct_valid` је удео снега у осмотреној површини. |
| `null` | вредност није позната (нема осматрања или нема производа). Никад се не приказује као 0. |
| Сезона | од 1. септембра до 31. августа, запис `2026/2027`, у називима датотека `2026-2027`. |
| Правила квалитета | `raw` = пре QA филтра; `qa1` = строга контрола (QA 0–1; за GFSC и старост осматрања ≤ 3 дана). За годишњи SP: `raw` = сви пиксели са важећим SCD, `qa1` = SCD-QA 0–1. |
| Ажурирање | сваки пут кад GitHub ток заврши (дневни распоред је искључен док сервер не прође проверу). |

### Оцена дана (`klasa_dana`)

| Код | Значење | Приказ |
|---|---|---|
| `nema_proizvoda` | за датум нема сателитског производа | „нема производа“, никако „без снега“ |
| `nema_pouzdanih_osmatranja` | производ постоји, ниједан пиксел није поуздано осмотрен | сива шрафура |
| `nedovoljno_osmatranja` | осмотрено мање од 80 % парка | вредност уз ознаку непотпуности |
| `ispod_5_pct` | ≥80 % осмотрено, снежна фракција < 5 % | „снежна фракција испод 5 %“ (занемарљива или неоткривена; **не значи сигурно без снега**). У шеми 1 се звала `bez_snega`. |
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
{"vrsta":"GFSC","naziv":"CLMS_WSI_GFSC_060m_T34TDP_20261214P7D_COMB_V102","oznaka":"P7D-V102-1a2b3c4d",
 "datum_proizvoda":"2026-12-14","rezolucija_m":60,
 "osmatranje_utc":{"start_utc":"…","end_utc":"…","source":"AT|ContentDate"},"objavljeno_utc":"…","izmenjeno_utc":"…",
 "pravila":{"raw":STAT,"qa1":STAT|null},
 "karte":{"raw":"karta-2026-12-14-GFSC-P7D-V102-1a2b3c4d-raw.png","qa1":"…"},
 "atlas":{"raw":{"png":"sloj-2026-12-14-GFSC-P7D-V102-1a2b3c4d-raw.png","granice":[[S,W],[N,E]]},"qa1":{…}}}
```

### Јединствени називи слојева и карата

```
sloj-<датум>-<врста>-<осматрање>-<верзија>-<ревизија>-<правило>.png
karta-<датум>-<врста>-<осматрање>-<верзија>-<ревизија>-<правило>.png
```

| Део | Вредности |
|---|---|
| осматрање | FSC: `T<ччммсс>-S2<A|B|C>` (време снимка и сателит); GFSC: `P7D`; SP: `P1Y` |
| верзија | `V200`, `V102`, `V100` … из назива Copernicus производа |
| ревизија | првих 8 хекс. знакова SHA-256 кључа ревизије у бази (кључ = назив + отисак Id, ModificationDate, S3Path, ContentDate) |
| правило | FSC/GFSC: `raw`, `qa1`; SP: `scd`, `sco`, `scm`, `qa` |

Пример: `sloj-2025-04-25-FSC-T093825-S2B-V200-1a2b3c4d-raw.png`. Регуларни израз (исти у `atlas.py` и `podaci.php`):
`(sloj|karta)-\d{4}-\d{2}-\d{2}-(FSC|GFSC|SP)-(T\d{6}-S2[A-D]|P7D|P1Y)-V\d{3}-[0-9a-f]{8}-(raw|qa1|scd|sco|scm|qa)\.png`.

Провера на стварном попису: свих 3.856 производа плочице T34TDP (809 FSC и 3.047 GFSC, 2016–2026) добија различит назив;
35 датума има 2–3 FSC осматрања истог дана (нпр. 25. 4. 2025. три), и ниједно више не преписује друго.
Ревидиран производ истог назива добија нову ревизију, па ни он не преписује стари слој.

`STAT`: `valid_ha`, `valid_pct`, `bez_osmatranja_pct`, `snow_pct_valid`, `snow_ha_ekvivalentno`,
`donja_granica_pct_ukupno` (снег само на осмотреном), `gornja_granica_pct_ukupno` (сав неосмотрени део под снегом),
`klasa_dana`, а за GFSC и `starost_dana` `{medijana, p90, max, udeo_do_1_dan_pct}` (дани, пондерисано површином).

`najnovije_sa_osmatranjem` је последњи производ са бар једним поуздано осмотреним пикселом: за насловну, кад је најновији дан облачан.

## 2. Интерактивни атлас — `api-atlas.json` и `atlas-YYYY-YYYY.json`

`api-atlas.json`: `sezone[]` (`sezona`, `datoteka`, `broj_datuma`, `od`, `do`, `slojeva`, `datuma_sa_vise_osmatranja`, `godisnji_SP`), `legenda`
(5 фиксних класа снежне фракције и `bez_osmatranja`), `legende_SP` (`scd`, `sco`, `scm`, `qa`: `jedinica`, `klase[]` `{boja, opis}`),
`nazivi_slojeva` (опис обрасца), `pravila`, `podloga` (Esri World Imagery, URL и атрибуција), `napomena`.

`atlas-2026-2027.json`: `datumi` → `"YYYY-MM-DD"` → `"FSC"|"GFSC"` → **листа** `PROIZVOD` (као горе, без `karte`),
поређана по `oznaka` (дакле по времену осматрања). Више осматрања истог дана су засебни уноси; први је подразумевани приказ,
а `atlas.html` нуди поље „Осматрање тог дана“. Дневна статистика (`agregiraj`) за сваки дан узима осматрање са највећом
осмотреном површином и бележи `broj_kandidata`. `godisnji_SP`: опис годишњег SP производа сезоне (као у `api-sp.json`) или `null`.
Датум кога нема у `datumi` = нема производа. Слој је PNG у WGS84 (EPSG:3857 приказ), провидан изван ПИО,
сива шрафура = нема осматрања. `granice` су за `L.imageOverlay`. Слојеви старијих сезона стоје на серверу
као један проверени пакет по сезони (`atlas/atlas-2017-2018.zip`), а `podaci.php` из њега служи тражени PNG;
ако слој није постављен, враћа 404 и страница то јасно каже.
Готова компонента: `server/javni-proba/atlas.html` + `atlas.js` (Leaflet 1.9.4 локално).

## 2б. Годишње трајање снежног покривача — `api-sp.json`

Copernicus Snow Phenology S2 (SP), 20 m, један производ по сезони, 2016/2017–2025/2026 из постојеће историјске архиве
(без новог преузимања) и даље оперативно. Засебна статистика: не меша се са дневном агрегацијом FSC/GFSC.

```json
{"schema_version":2,"azurirano_utc":"…","proizvod":"…","broj_sezona":10,
 "sezone":[SP_SEZONA,…],"pravila":{"raw":"…","qa1":"…"},"slojevi":{"SCD":"…","SCO":"…","SCM":"…","SCD-QA":"…","NOBS":"…","SCO-QA/SCM-QA":"…"},
 "datoteke":{"tabela":"sp-sezone.csv","grafikoni":["graf_sp_trajanje.png","graf_sp_fenologija.png"]},"napomena":"…"}
```

`SP_SEZONA`:
```json
{"vrsta":"SP","naziv":"CLMS_WSI_SP_020m_T34TDP_20170901P1Y_S2_V100","oznaka":"P1Y-V100-2cb83f5e","sezona":"2017/2018",
 "datum_proizvoda":"2017-09-01","rezolucija_m":20,"dan_0":"2017-09-01","dana_u_sezoni":365,
 "pravila":{"raw":SP_STAT,"qa1":SP_STAT},
 "kvalitet":{"scd_qa_pct_povrsine":{"0":0.0,"1":32.48,"2":0.02,"3":67.5},"scd_qa_nema_pct":0.0,"scd_qa_3_zbog_scd_ispod_60_pct":39.62,
             "nobs":{"sredina":…,"medijana":51,…},"sco_qa_dana":{…},"scm_qa_dana":{…},"opis_klasa":{"0":"висок",…}},
 "karte":{"scd":"karta-2017-09-01-SP-P1Y-V100-2cb83f5e-scd.png","sco":"…","scm":"…","qa":"…"},
 "atlas":{"scd":{"png":"sloj-…-scd.png","granice":[[S,W],[N,E]]},"sco":{…},"scm":{…},"qa":{…}},"upozorenje":"…"}
```

`SP_STAT`: `valid_ha`, `valid_pct`, `bez_osmatranja_pct`, `statut`,
`scd_dana` `{sredina, sd, p10, medijana, p90, min, max}` (дана, пондерисано површином пиксела у ПИО),
`scd_hektar_dana`, `scd_klase_ha` (0 / 1–29 / 30–59 / 60–89 / 90–119 / ≥120 дана), `ha_scd_ge_60`,
`pocetak_SCO` и `kraj_SCM` `{definisano_ha, definisano_pct_validne, p10_dan, p10_datum, medijana_dan, medijana_datum, p90_dan, p90_datum, najraniji_datum, najkasniji_datum}`.

Значење (проверено на стварним подацима): SCD = број дана са снегом; SCO и SCM = почетак и крај **најдужег** снежног периода,
као дан сезоне (0 = 1. септембар), дефинисани само где је SCD ≥ 60 дана; SCD-QA 0 висок … 3 минималан, а Copernicus даје 3 сваком
пикселу са SCD < 60, па `qa1` систематски изоставља краће трајање. Карте: `karta_scd/sco/scm/qa`, класе фиксне за све сезоне
(трајање по 30 дана, почетак и крај по календарском месецу), „нема податка“ сива шрафура, „није дефинисано (SCD < 60)“ светлосива.

Провера: сезона 2017/2018 се тачно поклапа са ранијом табелом v0.14 (просек 66,69 дана, медијана 72, P10 17, P90 106,
117.924,8 ha·дана, 1.067,7 ha са ≥ 60 дана, почетак медијана 26. 11. 2017, крај 28. 1. 2018).

Пратеће: `sp-sezone.csv` (ред по сезони и правилу), `graf_sp_trajanje.png`, `graf_sp_fenologija.png`.

## 3. Климатолошка статистика — `api-klimatologija.json`

`tekuca_sezona`, `sezone[]` (2016/2017 → текућа), `pragovi` `{prihvacen_dan_valid_pct: 80, ispod_5_pct: 5, sneg_pct: 50}`,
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
(алгоритам и његов SHA, мрежа, формула еквивалентне површине), `skupovi[]`, `izvrsenje`, `promene_seme`.

## 9. Дијагностика — `api-dijagnostika.json`

`nivo` `ok|upozorenje|kriticno`, `nalazi[]` `{nivo, kod, opis, broj, primeri[≤5]}`, `izvrsenje`, `baza`.

| Код | Ниво |
|---|---|
| `neuspesno_preuzimanje` | упозорење; критично после 3 покушаја |
| `ostecene_ili_nestale_datoteke` | критично |
| `nepotpuna_obrada` | упозорење |
| `nova_verzija_proizvoda` | упозорење (анализа чека проверу QA правила) |
| `greska_u_statistici` | критично (толеранција 0,01 ha; површина ПИО мора бити 1.768,23 ± 0,05 ha; за SP и доследност трајања, класа, SCO ≤ SCM и збира QA) |
| `prekid_azuriranja` | упозорење (последњи производ старији од 5 дана; спољни узрок) |
| `nema_dnevnog_izvrsenja` | упозорење (више од 36 сати) |
| `neuspesan_prenos` | критично |
| `neuspeh_u_izvrsenju` | упозорење |

Критично стање обара GitHub извршење (црвено), па GitHub власнику репозиторијума шаље обавештење.
Ова датотека није за јавну насловну; служи управнику и ChatGPT-у.

## Компатибилност

`status.json` и `index.json` остају у облику прве верзије за постојећу пробну страницу.
Свака промена структуре повећава `schema_version`. `api-dijagnostika.json` је остао на шеми 1 (структура није мењана).

## Промене шеме 1 → 2

| Шема 1 | Шема 2 |
|---|---|
| `klasa_dana: "bez_snega"` | `klasa_dana: "ispod_5_pct"` (исти праг, исправљен назив) |
| `pragovi.bez_snega_pct` | `pragovi.ispod_5_pct` |
| `karta-<датум>-<врста>-<правило>.png`, `sloj-…` | `karta-<датум>-<врста>-<осматрање>-<верзија>-<ревизија>-<правило>.png` |
| назив карте састављан из датума | `karte` из статистике производа (тачан назив) |
| `osmatranje_utc` описан као листа | објекат `{start_utc, end_utc, source}` |
| SP без анализе | `api-sp.json`, `sp-sezone.csv`, два графикона, четири карте и четири слоја по сезони; `godisnji_SP` у атласу |
| — | `oznaka` у сваком `PROIZVOD`, `datuma_sa_vise_osmatranja`, `legende_SP`, `nazivi_slojeva` |

`podaci.php` и даље служи и старе називе (датотеке из верзије 2.0 на одредишту), а `atlas.js` преводи стари код `bez_snega`.
