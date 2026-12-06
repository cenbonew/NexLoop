# Python 静态检查（ruff、ty）与被吞掉的异常

## 1. 现在检查什么

入口是 `scripts/check_python_static.py`，配置在根 `pyproject.toml`。它在 CI 的 `static` 阶段（`scripts/ci/stages/static.sh`）和 `make lint` 中运行。

| 范围 | 检查 |
| --- | --- |
| 除排除目录外的全部 Python 文件 | `ruff check`，基础规则 `E9`、`F63`、`F7`、`F82`：语法错误、未定义的名字、恒真或恒假的比较 |
| `scripts/ci/python-strict-files.txt` 列出的文件 | 另加整套 pyflakes（`F`）、`ruff format --check`、类型检查 `ty check` |

清单目前包含 22 个文件：引入时的 `machine_http.py`、`unavailable_log.py`、`scripts/check_python_static.py` 与两个日志测试，以及 2026-12-06 加入的 17 个 HTTP 入口模块（`browser_http`、`browser_sessions`、`web_chat_http`、`http_api`、`entry_tickets`、`machine_keys`、`workbench_oidc`，以及 `commercial`、`commercial_observe`、`context_audit`、`conversation_takeover`、`data_export`、`deadline`、`review`、`schema_publication`、`workbench`、`workbench_actions` 各自的 `*_http.py`）。

本地运行：`uv run --frozen python scripts/check_python_static.py`（`make lint` 也会运行它）。

排除的目录：vendored 的 `packages/eios-core/src/eios`（上游字节，见 `PROVENANCE.json`）、`tests/upstream`、`vendor`、`docs/handoff`。`tests/verification_real_matching.py` 因 ruff 0.16 把 `a=b;match=c` 误判为语法错误而单独排除。

## 2. 为什么不一次全开

引入时（main `662604e`）的实测数字：

- `ruff format --check`：约三分之二的文件会被改写。一次性格式化会让 `git blame` 和进行中的分支全部冲突。
- 整套 pyflakes：2224 处，其中 `F811` 1464 处、`F401` 711 处，绝大多数在 `tests/`；`packages/` 内只有 73 处未使用的导入。
- `ty check` 对整个 `nexloop_eios`：279 处。

所以基础规则对全仓库生效（引入时零违例），严格检查按文件清单逐步扩大，清单只增不减。

## 3. 推广顺序

1. ~~入口文件~~：2026-12-06 完成，见 §5。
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

1. ~~这些入口文件加入严格检查清单~~：2026-12-06 完成，见 §5。
2. HTTP 入口进入清单后，对它们启用 ruff 的 `BLE001`（禁止新的无日志宽泛捕获），保留的捕获逐处写明理由。
3. 待定（需负责人决定）：程序错误（`TypeError`、`KeyError`、`AttributeError` 等）是否改为 500 而不是可重试的 503。这会改变对外行为，未改。
4. 非 HTTP 的后台进程（effect_*、runtime_*、background_services）里的宽泛捕获另行盘点。
5. vendored `eios` 的 134 处不直接改；需要时按 AGENTS.md 以带出处记录的适配方式处理。

## 5. HTTP 入口文件加入清单（2026-12-06）

在相关修复（PR 17–25）全部合入 main 之后做，分两个提交：

1. **只做格式化**：对 17 个入口模块运行 `ruff format`。逐文件比较格式化前后的 `ast.dump`，全部相同，所以行为不可能改变。
2. **让剩下的检查通过并加入清单**，都不改变运行时行为：
   - pyflakes：`browser_sessions.py` 中两个未使用的函数内导入（`datetime`、`SubjectKind`）删掉。
   - ty 共 16 处，没有一处是真缺陷。13 处来自注解过窄：
     - `ApiConfiguration` 的 `browser`、`workbench`、`cache_wakeup` 与 `ContextAuditPorts` 的两个字段原注解为 `object`，改为 `Any`（它们是鸭子类型的配置与端口对象）；
     - `OPERATIONS` 注解为 `dict[str, Any]`；
     - `serve_route_metrics` 内 `log_message` 的签名补上 `format` 参数，与 `BaseHTTPRequestHandler` 一致（调用方式不变）。
   - 三处保留的写法用 `# ty: ignore[规则]` 并在同一行或上一行写明理由：`read_experiment_report` 有意用 `None` 查表让 `KeyError` 拒绝请求体；`review_http` 把 `decisions` 挂在应答对象上供工作台挂载读取；`workbench_oidc` 在 `__post_init__` 已保证没有文件时必有环境变量名。

验证：清单全部通过 `scripts/check_python_static.py`；与这些文件相关的 24 个测试文件在 PostgreSQL 16 上 258 passed、1 failed。失败的是 `test_api_route_inventory.py::test_the_modes_are_one_list_in_the_api_the_schema_and_the_cli`：新版 Python 的 argparse 在报错里给选项加了引号，未改动的 main 上同样失败，与本改动无关。PostgreSQL 18 上尚未运行。

下一步（未做）：对清单中的 HTTP 入口启用 `BLE001`（禁止新的无日志宽泛捕获），每个保留的捕获写明理由；之后按 §3 第 2 步清理 `packages/` 的未使用导入。

## 否决的做法

| 做法 | 否决理由 |
| --- | --- |
| 一次性 `ruff format` 全仓库 | 约 1279 个文件被改写，历史与进行中的工作全部受影响 |
| 用 mypy 做类型检查 | mypy 依赖 pathspec（MPL-2.0），需要在许可策略中新增弱 copyleft 条目；ty 是单个 MIT 包，无额外依赖 |
| 记录完整 traceback 或异常消息 | 消息可能带有凭据或业务值，违反“凭据不进日志” |
| 立即把宽泛捕获收窄为具体异常类型 | 每处都要逐一确认依赖可能抛出的类型，无法在一个小改动内验证 |
