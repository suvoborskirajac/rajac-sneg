# Заштита пробног сервиса лозинком

Пробне странице снежне лабораторије (`snezni-pokrivac-proba/`) не смеју бити јавно доступне док их управљач не одобри.
Ознака `noindex, nofollow` у страницама **није контрола приступа**: она само моли претраживаче да страницу не приказују.
Свако ко зна адресу и даље може да је отвори, а претраживач може да је пронађе преко линка са друге странице.
Зато пробни директоријум треба заштитити лозинком на серверу.

## Основна правила

- Лозинку бира управљач. Не шаље се у чет, мејл, Git, ZIP ни у лог.
- Користи се посебан налог само за преглед пробе (на пример `proba-sneg`), никако главни cPanel налог.
- Заштита ради само преко HTTPS везе. Преко обичног HTTP-а лозинка би путовала нешифрована.
- Датотека са лозинкама (`.htpasswd`) стоји **изван** `public_html`, да се не може преузети са сајта.
- Приватни подаци (`snezna-laboratorija/`) већ стоје изван `public_html` и служе се само преко `podaci.php`.
  Заштита директоријума покрива и `podaci.php`, па без лозинке нису доступни ни JSON ни слојеви атласа.

## Начин 1: cPanel „Directory Privacy“ (препоручено)

1. cPanel → **Files** → **Directory Privacy**.
2. Отворити `public_html` → `meteoroloski-servis` → поред `snezni-pokrivac-proba` кликнути **Edit**.
3. Укључити **Password protect this directory**, у поље име уписати `Snezna laboratorija - proba`, **Save**.
4. У делу **Create User** уписати корисничко име (нпр. `proba-sneg`) и лозинку, **Save**.
5. cPanel сам прави `.htaccess` у директоријуму и чува лозинку у `/home/<налог>/.htpasswds/...`, изван `public_html`.
6. Провера (видети доле).

Укидање заштите после одобрења: исти екран, искључити **Password protect this directory**.

## Начин 2: ручно, ако Directory Privacy није доступан

У `public_html/meteoroloski-servis/snezni-pokrivac-proba/.htaccess` (пример: `server/javni-proba/htaccess-primer.txt`):

```apache
# Само HTTPS
RewriteEngine On
RewriteCond %{HTTPS} !=on
RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [R=301,L]

# Лозинка
AuthType Basic
AuthName "Snezna laboratorija - proba"
AuthUserFile /home/NALOG/.htpasswds/snezni-pokrivac-proba/passwd
Require valid-user

# Без индекса директоријума и без кеширања у заједничким кешевима
Options -Indexes
Header always set Cache-Control "private"
Header always set X-Robots-Tag "noindex, nofollow"
```

Датотеку лозинке прави управљач у cPanel терминалу (лозинка се укуца, не пише се у команду):

```bash
mkdir -p ~/.htpasswds/snezni-pokrivac-proba
htpasswd -c -B ~/.htpasswds/snezni-pokrivac-proba/passwd proba-sneg
chmod 640 ~/.htpasswds/snezni-pokrivac-proba/passwd
```

`NALOG` у `.htaccess` заменити стварним именом cPanel налога. Ако терминал није доступан, користити Начин 1.

## Провера заштите

Из прегледача у приватном прозору:

1. https://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/ тражи лозинку.
2. https://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/podaci.php?f=status.json без лозинке враћа **401**, не податке.
3. http://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/ (без `s`) преусмерава на HTTPS пре питања за лозинку.
4. Погрешна лозинка не пушта.

Или из терминала (без лозинке у команди):

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://piorajac.rs/meteoroloski-servis/snezni-pokrivac-proba/podaci.php?f=status.json
# очекује се 401
```

## Шта заштита не мења

- Метеоролошки сервис, `/amsrajac/sneg/` и камерски систем се не дирају.
- GitHub токови рада и пренос преко FTPS-а раде као и пре: пишу у приватну фасциклу изван `public_html`, не кроз веб.
- Јавна објава је посебан корак, тек по одобрењу управљача.
