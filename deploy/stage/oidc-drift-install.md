# NX-065 · APP_HOST 漂移检查安装

仅在获准的安装窗口由管理员执行。要求 systemd 支持 LoadCredential 和 %d，系统 Python 支持 -ISB，Docker 使用 /run/docker.sock，项目名为 nexloop-app。读取器使用主机网络命名空间读 nft。不要给分析账号 docker 组、socket ACL、sudo 或文件能力。读取器可以接触 Docker，按 root 程序审查。

## 安装前停线

1. 明确实际发布账号 RELEASE_USER 和已独立核验的发行包目录 VERIFIED。用管理员控制的摘要清单核验下面四个 Python 文件和四个单元。来源须是 root 独占、无链接的解包目录，连同父目录都不可由发布账号替换。禁止从发布检出目录直接复制、执行、导入或链接。核对系统解释器、标准库、docker、nft、单元目录及覆盖配置也受 root 控制。手动读取计数器时仅用管理员的干净环境，PATH 固定为 /usr/sbin:/usr/bin。
2. 前置账号应已由管理员独立配好。首次缺少专户时先单独执行 `useradd --system --user-group --no-create-home --shell /usr/sbin/nologin nexloop-oidc-drift`。核对 `id nexloop-oidc-drift`、`getent group nexloop-oidc-drift` 和 ACL，专组仅此账号，禁止登录。stage.env 保持原有私有权限 0600，systemd 向分析进程提供只读副本。禁止把它当作 shell 文件加载。
3. 有 sudo 授权时另设 POLICY 为 root 控制的私有绝对目录。由管理员按已审策略独立准备 `$POLICY/expected`，内容是 C locale 下预期的完整 sudo 列表（含 Defaults、标题、缩进和末尾换行）。禁止从待检输出自动批准。仅接受逐行列出的 root 固定 Python 脚本，无附加参数。例如 `    (root) NOPASSWD: /usr/bin/python3 /opt/release/gate.py` 对应 `$POLICY/loads/opt/release/gate.py`，清单每行一个绝对路径，至少一行且以换行结束。逐脚本审计并列全解释器启动文件、标准库、导入搜索目录、模块、配置和子命令等所有加载路径。脚本、同级导入目录和解释器另由脚本自动检查。清单完整性和程序行为须人工审核。凡允许任意执行、环境注入、动态未定路径、可控输入提权、其他 Docker 接口或无法证明隔离，一律停止。禁止放宽匹配或将私有清单提交到仓库。
4. 在干净的 root Bash 设置上述变量，依次执行各段。以下预检只读，任何失败都停止。无 sudo 授权仅接受明确的拒绝消息。未识别的版本、语言或输出格式均交管理员复核。

