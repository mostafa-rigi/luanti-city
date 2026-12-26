#!/bin/bash
set -e
PORT="${PORT:-8080}"
mkdir -p /data/world
cat > /data/luanti.conf <<EOF
server_name = Luanti City
server_description = Persistent city for Mostafa
motd = Welcome to Luanti City
port = 30000
creative_mode = true
enable_damage = false
default_privs = interact, shout, fly, fast
max_users = 10
EOF
cat > /data/settings.toml <<EOF
[[serve]]
protocol = "ws"
bind_address = "[::]:$PORT"
[http_proxy]
allowed_hosts = {}
EOF
chown -R luanti:luanti /data || true
cd /data
export HOME=/data
runuser -u luanti -- /usr/bin/luantiserver --config /data/luanti.conf --world /data/world --gameid minetest_game &
/usr/local/bin/lwproxy /data/settings.toml &
wait -n
exit 1
