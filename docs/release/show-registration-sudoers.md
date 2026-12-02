# show-registration 受限入口：sudoers 规则、安装与读回

AT-048 段 A 的前置。规则先作为仓库文件经 L6 审、合入 main，root 安装另批进行（执行单 r10.1 §6.3）。

## 1. 规则

- 模板：`deploy/release/show-registration.sudoers.template`。
- 渲染与比对：`scripts/deploy/show_registration_sudoers.py`。
- 测试：`tests/test_show_registration_sudoers.py`，以及 `tests/test_deploy_registration.py::test_show_registration_fixed_argv_at_now_and_signatures`。

规则只有一条：调用方（一个 Unix 用户）可以免密码，以 `nexloop-release` 身份运行**一条固定 argv**：

```
/usr/bin/python3 -I /usr/local/lib/nexloop-release-tools/scripts/release/archive.py show-registration \
  --root /srv/nexloop/releases --allowed-signers /usr/local/lib/nexloop-release-tools/deploy/release/allowed_signers \
  --tenant <TENANT_ID> --lane operations --at now --reader <READER>
```

- sudoers 里写了参数的命令只匹配逐字相同的参数表。调用方多传、少传或改动任何一个参数，sudo 都会拒绝。规则不经 shell，没有通配符，也没有 SETENV。
- `-I`：Python 隔离模式，忽略 PYTHON* 环境变量和用户 site 目录。
- 各参数能否写死：

| 参数 | 是否写死 | 说明 |
|---|---|---|
| `--root` | 写死 | 发布根目录 |
| `--allowed-signers` | 写死 | 指向工具目录里 root 属主的副本。原 CLI 没有这个参数，本提交给 show-registration 新增：先验证链上**每一条**登记（含 revocation、correction）的签名，未签名或被改过的记录既不能被显示，也不能用来遮盖现行记录 |
| `--lane` | 写死 | `operations` |
| `--at` | 写死 | 原 CLI 要求传一个具体的 UTC 时刻，每次都不同，只能靠通配符放行。本提交让 archive.py 接受字面值 `now`（当前 UTC 秒），所以能写死。要查历史时刻的人走 `check-registration`，不走本入口 |
| `--tenant`、`--reader`，以及调用方用户名 | 渲染时填入 | 这三项是现场值，不写进公开仓库，因此由模板加渲染脚本生成。渲染只替换这三个记号；每个值必须是一个字面 token（不含空格、逗号、冒号、等号、反斜杠、通配符或引号）。**只支持单个 reader**：每台主机只安装一份渲染结果（别名固定为 `NEXLOOP_SHOW_REGISTRATION`，文件固定为 `/etc/sudoers.d/nexloop-show-registration`；再渲染一份会出现 Duplicate Cmnd_Alias）。`reader` 必须是该登记 `readers` 里列出的名字。要支持第二个 reader，须先改模板并重新送审 |

## 2. 工具目录（建议）

- 路径：`/usr/local/lib/nexloop-release-tools/`，root:root，目录 0755、文件 0644。调用方和 nexloop-release 都只能读，不能改。不用 `/var/lib/nexloop-release` 下 nexloop-release 自己能写的目录。
- 内容：从合入本提交的 main 原样复制以下文件，保持仓库内相对路径：
  - `scripts/release/archive.py`、`registration.py`、`release.py`（archive.py 按自身位置导入这两个）；
  - `deploy/release/allowed_signers`、`deploy/release/retention.v1.json`（archive.py 按自身位置的上两级找 deploy/）。
- **用途限定**：这份 root 副本只供 show-registration 规则使用，**不得**用于 prune、seal 或 archive.py 的其他任何子命令；那些操作照旧在 nexloop-release 自己的发布工具检出上执行。副本只能按本文 §3 整体替换，不能在原处修改。
- 发布根目录：nexloop-release 必须能读 `/srv/nexloop/releases/registrations/`。验签用的 `ssh-keygen` 在 sudo 的 secure_path 里能找到即可。

## 3. 安装与读回（root，另批执行）

1. 在包含本提交的 main 检出上渲染规则：

   ```bash
   python3 scripts/deploy/show_registration_sudoers.py render --caller <CALLER> --tenant <TENANT_ID> --reader <READER> > nexloop-show-registration
   ```

   用 `sha256sum` 记下渲染结果的 sha256 R。
2. 语法校验：`visudo -c -f nexloop-show-registration`，必须通过。
3. 安装：`install -o root -g root -m 0440 nexloop-show-registration /etc/sudoers.d/nexloop-show-registration`，然后 `visudo -c` 检查整套配置。
4. 工具目录按 §2 复制。逐个文件读回 `sha256sum`，必须等于 main 中同一文件的 sha256。读回 `stat -c '%U:%G %a'`：目录为 root:root 755，文件为 root:root 644。
5. 读回规则：`sha256sum /etc/sudoers.d/nexloop-show-registration` 必须等于 R；`stat -c '%U:%G %a'` 必须为 `root:root 440`。也可以用 `sudo -n python3 scripts/deploy/show_registration_sudoers.py check ... --installed /etc/sudoers.d/nexloop-show-registration` 一步比对，退出 0 即一致。
6. 以调用方身份运行 `sudo -l`，列出的应只有这一条。再运行 `sudo -n -u nexloop-release <§1 的 argv>`，应输出 `{"ok": true, ...}`。任意改一个参数（例如 `--at 2026-12-01T00:00:00Z`）再运行，sudo 应拒绝。

证据记录：R、各工具文件的 sha256、stat 输出、`sudo -l` 输出，以及一次正向和一次反向调用的结果。
