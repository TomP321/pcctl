FROM postgres:18-alpine
ARG SANDBOX_USER=agent
ARG SANDBOX_GROUP=agent
ARG SANDBOX_UID=10001
ARG SANDBOX_GID=10001
RUN apk add --no-cache libcap logrotate && setcap cap_setgid=ep /bin/busybox && \
    addgroup -g "$SANDBOX_GID" -S "$SANDBOX_GROUP" && adduser -s /bin/sh -G "$SANDBOX_GROUP" -S -u "$SANDBOX_UID" "$SANDBOX_USER" && \
    mkdir -p /var/lib/postgresql/data /var/log/postgresql /var/run/postgresql && \
    chown -R "$SANDBOX_USER:$SANDBOX_GROUP" /var/lib/postgresql /var/log/postgresql /var/run/postgresql
ENV PGDATA=/var/lib/postgresql/data
RUN sed -i 's/^\([[:space:]]*\)exec "\$@"/\1crond\n\1exec "$@"/' /usr/local/bin/docker-entrypoint.sh && \
    mv /etc/crontabs/root "/etc/crontabs/$SANDBOX_USER" && \
    sed -i "s|/usr/sbin/logrotate /etc/logrotate.conf|/usr/sbin/logrotate -s /home/$SANDBOX_USER/logrotate.status /etc/logrotate.conf|" /etc/periodic/daily/logrotate
COPY logrotate /etc/logrotate.d/postgres
RUN sed -i "s/@SANDBOX_USER@/$SANDBOX_USER/g; s/@SANDBOX_GROUP@/$SANDBOX_GROUP/g" /etc/logrotate.d/postgres
USER ${SANDBOX_USER}:${SANDBOX_GROUP}
CMD ["postgres", "-c", "logging_collector=on", "-c", "log_directory=/var/log/postgresql", "-c", "log_filename=postgres.log", "-c", "log_rotation_age=0", "-c", "log_rotation_size=0", "-c", "password_encryption=scram-sha-256"]