```bash
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin LC_ALL=C
trap 'echo "H3 does not hold: preflight failed at line $LINENO" >&2; exit 1' ERR
: "${RELEASE_USER:?}" "${VERIFIED:?}"
tool=/opt/nexloop/oidc-drift
account=nexloop-oidc-drift
stop_h3() { echo "H3 does not hold: $*" >&2; exit 1; }
check_path() {
  local path=$1 user
  [[ $path = /* && $(realpath -e -- "$path") = "$path" ]] || stop_h3 "noncanonical path $path"
  while true; do
    echo "check root ownership and no write by $RELEASE_USER or $account: $path"
    test ! -L "$path"
    test "$(stat -c %u "$path")" = 0
    for user in "$RELEASE_USER" "$account"; do
      runuser -u "$user" -- /usr/bin/test ! -w "$path"
    done
    if test "$path" = /; then break; fi
    path=$(dirname "$path")
  done
}
check_python() {
  local target=/usr/bin/python3 link
  if test -L "$target"; then
    check_path /usr/bin
    link=$(readlink "$target")
    echo "$target -> $link"
    [[ $(stat -c %u "$target") = 0 && $link =~ ^python3[.][0-9]+$ ]] || stop_h3 "unexpected interpreter link"
    target=/usr/bin/$link
  fi
  check_path "$target"
  test -x "$target"
}
check_release() {
  local groups listing rc=0 line script manifest dep count=0 header=0
  local rule='^    \(root\) (NOPASSWD: )?/usr/bin/python3 (/[a-zA-Z0-9_./-]+[.]py)$'
  groups=$(id -Gn "$RELEASE_USER")
  echo "id -Gn $RELEASE_USER: $groups"
  echo "sudo -n -l -U $RELEASE_USER"
  listing=$(sudo -n -l -U "$RELEASE_USER" 2>&1) || rc=$?
  printf '%s\n' "$listing"
  [[ -n $groups && ! $groups =~ (^|[[:space:]])docker([[:space:]]|$) ]] || stop_h3 "docker group or missing groups"
  if [[ $rc -le 1 && $listing =~ ^User\ $RELEASE_USER\ is\ not\ allowed\ to\ run\ sudo\ on\ [A-Za-z0-9_.-]+\.$ ]]; then
    return 0
  fi
  [[ $rc = 0 && -n ${POLICY:-} ]] || stop_h3 "sudo error or missing allow-list"
  check_path "$POLICY/expected"
  test -f "$POLICY/expected"
  cmp "$POLICY/expected" - <<< "$listing" || stop_h3 "unexpected sudo listing"
  while IFS= read -r line; do
    if [[ $header = 0 ]]; then
      if [[ $line =~ ^User\ $RELEASE_USER\ may\ run\ the\ following\ commands\ on\ [A-Za-z0-9_.-]+:$ ]]; then
        header=1
      elif [[ -n $line && $line != "Matching Defaults entries for $RELEASE_USER on "* && $line != "    "[a-zA-Z_!]* ]]; then
        stop_h3 "unknown sudo preamble"
      fi
      continue
    fi
    [[ $line =~ $rule ]] || stop_h3 "unresolved sudo rule: $line"
    script=${BASH_REMATCH[2]}
    check_python
    check_path "$script"
    test -f "$script"
    check_path "$(dirname "$script")"
    manifest=$POLICY/loads$script
    check_path "$manifest"
    [[ -f $manifest && -s $manifest ]] || stop_h3 "empty or missing loads for $script"
    while IFS= read -r dep || [[ -n $dep ]]; do
      [[ $dep =~ ^/[a-zA-Z0-9_./-]+$ ]] || stop_h3 "unresolved load for $script"
      check_path "$dep"
    done < "$manifest"
    count=$((count + 1))
  done <<< "$listing"
  test "$count" -gt 0 || stop_h3 "no recognized sudo rules"
}
test "$EUID" = 0
[[ $RELEASE_USER =~ ^[a-z_][a-z0-9_-]*$ && $RELEASE_USER != "$account" ]] || stop_h3 "invalid release account"
check_release
test "$(id -Gn "$account")" = "$account"
analysis_uid=$(id -u "$account")
test "$analysis_uid" -gt 0
release_uid=$(id -u "$RELEASE_USER")
test "$release_uid" -gt 0
test -S /run/docker.sock
for user in "$RELEASE_USER" "$account"; do
  echo "check no Docker socket write: $user"
  runuser -u "$user" -- /usr/bin/test ! -w /run/docker.sock
done
check_python
check_path /opt
check_path /etc/systemd/system
files=(deploy/stage/oidc_drift_reader.py scripts/deploy/oidc_drift_check.py
       packages/eios-core/src/nexloop_eios/{__init__,stage_render}.py)
units=(nexloop-oidc-drift.service nexloop-oidc-drift.timer nexloop-oidc-reader.socket nexloop-oidc-reader@.service)
for file in "${files[@]}"; do check_path "$VERIFIED/$file"; done
for unit in "${units[@]}"; do check_path "$VERIFIED/deploy/stage/systemd/$unit.example"; done
for path in /opt/nexloop "$tool" "${units[@]/#//etc/systemd/system/}"; do
  if [[ -e $path || -L $path ]]; then check_path "$path"; fi
done
trap - ERR
```

