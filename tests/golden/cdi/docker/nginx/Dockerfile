FROM jonasal/nginx-certbot:6.2.0-nginx1.31.9-alpine
RUN apk add --no-cache libcap logrotate && setcap cap_setgid=ep /bin/busybox
ARG SANDBOX_USER=agent
ARG SANDBOX_GROUP=agent
ARG SANDBOX_UID=10001
ARG SANDBOX_GID=10001
RUN addgroup -g "$SANDBOX_GID" -S "$SANDBOX_GROUP" && adduser -s /bin/sh -G "$SANDBOX_GROUP" -S -u "$SANDBOX_UID" "$SANDBOX_USER"
RUN mkdir -p /etc/letsencrypt /etc/local_ca /etc/nginx/routes-enabled \
    /var/cache/nginx /var/lib/letsencrypt /var/log/letsencrypt /var/log/nginx /var/www/letsencrypt && \
    chown -R "$SANDBOX_USER:$SANDBOX_GROUP" /etc/letsencrypt /etc/local_ca /etc/nginx \
    /var/cache/nginx /var/lib/letsencrypt /var/log/letsencrypt /var/log/nginx /var/www/letsencrypt
RUN sed -i 's|^exec "\$@"|crond\n/usr/local/bin/watch-keys.sh \&\nexec "$@"|' /docker-entrypoint.sh && \
    mv /etc/crontabs/root "/etc/crontabs/$SANDBOX_USER" && \
    chown root:root "/etc/crontabs/$SANDBOX_USER" && chmod 644 "/etc/crontabs/$SANDBOX_USER"
COPY logrotate /etc/logrotate.d/nginx
RUN chown root:root /etc/logrotate.d/nginx && chmod 644 /etc/logrotate.d/nginx && \
    sed -i "s/@SANDBOX_USER@/$SANDBOX_USER/g; s/@SANDBOX_GROUP@/$SANDBOX_GROUP/g" /etc/logrotate.d/nginx && \
    sed -i "s|/usr/sbin/logrotate /etc/logrotate.conf|/usr/sbin/logrotate -s /home/$SANDBOX_USER/logrotate.status /etc/logrotate.conf|" /etc/periodic/daily/logrotate
COPY --chown=${SANDBOX_USER}:${SANDBOX_GROUP} nginx.conf /etc/nginx/nginx.conf
COPY --chown=${SANDBOX_USER}:${SANDBOX_GROUP} nginx.conf.template /etc/nginx/templates/nginx.conf.template
COPY --chown=${SANDBOX_USER}:${SANDBOX_GROUP} routes/ /etc/nginx/routes-enabled/
COPY --chown=${SANDBOX_USER}:${SANDBOX_GROUP} admin/ /usr/share/nginx/admin/
COPY watch-keys.sh /usr/local/bin/watch-keys.sh
RUN chmod 755 /usr/local/bin/watch-keys.sh
USER ${SANDBOX_USER}:${SANDBOX_GROUP}
