# Сервер piorajac.rs: трајно чување, пресељење и пробни јавни сервис

GitHub ради сву обраду. Сервер само чува резултате и приказује изведене податке.
Сирови сателитски растери и историјска архива остају у приватној фасцикли и никад се не објављују.
Све што је овде описано чека да cPanel поново буде доступан.

## 1. Приватна фасцикла и посебан FTP налог (cPanel)

1. cPanel → **FTP Accounts** → Add FTP Account.
   - Log In: `sneg-github`
   - Directory: `snezna-laboratorija` (изван `public_html`)
   - Quota: 5 GB (историјска архива око 0,19 GB, база са резултатима око 0,08 GB, атлас свих сезона око 0,02 GB; годишњи раст мали)
2. Не користити главни cPanel налог. Овај налог види само своју фасциклу.
3. Лозинку налога не слати у чет и не уписивати у фајлове.

Фасцикле прави ток сам: `dnevni-proizvodi`, `rezultati-ulaz`, `baza`, `backup`, `logovi`, `javno`,
`istorijska-arhiva`, `atlas`.

## 2. GitHub Secrets

https://github.com/suvoborskirajac/rajac-sneg/settings/secrets/actions → New repository secret:

| Име | Вредност |
|---|---|
| `RAJAC_FTPS_HOST` | FTP сервер из cPanel-а (Configure FTP Client → FTP Server). Ако име сајта не прође проверу TLS сертификата, уписати име сервера домаћина |
| `RAJAC_FTPS_USER` | пуно корисничко име FTP налога, нпр. `sneg-github@piorajac.rs` |
| `RAJAC_FTPS_PASSWORD` | лозинка FTP налога |
| `RAJAC_FTPS_PORT` | само ако није 21 |
| `RAJAC_FTPS_ROOT` | само ако налог не почиње у `snezna-laboratorija` |

Веза је увек FTPS (TLS, провера сертификата, шифровани пренос). Обичан FTP се не користи.

## 3. Пренос на сервер, тачно овим редом

Све у GitHub → Actions → Run workflow. Сваки корак проверава SHA-256 прочитан са сервера.

1. **RAJAC - Cuvanje arhive** → `prenos_na_server = да`.
   Свих 12 историјских пакета иде у `istorijska-arhiva/`; последњи посао „stanje-servera“ мора бити зелен.
2. **RAJAC - Preseljenje laboratorije na server** → `cilj = server`.
   Пресељава базу (3.952 производа), резултате анализа, јавне изводе и слојеве атласа свих сезона,
   без новог преузимања са Copernicus-а. Ако сервер већ има другу базу, пресељење стаје без измена.
3. **RAJAC - Snezna laboratorija** → `mode = provera`, `odrediste = server`. Мора бити зелено.
4. Исти ток → `mode = daily`, `odrediste = server`, двапут. Друго извршење не сме ништа ново да преузме.
5. Тек тада, уз одобрење управника: у `.github/workflows/rajac-laboratorija.yml` уклонити `#` испред
   `schedule:` и `- cron: '23 7 * * *'` (8.23 по нашем времену зими).

Ако било који корак није зелен, поновити га; ништа се не брише и ништа се не преписује.

## 4. Пробни јавни сервис (само уз одобрење)

Садржај фасцикле `javni-proba/` (у ZIP-у `snezni-pokrivac-proba.zip`).
Распакујте у **public_html/meteoroloski-servis/snezni-pokrivac-proba/**

- https://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/ (стање, карте, ток сезоне, поређење сезона)
- https://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/atlas.html (интерактивни атлас)

`podaci.php` чита само белу листу изведених датотека из `snezna-laboratorija/javno/`
(слојеве старијих сезона из пакета `snezna-laboratorija/atlas/atlas-YYYY-YYYY.zip`, потребан PHP додатак zip који cPanel има подразумевано) и само ако се поклапају са SHA-256 маркером.
Ако је приватна фасцикла на другом месту, копирати `podesavanje-primer.php` у `podesavanje.php` и уписати путању (без лозинки).
Странице имају `noindex`. Leaflet је у фасцикли `leaflet/`, без спољних библиотека; једино спољно је подлога Esri World Imagery.
Постојећи `/amsrajac/sneg/` и метеоролошки сервис се не мењају.

После одобрења, иста фасцикла се копира у `public_html/meteoroloski-servis/snezni-pokrivac/` и уклања се `noindex`
(ред у `.htaccess` и `<meta name="robots">` у обе странице).
