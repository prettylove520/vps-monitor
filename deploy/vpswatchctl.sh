#!/usr/bin/env bash
# VPS Watch v1 server tool: install, upgrade to a GitHub Release, roll back, move over from v0.6.
#
#   sudo bash vpswatchctl.sh install [版本]      安装（检测到 v0.6 时自动导入它的数据并停用旧服务）
#   sudo vpswatchctl upgrade [版本]              升级到最新 Release 或指定版本，失败自动退回
#   sudo vpswatchctl rollback [--yes]            退回上一个版本
#   sudo vpswatchctl revert-v0                   停用 v1，重新启用原来的 v0.6（v0.6 的数据没动过）
#   sudo vpswatchctl status
#
# Only tagged releases are installed, never a branch. Every download is checked against the release's SHA256SUMS.
# --from DIR installs a wheel and SHA256SUMS from a local directory instead of GitHub (offline, tests).
set -euo pipefail

REPO=${VPSWATCH_REPO:-prettylove520/vps-monitor}
APP=${APP:-/opt/vpswatch}
DATA=${DATA:-/var/lib/vpswatch}
ENV_FILE=${ENV_FILE:-/etc/vpswatch.env}
BACKUPS=${BACKUPS:-/var/backups/vpswatch}
UNIT_DIR=${UNIT_DIR:-/etc/systemd/system}
CTL_PATH=${CTL_PATH:-/usr/local/sbin/vpswatchctl}
SYSTEMCTL=${SYSTEMCTL:-systemctl}
PYTHON=${PYTHON:-python3}
OWNER=${OWNER:-vpswatch}
AS_OWNER=${AS_OWNER:-runuser -u $OWNER --}
PORT=${PORT:-18080}
HEALTH_TRIES=${HEALTH_TRIES:-30}
V0_DATA=${V0_DATA:-/var/lib/vps-watch}
V0_ENV=${V0_ENV:-/etc/vps-watch.env}
V0_UNITS="vps-watch-web vps-watch-worker vps-watch-update.path"
KEEP=5
FROM=''
WORK=''

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }
cleanup() { [ -z "$WORK" ] || rm -rf -- "$WORK"; }
trap cleanup EXIT

need_root() { [ "${VPSWATCH_ALLOW_NONROOT:-}" = 1 ] || [ "$(id -u)" = 0 ] || die '请用 sudo 运行'; }

current_version() { # empty when nothing is installed
    [ -L "$APP/current" ] && basename "$(readlink "$APP/current")" || true
}

latest_tag() {
    curl -fsSL --max-time 30 --proto '=https' "https://api.github.com/repos/$REPO/releases/latest" |
        "$PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])'
}

valid_version() { printf '%s' "$1" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; }

fetch_release() { # version -> $WORK/vpswatch-VERSION-py3-none-any.whl, checked
    local version=$1 wheel="vpswatch-$1-py3-none-any.whl"
    WORK=$(mktemp -d)
    if [ -n "$FROM" ]; then
        cp -- "$FROM/$wheel" "$FROM/SHA256SUMS" "$WORK/" || die "在 $FROM 里找不到 $wheel 或 SHA256SUMS"
    else
        local base="https://github.com/$REPO/releases/download/v$version"
        say "下载 v$version"
        curl -fsSL --max-time 300 --proto '=https' -o "$WORK/$wheel" "$base/$wheel" || die "下载 $wheel 失败"
        curl -fsSL --max-time 60 --proto '=https' -o "$WORK/SHA256SUMS" "$base/SHA256SUMS" || die '下载 SHA256SUMS 失败'
    fi
    (cd "$WORK" && grep " $wheel\$" SHA256SUMS | sha256sum -c --quiet -) || die '安装包校验失败，已停止'
    WHEEL="$WORK/$wheel"
}

