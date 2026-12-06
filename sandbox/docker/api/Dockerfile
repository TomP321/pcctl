FROM python:3.14-slim
ARG SANDBOX_USER=agent
ARG SANDBOX_GROUP=agent
ARG SANDBOX_UID=10001
ARG SANDBOX_GID=10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends busybox-static libcap2-bin logrotate && rm -rf /var/lib/apt/lists/* && \
    groupadd -g "$SANDBOX_GID" "$SANDBOX_GROUP" && useradd -m -u "$SANDBOX_UID" -g "$SANDBOX_GROUP" "$SANDBOX_USER" && \
    setcap cap_setgid=ep /bin/busybox && mkdir -p /etc/crontabs /var/log/api && chown "$SANDBOX_USER:$SANDBOX_GROUP" /var/log/api
WORKDIR /app
COPY --from=sources pyproject.toml /app/
RUN pip install uv && uv pip install --system -r pyproject.toml
COPY --from=sources sandboxapi /app/sandboxapi
COPY --from=sources alembic.ini /app/
COPY --from=share prices.json /app/default-prices.json
COPY logrotate /etc/logrotate.d/api
RUN sed -i "s/@SANDBOX_USER@/$SANDBOX_USER/g; s/@SANDBOX_GROUP@/$SANDBOX_GROUP/g" /etc/logrotate.d/api && \
    echo "0 0 * * * /usr/sbin/logrotate -s /home/$SANDBOX_USER/logrotate.status /etc/logrotate.d/api" > /etc/crontabs/root && \
    mv /etc/crontabs/root "/etc/crontabs/$SANDBOX_USER"
COPY docker-entrypoint.sh manage /usr/local/bin/
RUN chmod 755 /usr/local/bin/docker-entrypoint.sh /usr/local/bin/manage
USER ${SANDBOX_USER}:${SANDBOX_GROUP}
ENTRYPOINT ["docker-entrypoint.sh"]
