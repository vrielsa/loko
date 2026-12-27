# Loko

Loko draait Laravel-projecten lokaal met Docker Compose. Elk project legt zijn
template, versies en extra services vast in een `.loko`-bestand.

## Installeren

Installeer Python 3.9 of nieuwer, OpenSSL 1.1.1 of nieuwer, Docker en de Docker
Compose-plugin 5.7.0 of nieuwer met BuildKit-ondersteuning. Zet daarna
vanuit deze repository `loko` op je `PATH` met een symlink.

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/loko" "$HOME/.local/bin/loko"
export PATH="$HOME/.local/bin:$PATH"
```

Voeg de laatste regel toe aan je shellconfiguratie als de map nog niet op je
`PATH` staat. Bewaar de Loko-repository op dezelfde locatie als je de symlink
blijft gebruiken. Het uitvoerbare script laadt de templates uit die repository.

## Een Laravel-project starten

Kopieer [`.loko.example`](.loko.example) als `.loko` naar de projectroot. Kies
een unieke `PROJECT_NAME` per project. Gebruik de normale Laravel-setup voor je
`.env`.

```sh
loko start
loko ssh
```

In de appshell kun je bijvoorbeeld `composer install` en `npm ci` draaien als
het project dat nodig heeft. Loko vindt `.loko` ook vanuit een submap.

```sh
loko art list
loko art migrate --pretend
loko stop
```

## Gedeelde services en domeinen

`loko service start` start de gedeelde Compose-stack vanuit elke map.
`loko service stop` stopt die stack en bewaart de netwerken, volumes en
projectroutes. Zolang Traefik uitstaat, zijn de projectdomeinen op je laptop
onbereikbaar. De projectcontainers blijven draaien.
`loko start` zorgt ook dat die stack draait en registreert het projectdomein.
Eén Traefik-container publiceert poorten 80 en 443 op `127.0.0.1`. Hij stuurt
HTTP door naar HTTPS en routeert per domein naar de juiste Caddy-container.
Caddy serveert `public/` en geeft PHP-verzoeken via een projectspecifieke
Unix-socket door aan PHP-FPM.

Voeg de projectdomeinen op je laptop toe aan `/etc/hosts`. Voor twee projecten
kan dat op één regel.

```text
127.0.0.1 example-project.loko.test andere-app.loko.test traefik.loko.test mailpit.loko.test
```

Laat Loko de lokale root-CA aanmaken en het pad naar het publieke
rootcertificaat tonen.

```sh
loko service ca
```

Importeer dat `root.crt` één keer als vertrouwde certificaatautoriteit
op je laptop. Als je browser een eigen certificaatopslag gebruikt, importeer
het daar ook. Voer `loko service start` en daarna `loko start` uit in elk
project dat al draaide.

Open `https://example-project.loko.test` in je browser en gebruik dat adres
ook als `APP_URL` in Laravel. Containers op het gedeelde netwerk kunnen
dezelfde URL gebruiken via Docker-DNS, rechtstreeks naar de Caddy van het
doelproject. De Loko-appimages vertrouwen de publieke root-CA. Bij
`loko stop` verwijdert Loko de projectroute en houdt het de andere projecten
en gedeelde services draaiende.

Open het Traefik-dashboard op `https://traefik.loko.test`.
De projectnaam `traefik` is gereserveerd voor dit adres.

Bestaande `.loko`-bestanden met `APP_PORT` blijven leesbaar. Alle projecten
gebruiken de gedeelde poorten 80 en 443. Werk bestaande hostnamen voor
databases en brokers bij naar de projectgebonden namen hieronder.

Op Linux met rootless Docker moet RootlessKit poorten 80 en 443 mogen publiceren.
Volg zo nodig de [Docker-instructies voor geprivilegieerde poorten](https://docs.docker.com/engine/security/rootless/tips/#exposing-privileged-ports).
Loko gebruikt bij rootless Docker de UID en GID die binnen de container
overeenkomen met de gebruiker van de Docker-daemon op de laptop.

## Lokale e-mail met Mailpit

`loko service start` start ook Mailpit. Voeg `mailpit.loko.test` toe aan je
`/etc/hosts` zoals hierboven en open `https://mailpit.loko.test` om de
opgevangen mails te bekijken. De inbox blijft bewaard bij `loko service stop`.
De projectnaam `mailpit` is gereserveerd voor dit adres.

Na `loko start` gebruikt PHP’s `mail()` in de Laravel-appcontainer automatisch
Mailpit. Laravel gebruikt zijn eigen mailtransport. Zet in de lokale `.env`
`MAIL_MAILER=sendmail` om ook dat transport via Mailpit te laten lopen. Als
Laravel zijn configuratie cachet, voer dan `loko art config:clear` uit.
Projecten met een SMTP-client kunnen binnen het gedeelde netwerk verbinden
met `mailpit.loko.test:1025`.

## Extra services

Gebruik de projectgebonden servicenaam op het gedeelde netwerk. Vervang
`<project>` door de `PROJECT_NAME` van het doelproject. Zet de bijbehorende
optie op `true` in `.loko` en voer `loko start` opnieuw uit.
Pas ook korte hostnamen zoals `DB_HOST=postgres` en `REDIS_HOST=redis` aan
in bestaande `.env`-bestanden. Docker registreert de korte servicenamen
op het gedeelde netwerk niet meer.

| Optie | Host | Poort | Lokale instellingen |
| --- | --- | --- | --- |
| `REDIS_ENABLED` | `redis.<project>.loko.test` | 6379 | Geen wachtwoord |
| `RABBITMQ_ENABLED` | `rabbitmq.<project>.loko.test` | 5672 | Gebruiker en wachtwoord `loko` |
| `MYSQL_ENABLED` | `mysql.<project>.loko.test` | 3306 | Database, gebruiker en wachtwoord `loko` |
| `POSTGRES_ENABLED` | `postgres.<project>.loko.test` | 5432 | Database, gebruiker en wachtwoord `loko` |

De extra services hebben geen gepubliceerde hostpoorten. Docker bewaart hun
data in projectgebonden volumes, ook bij `loko stop` of wanneer je een
service uitschakelt. Loko gebruikt de standaardversies uit [`.loko.example`](.loko.example)
als je de `*_VERSION`-regels weglaat. De PHP- en Node-versies moeten beschikbaar zijn als
officiële images met respectievelijk de tags `<versie>-fpm-bookworm` en
`<versie>-bookworm-slim`.

RabbitMQ kan als broker draaien. Workerconfiguratie volgt zodra het formaat
voor de workerdefinities vastligt.

## Een template toevoegen

Maak onder `templates/` een map met `compose.yaml` en `template.json`. In
[`templates/laravel/template.json`](templates/laravel/template.json) zie je
hoe `app_service` de container voor `loko ssh` en templatecommando’s kiest.
`web_service` bepaalt welke service Loko start en waar Traefik naartoe routeert.
Als het twee aparte services zijn, laat de webservice afhangen van de app.

Geef de webservice de netwerkaliassen `<project>.loko.test` en
`<web_service>.<project>.loko.test` op het standaardnetwerk. Voor HTTPS op
poort 443 staan `cert.pem` en `key.pem` in `LOKO_TLS_DIR`. De optionele
services en het gedeelde netwerk komen uit
[`templates/project-services.yaml`](templates/project-services.yaml).

Met `defaults` leg je standaardversies voor het template vast. Met
`commands` geef je extra CLI-commando’s op als argumentlijsten voor de
appcontainer. Loko geeft verdere argumenten ongewijzigd door.