prepare_release() { # version: build $APP/releases/VERSION from the checked wheel
    local version=$1 dir="$APP/releases/$1"
    if [ -x "$dir/bin/vpswatch" ] && [ "$("$dir/bin/vpswatch" version 2>/dev/null)" = "$version" ]; then
        return 0
    fi
    say "安装 v$version 到 $dir"
    rm -rf -- "$dir" # never the running release: its version differs
    if ! "$PYTHON" -m venv "$dir" || ! "$dir/bin/pip" install -q --disable-pip-version-check "$WHEEL"; then
        rm -rf -- "$dir"
        die "安装 v$version 失败（Python 依赖没装上），当前版本没有改动"
    fi
    [ "$("$dir/bin/vpswatch" version)" = "$version" ] || { rm -rf -- "$dir"; die "安装包版本不是 $version"; }
}

switch_to() { # version
    ln -sfn "releases/$1" "$APP/current.new"
    mv -Tf "$APP/current.new" "$APP/current"
}

backup_data() { # label -> BACKUP_DIR
    BACKUP_DIR="$BACKUPS/$(date +%Y%m%d-%H%M%S)-$1"
    install -d -m 700 "$BACKUPS" "$BACKUP_DIR"
    if [ -f "$DATA/vpswatch.db" ]; then
        "$PYTHON" - "$DATA/vpswatch.db" "$BACKUP_DIR/vpswatch.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=30)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PY
    fi
    [ ! -f "$DATA/secret.key" ] || cp -p -- "$DATA/secret.key" "$BACKUP_DIR/"
    ls -1d "$BACKUPS"/*/ 2>/dev/null | sort | head -n -$KEEP | while read -r d; do rm -rf -- "$d"; done
}

restore_data() { # backup dir
    [ -f "$1/vpswatch.db" ] || return 0
    cp -f -- "$1/vpswatch.db" "$DATA/vpswatch.db"
    rm -f -- "$DATA/vpswatch.db-wal" "$DATA/vpswatch.db-shm"
    chown "$OWNER:$OWNER" "$DATA/vpswatch.db" 2>/dev/null || true
    chmod 600 "$DATA/vpswatch.db"
}

schema_of() { # db file -> PRAGMA user_version
    "$PYTHON" -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("PRAGMA user_version").fetchone()[0])' "$1"
}

healthy() { # version
    if [ -n "${HEALTH_CHECK:-}" ]; then $HEALTH_CHECK "$1"; return; fi
    local i body
    for i in $(seq 1 "$HEALTH_TRIES"); do
        body=$(curl -fsS --max-time 3 "http://127.0.0.1:$PORT/healthz" 2>/dev/null || true)
        if printf '%s' "$body" | grep -q "\"version\": *\"$1\""; then return 0; fi
        sleep 2
    done
    return 1
}

install_units() {
    write_unit
    [ "$(readlink -f "$0")" = "$(readlink -f "$CTL_PATH" 2>/dev/null || true)" ] || install -m 755 "$0" "$CTL_PATH"
    "$SYSTEMCTL" daemon-reload
}

write_unit() {
    cat > "$UNIT_DIR/vpswatch.service" <<EOF
[Unit]
Description=VPS Watch
After=network-online.target
Wants=network-online.target

[Service]
User=$OWNER
Group=$OWNER
EnvironmentFile=$ENV_FILE
ExecStart=$APP/current/bin/vpswatch serve
Restart=always
RestartSec=5
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=$DATA

[Install]
WantedBy=multi-user.target
EOF
}

write_env() {
    [ -f "$ENV_FILE" ] && return 0
    local secure=1
    if [ -f "$V0_ENV" ] && grep -q '^COOKIE_SECURE=0' "$V0_ENV"; then secure=0; fi
    cat > "$ENV_FILE" <<EOF
VPSWATCH_DATA=$DATA
VPSWATCH_HOST=127.0.0.1
VPSWATCH_PORT=$PORT
# 只用 SSH 转发访问、没有 HTTPS 时设为 0
VPSWATCH_COOKIE_SECURE=$secure
VPSWATCH_TRUSTED_PROXIES=127.0.0.1/32,::1/128
EOF
    chown "root:$OWNER" "$ENV_FILE" 2>/dev/null || true
    chmod 640 "$ENV_FILE"
}

vpswatch_cli() { $AS_OWNER env VPSWATCH_DATA="$DATA" "$APP/current/bin/vpswatch" "$@"; }

v0_present() { [ -f "$V0_DATA/watch.db" ]; }

stop_v0() {
    local unit
    for unit in $V0_UNITS; do "$SYSTEMCTL" disable --now "$unit" >/dev/null 2>&1 || true; done
}

start_v0() {
    local unit
    for unit in $V0_UNITS; do "$SYSTEMCTL" enable --now "$unit" >/dev/null 2>&1 || true; done
}

import_v0() {
    say '检测到 v0.6：备份旧数据并导入任务、通知渠道和管理员密码'
    stop_v0
    backup_data v0
    "$PYTHON" - "$V0_DATA/watch.db" "$BACKUP_DIR/watch.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=30)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PY
    [ ! -f "$V0_DATA/encryption.key" ] || cp -p -- "$V0_DATA/encryption.key" "$BACKUP_DIR/"
    chown -R "$OWNER:$OWNER" "$BACKUP_DIR" 2>/dev/null || true
    chmod 711 "$BACKUPS" 2>/dev/null || true # let the service user reach its own copy
    vpswatch_cli import-v0 "$BACKUP_DIR/watch.db"
    chmod 700 "$BACKUPS" 2>/dev/null || true
    say "v0.6 的数据原样保留在 $V0_DATA，备份在 $BACKUP_DIR；需要退回时运行：vpswatchctl revert-v0"
}

cmd_install() {
    need_root
    local version=${1:-}
    if command -v apt-get >/dev/null 2>&1 && [ -z "$FROM" ]; then
        apt-get update -qq && apt-get install -y -qq python3 python3-venv curl ca-certificates >/dev/null
    fi
    [ -z "$(current_version)" ] || die "已经安装了 v$(current_version)，升级请用：vpswatchctl upgrade"
    [ -n "$version" ] || version=$(latest_tag | sed 's/^v//')
    valid_version "$version" || die "版本号不对：$version"
    id "$OWNER" >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin "$OWNER"
    install -d -m 755 "$APP" "$APP/releases"
    install -d -m 700 -o "$OWNER" -g "$OWNER" "$DATA"
    fetch_release "$version"
    prepare_release "$version"
    switch_to "$version"
    write_env
    install_units
    local migrated=0
    if v0_present && [ ! -f "$DATA/vpswatch.db" ]; then
        import_v0
        migrated=1
    fi
    if ! vpswatch_cli has-password >/dev/null 2>&1; then
        if [ -t 0 ]; then vpswatch_cli set-password; else say '还没有管理员密码，安装后运行：sudo -u vpswatch env VPSWATCH_DATA=/var/lib/vpswatch /opt/vpswatch/current/bin/vpswatch set-password'; fi
    fi
    "$SYSTEMCTL" enable --now vpswatch >/dev/null
    "$SYSTEMCTL" restart vpswatch
    if healthy "$version"; then
        say "v$version 已运行，网页监听 127.0.0.1:$PORT（原来的 nginx 反代不用改）"
    else
        if [ "$migrated" = 1 ]; then
            "$SYSTEMCTL" disable --now vpswatch >/dev/null 2>&1 || true
            start_v0
            die 'v1 没有正常启动，已重新启用 v0.6。查看原因：journalctl -u vpswatch -n 50'
        fi
        die 'v1 没有正常启动，查看原因：journalctl -u vpswatch -n 50'
    fi
}

cmd_upgrade() {
    need_root
    local old version=${1:-}
    old=$(current_version)
    [ -n "$old" ] || die '还没有安装，请先运行 install'
    [ -n "$version" ] || version=$(latest_tag | sed 's/^v//')
    valid_version "$version" || die "版本号不对：$version"
    if [ "$version" = "$old" ]; then say "已经是 v$old"; return 0; fi
    fetch_release "$version"
    prepare_release "$version"
    say "备份数据（当前 v$old）"
    backup_data "v$old"
    switch_to "$version"
    install_units
    "$SYSTEMCTL" restart vpswatch
    if healthy "$version"; then
        printf '%s\n%s\n' "$old" "$BACKUP_DIR" > "$APP/previous"
        say "已升级到 v$version。需要退回时运行：vpswatchctl rollback"
        prune_releases "$version" "$old"
        return 0
    fi
    say "v$version 没有正常启动，正在退回 v$old"
    "$SYSTEMCTL" stop vpswatch || true
    switch_to "$old"
    restore_data "$BACKUP_DIR"
    install_units
    "$SYSTEMCTL" restart vpswatch
    healthy "$old" && die "已退回 v$old，数据完好。查看原因：journalctl -u vpswatch -n 80"
    die "退回后仍未正常运行，请查看 journalctl -u vpswatch；数据备份在 $BACKUP_DIR"
}

cmd_rollback() {
    need_root
    [ -f "$APP/previous" ] || die '没有可退回的版本'
    local old backup current
    old=$(sed -n 1p "$APP/previous"); backup=$(sed -n 2p "$APP/previous"); current=$(current_version)
    [ -x "$APP/releases/$old/bin/vpswatch" ] || die "v$old 的安装目录已经不在了"
    local restore=0
    if [ -f "$backup/vpswatch.db" ] && [ "$(schema_of "$DATA/vpswatch.db")" != "$(schema_of "$backup/vpswatch.db")" ]; then
        restore=1
        if [ "${1:-}" != --yes ]; then
            die "v$current 改过数据库结构，退回需要恢复升级前的备份，升级之后的新数据会丢失。确认请加 --yes"
        fi
    fi
    "$SYSTEMCTL" stop vpswatch || true
    [ "$restore" = 0 ] || { backup_data "v$current-before-rollback"; restore_data "$backup"; }
    switch_to "$old"
    install_units
    "$SYSTEMCTL" restart vpswatch
    healthy "$old" || die "退回后没有正常运行，请查看 journalctl -u vpswatch"
    rm -f -- "$APP/previous"
    say "已退回 v$old$([ "$restore" = 0 ] || echo '，数据已恢复到升级前')"
}

cmd_revert_v0() {
    need_root
    v0_present || die "找不到 v0.6 的数据（$V0_DATA/watch.db）"
    "$SYSTEMCTL" disable --now vpswatch >/dev/null 2>&1 || true
    start_v0
    say 'v0.6 已重新启用，v1 已停用（v1 的数据保留在原处）'
}

cmd_status() {
    echo "当前版本：$(current_version || true)"
    echo "已安装：$(ls -1 "$APP/releases" 2>/dev/null | tr '\n' ' ')"
    [ ! -f "$APP/previous" ] || echo "可退回到：v$(sed -n 1p "$APP/previous")"
    "$SYSTEMCTL" is-active vpswatch || true
}

prune_releases() { # keep the given versions and the newest few
    local keep="$*" dir name
    for dir in $(ls -1dt "$APP"/releases/*/ 2>/dev/null | tail -n +4); do
        name=$(basename "$dir")
        case " $keep " in *" $name "*) continue ;; esac
        rm -rf -- "$dir"
    done
}

main() {
    local cmd=${1:-}
    shift || true
    if [ "${1:-}" = --from ]; then FROM=$2; shift 2; fi
    case "$cmd" in
        install) cmd_install "$@" ;;
        upgrade) cmd_upgrade "$@" ;;
        rollback) cmd_rollback "$@" ;;
        revert-v0) cmd_revert_v0 ;;
        status) cmd_status ;;
        *) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
    esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
