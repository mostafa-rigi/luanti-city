FROM rust:1-slim-trixie AS proxy
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates pkg-config && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 https://github.com/paradust7/lwproxy.git /src && cd /src && cargo build --release

FROM ghcr.io/ronoaldo/luantiserver:stable
USER root
COPY --from=proxy /src/target/release/lwproxy /usr/local/bin/lwproxy
COPY start.sh /usr/local/bin/start.sh
COPY relay.py /usr/local/bin/relay.py
COPY app.html /usr/local/bin/app.html
COPY game.html /usr/local/bin/game.html
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
RUN chmod +x /usr/local/bin/lwproxy /usr/local/bin/start.sh && mkdir -p /data
ENV HOME=/data
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/start.sh"]
