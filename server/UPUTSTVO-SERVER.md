# Сервер piorajac.rs: трајно чување и пробни јавни сервис

GitHub ради сву обраду. Сервер само чува резултате и приказује изведене податке.
Сирови сателитски растери остају у приватној фасцикли и никада се не објављују.

## 1. Приватна фасцикла и посебан FTP налог (cPanel)

1. cPanel → **FTP Accounts** → Add FTP Account.
   - Log In: `sneg-github` (или слично)
   - Directory: `snezna-laboratorija` (изван `public_html`; cPanel пише путању у односу на кућну фасциклу)
   - Quota: 5 GB је довољно за много сезона
2. Не користити главни cPanel налог. Овај налог види само своју фасциклу.
3. Лозинку налога не слати у чет и не уписивати у фајлове.

Структуру `dnevni-proizvodi, rezultati-ulaz, baza, backup, logovi, javno` прави ток сам при првом преносу.

## 2. GitHub Secrets

https://github.com/suvoborskirajac/rajac-sneg/settings/secrets/actions → New repository secret:

| Име | Вредност |
|---|---|
| `RAJAC_FTPS_HOST` | име FTP сервера из cPanel-а (Configure FTP Client → FTP Server). Ако име сајта не прође проверу TLS сертификата, уписати име сервера домаћина, нпр. оно које пише у cPanel-у горе лево |
| `RAJAC_FTPS_USER` | пуно корисничко име FTP налога, нпр. `sneg-github@piorajac.rs` |
| `RAJAC_FTPS_PASSWORD` | лозинка FTP налога |
| `RAJAC_FTPS_PORT` | само ако није 21 |

Веза је увек FTPS (TLS, провера сертификата, шифровани пренос). Обичан FTP се не користи.

## 3. Прва провера сервера

Actions → „RAJAC - Snezna laboratorija (operativni tok)“ → Run workflow:
`mode = provera`, `odrediste = server`. Затим `mode = backfill`, `odrediste = server`, `from_date = 2026-09-01`.
Тек после успешног `backfill` и поновљеног `daily` без нових преузимања укључује се дневни распоред.

## 4. Пробни јавни сервис

Садржај фасцикле `javni-proba/` распаковати у
`public_html/meteoroloski-servis/snezni-pokrivac-proba/`.
Адреса: https://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/

- `podaci.php` чита само белу листу изведених датотека из `snezna-laboratorija/javno/` и само ако се поклапају са SHA-256 маркером.
- Ако је приватна фасцикла на другом месту, копирати `podesavanje-primer.php` у `podesavanje.php` и уписати путању (без лозинки).
- Страница има `noindex` док управник не одобри јавно објављивање.
- Постојећи `/amsrajac/sneg/` и метеоролошки сервис се не мењају.

После одобрења, иста фасцикла се копира у `public_html/meteoroloski-servis/snezni-pokrivac/` и уклања се `noindex`.
