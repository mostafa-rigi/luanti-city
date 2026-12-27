#!/bin/bash
set -e
PORT="${PORT:-8080}"
mkdir -p /data/world/worldmods/daylight
cat > /data/luanti.conf <<EOF
server_name = Luanti City
server_description = Persistent city for Mostafa
motd = Welcome to Luanti City
port = 30000
creative_mode = true
enable_damage = false
default_privs = interact, shout, fly, fast
max_users = 10
max_block_send_distance = 3
block_send_optimize_distance = 1
max_simultaneous_block_sends_per_client = 1
max_simultaneous_block_sends_server_total = 4
active_block_range = 1
enable_client_modding = false
time_speed = 0
EOF
cat > /data/world/worldmods/daylight/mod.conf <<EOF
name = daylight
EOF
cat > /data/world/worldmods/daylight/init.lua <<EOF
minetest.register_on_joinplayer(function(player)
  minetest.set_timeofday(0.5)
  local y = minetest.get_spawn_level(0, 0)
  if y then player:set_pos({x = 0, y = y + 2, z = 0}) end
end)
EOF
cat > /data/settings.toml <<EOF
[[serve]]
protocol = "ws"
bind_address = "[::]:8081"
[http_proxy]
allowed_hosts = []
EOF
chown -R luanti:luanti /data || true
cd /data
export HOME=/data
runuser -u luanti -- /usr/bin/luantiserver --config /data/luanti.conf --world /data/world --gameid minetest_game &
/usr/local/bin/lwproxy &
# Relay is the public face now; Luanti crashing must not kill it.
exec python3 /usr/local/bin/relay.py
