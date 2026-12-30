ARG PHP_VERSION=8.5
ARG NODE_VERSION=24

FROM node:${NODE_VERSION}-bookworm-slim AS node
FROM composer:2 AS composer
FROM axllent/mailpit:v1.35 AS mailpit
FROM php:${PHP_VERSION}-fpm-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git libicu-dev libpq-dev libzip-dev unzip \
    && docker-php-ext-install bcmath intl pcntl pdo_mysql pdo_pgsql zip \
    && pecl install redis pcov \
    && docker-php-ext-enable redis pcov \
    && echo "memory_limit = -1" > "$PHP_INI_DIR/conf.d/loko-memory.ini" \
    && rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/ /usr/local/lib/node_modules/
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY --from=composer /usr/bin/composer /usr/local/bin/composer
COPY --from=loko_ca root.crt /usr/local/share/ca-certificates/loko.crt
RUN update-ca-certificates

RUN install -d -m 1777 /run/loko-fpm/sockets
COPY fpm.conf /usr/local/etc/php-fpm.d/zzzz-loko.conf

COPY --from=mailpit /mailpit /usr/local/bin/mailpit
RUN ln -s /usr/local/bin/mailpit /usr/sbin/sendmail
ENV MP_SENDMAIL_SMTP_ADDR=mailpit.loko.test:1025
COPY mail.ini $PHP_INI_DIR/conf.d/loko-mail.ini
COPY vite.mjs /usr/local/share/loko/vite.mjs
