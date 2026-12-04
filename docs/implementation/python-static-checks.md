# Python 静态检查（ruff、ty）与被吞掉的异常

## 1. 现在检查什么

入口是 `scripts/check_python_static.py`，配置在根 `pyproject.toml`。它在 CI 的 `static` 阶段（`scripts/ci/stages/static.sh`）和 `make lint` 中运行。

| 范围 | 检查 |
| --- | --- |
| 除排除目录外的全部 Python 文件 | `ruff check`，基础规则 `E9`、`F63`、`F7`、`F82`：语法错误、未定义的名字、恒真或恒假的比较 |
| `scripts/ci/python-strict-files.txt` 列出的文件 | 另加整套 pyflakes（`F`）、`ruff format --check`、类型检查 `ty check` |

排除的目录：vendored 的 `packages/eios-core/src/eios`（上游字节，见 `PROVENANCE.json`）、`tests/upstream`、`vendor`、`docs/handoff`。`tests/verification_real_matching.py` 因 ruff 0.16 把 `a=b;match=c` 误判为语法错误而单独排除。

## 2. 为什么不一次全开

引入时（main `662604e`）的实测数字：

- `ruff format --check`：约三分之二的文件会被改写。一次性格式化会让 `git blame` 和进行中的分支全部冲突。
- 整套 pyflakes：2224 处，其中 `F811` 1464 处、`F401` 711 处，绝大多数在 `tests/`；`packages/` 内只有 73 处未使用的导入。
- `ty check` 对整个 `nexloop_eios`：279 处。

所以基础规则对全仓库生效（引入时零违例），严格检查按文件清单逐步扩大，清单只增不减。

## 3. 推广顺序

1. 入口文件：`browser_http.py`（先单独一个只做格式化的提交，再加入清单）、`web_chat_http.py`、`browser_sessions.py`、`workbench_oidc.py`、`machine_keys.py`、`http_api.py`。
2. `packages/` 内 73 处未使用的导入用 `ruff check --select F401 --fix` 一次清掉，然后把 `F401` 提升为 `packages/` 的全局规则。
3. 其余 `nexloop_eios` 模块按子系统分批（effect_*、runtime_*、workbench_*、claim_*），每批一个格式化提交加一个修复提交。
4. `scripts/`，最后是 `tests/`（先处理 `F811`，多为 fixture 重名导入）。
5. 清单覆盖整个目录后，把该目录改写为 `pyproject.toml` 中的全局配置并从清单删除。

## 4. 宽泛的 `except Exception`

引入时 `packages/` 内共 527 处（`nexloop_eios` 393，vendored `eios` 134）。其中一类把任何异常（包括程序错误）变成 `dependency_unavailable` 503 而不留日志。

已完成的部分：

- `nexloop_eios/unavailable_log.py` 的 `log_unavailable(logger, what, failure)` 记录一条 warning：异常类型、最初异常的类型（身份服务用 `raise ... from None` 包装，原始异常仍在 `__context__` 上）、抛出它的代码行，以及 SQLSTATE（如有）。不记录异常消息，因为消息可能带有请求或数据库中的值。对客户端的应答不变。
- 已接入的无日志 503：`browser_http.py` 13 处；`web_chat_http.py` 3 处（含事件流的 `stream_unavailable`）；`workbench_http.py` 2 处；`workbench_actions_http.py` 5 处；`commercial_http.py`、`commercial_observe_http.py`、`context_audit_http.py`、`conversation_takeover_http.py`、`data_export_http.py`、`review_http.py`、`entry_tickets.py`（签发）各 1 处；`http_api.py` 启动时被 `pass` 吞掉的 3 处（machine key peppers、backend、browser identity 打不开时现在各留一条日志）。
- 日志名：浏览器与工作台入口用 `nexloop.workbench`，WebChat 用 `nexloop.webchat`，商业事件入口用 `nexloop.commercial`，进程启动用 `nexloop.api`。
- `machine_http.py` 没有宽泛的 except，它已按 psycopg 的具体异常类型处理，无需修改。`schema_publication_http.py` 在此之前已有自己的 503 日志。

有意没有改的：

- `http_api.py` 的 `/health/ready` 三处：探针被周期性轮询，依赖不可用时每次都记日志会刷屏；需要先做限频。
- `http_api.py` 仅 test 模式挂载的 artifact 路由（任何异常答 401 或 404）。
- `entry_tickets.py` 的兑换入口：失败一律是同一个重定向，其中包含客户端输入错误，需要先把输入校验与依赖失败分开。
- `browser_sessions.py` 的 6 处：它们把异常包成 `IdentityUnavailable from None`，调用方的日志已经能从 `__context__` 取到原始类型。

后续：

1. 这些入口文件加入严格检查清单（格式化、pyflakes、类型检查）。除 `machine_http.py` 外它们目前都过不了 `ruff format --check`，类型检查另有 15 处。格式化提交会与正在进行的其他改动冲突，所以等相关 PR 合并后逐个文件做，每个文件一个只做格式化的提交。
2. HTTP 入口进入清单后，对它们启用 ruff 的 `BLE001`（禁止新的无日志宽泛捕获），保留的捕获逐处写明理由。
3. 待定（需负责人决定）：程序错误（`TypeError`、`KeyError`、`AttributeError` 等）是否改为 500 而不是可重试的 503。这会改变对外行为，未改。
4. 非 HTTP 的后台进程（effect_*、runtime_*、background_services）里的宽泛捕获另行盘点。
5. vendored `eios` 的 134 处不直接改；需要时按 AGENTS.md 以带出处记录的适配方式处理。

## 否决的做法

| 做法 | 否决理由 |
| --- | --- |
| 一次性 `ruff format` 全仓库 | 约 1279 个文件被改写，历史与进行中的工作全部受影响 |
| 用 mypy 做类型检查 | mypy 依赖 pathspec（MPL-2.0），需要在许可策略中新增弱 copyleft 条目；ty 是单个 MIT 包，无额外依赖 |
| 记录完整 traceback 或异常消息 | 消息可能带有凭据或业务值，违反“凭据不进日志” |
| 立即把宽泛捕获收窄为具体异常类型 | 每处都要逐一确认依赖可能抛出的类型，无法在一个小改动内验证 |