## 首装与升级重装

首装确认无旧单元、旧副本和运行实例，直接执行下方共同安装段。升级或重装（包括同版重跑）先重新完成全部只读预检，独占维护窗口。备份原四个单元和启用状态到 root 私有目录。若旧版仅有 timer 和分析服务，只停止已装组件。禁止带运行实例换目录。

```bash
systemctl disable --now nexloop-oidc-drift.timer
systemctl stop nexloop-oidc-drift.service nexloop-oidc-reader.socket
instances=$(systemctl list-units --no-legend --plain 'nexloop-oidc-reader@*.service' --state=activating,active,deactivating)
test -z "$instances"
```

共同安装段每次新建独立目录，整树替换四个 Python 文件，避免旧导入残留。旧树保留在本次唯一的 work 目录中。若中断，保持停用，按打印的目录检查现场，再按重装流程重建。

```bash
umask 022
mkdir -p -m 0755 /opt/nexloop
check_path /opt/nexloop
work=$(mktemp -d /opt/nexloop/.oidc-upgrade.XXXXXXXX)
echo "upgrade directory: $work"
mkdir -m 0755 "$work/new"
for file in "${files[@]}"; do
  install -D -o root -g root -m 0644 "$VERIFIED/$file" "$work/new/$file"
done
chmod 0755 "$work/new/deploy/stage/oidc_drift_reader.py"
if test -d "$tool"; then mv -T "$tool" "$work/old"; fi
mv -T "$work/new" "$tool"
for unit in "${units[@]}"; do
  install -o root -g root -m 0644 "$VERIFIED/deploy/stage/systemd/$unit.example" "/etc/systemd/system/$unit"
done
```

替换后只读复核每个目标及所有父目录、内容和可读性，校验四个单元，全部通过才重载。再核对实际路径、身份、能力和所有 drop-in，存在未审覆盖或不一致立即停止。

```bash
for file in "${files[@]}"; do
  check_path "$tool/$file"
  cmp "$VERIFIED/$file" "$tool/$file"
  runuser -u "$account" -- /usr/bin/test -r "$tool/$file"
done
for unit in "${units[@]}"; do
  check_path "/etc/systemd/system/$unit"
  cmp "$VERIFIED/deploy/stage/systemd/$unit.example" "/etc/systemd/system/$unit"
done
systemd-analyze verify "${units[@]/#//etc/systemd/system/}"
systemctl daemon-reload
systemctl cat "${units[@]}"
```

## 试跑和回退

执行 `systemctl start nexloop-oidc-drift.service`，依赖自动拉起私有 socket。确认 `stat -c '%U:%G %a' /run/nexloop-oidc-reader.sock` 为 `root:nexloop-oidc-drift 660`，分析账号对 /run/docker.sock 无读写权。核对 `journalctl -u nexloop-oidc-drift.service -n 10 -o cat` 的当次单行 JSON 和退出码。启用时须为 oidc_no_drift，关闭时须为 oidc_not_configured，均为 0。严禁记录 socket 原文、provider 文档或环境文件。通过后才执行 `systemctl enable --now nexloop-oidc-drift.timer`。

失败时保留脱敏错误，执行 `systemctl disable --now nexloop-oidc-drift.timer` 和 `systemctl stop nexloop-oidc-drift.service nexloop-oidc-reader.socket`，确认读取实例退出。仅恢复通过相同检查的版本，禁止恢复以 root 跑发布检出的旧单元。

成功后核对 timer 状态。回退保留期结束后，管理员核实本次打印的 work 绝对路径、旧树清单和无嵌套挂载，确认不再需要旧副本后，仅对本次存在的旧树执行 `rm -r --one-file-system -- "${work:?}/old"`，再用 `rmdir -- "${work:?}"` 删除空工作目录。不得通配清理其他版本。
