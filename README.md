# NexLoop

<picture>
  <img src="apps/web/public/brand/nexloop-logo.png" alt="NexLoop" width="400">
</picture>

English | [简体中文](README.zh-CN.md)

**Product page and interactive demo:** <https://www.zingnex.com/nexloop/>

NexLoop is an open-source **continuous-operations system** for enterprises. An owner sets long-term and stage goals (objectives and key results); Agents work inside governed Action boundaries defined by the ontology to keep understanding consumers, fulfil commitments, deliver value, and adjust plans based on real outcomes.

- Goals, ontology, relationships, memory and commitments persist in PostgreSQL; each piece of work is a short-lived, event-driven Run with a budget.
- Only governed EIOS Actions may change formal business objects or cause external effects. When an outcome is unknown, NexLoop queries and reconciles first; it never blindly resends.
- Reliable real-world actions come before consumer digital twins and simulated strategy selection.
- **This project is still exploratory**: it does not promise more revenue or payment, and interfaces and data structures will change. Agent autonomy is bounded by Action policy (governed Actions, role ceilings, contact restrictions, budgets), not by the model.
- Stack: Python 3.12 (FastAPI, psycopg, a vendored NEX-EIOS core), a Node 24 Agent Host (vendored Pi Durable), React 19, PostgreSQL 18 + pgvector, Valkey 8.1. The model is DeepSeek `deepseek-flash`; you bring your own model key. Without a key only the explicit deterministic test mode is available (for tests and demos; it is not a real-model acceptance). All example and test data in this repository is synthetic.

## Current status

*As of 2026-12-14 (the `v0.2.0` tag); counts are read from [`planning/`](planning).*

- **v0.2.0 released (2026-12-14)**: controlled self-evolution of semantics and compatible schema, the first part of simulation and strategy experiments, account self-service, access for an enterprise's own agents and programs, and security hardening. It is a **source-only** release with a tag signed by the owner. See the [release notes](docs/release/v0.2.0-release-notes.md).
- **Released with known limitations**: the load acceptance test AT-060 fails (idle dispatch p95 about 7.6 s against a 5 s gate); the three evolution acceptance tests are recorded on CI test evidence, not a stage run; enterprise single sign-on is prepared but not enabled anywhere; the consumer twin is not calibrated against real data.
- **Numbers**: 65 tasks done; acceptance tests 71 passed / 1 failed (72).
- **v0.1.0 (2026-10-20)** was the controlled real closed loop: 68 acceptance tests for S1–S5 passed, including a controlled trial on a two-host stage with a real model and real deliveries. See the [v0.1.0 release notes](docs/release/v0.1.0-release-notes.md).
- **Next**: a performance track (idle dispatch latency, the effect request time limit) and a pre-launch list (single sign-on on the stage, full stage rehearsals of the evolution chain); both are in section 13 of the roadmap.
- **Contribution flow**: changes are pushed to the local Git queue on the LAN and merged by the merge controller after CI; the GitHub repository is a mirror advanced by the sync job.
- **Demo**: [product page and interactive demo](https://www.zingnex.com/nexloop/).

The owner's living plan — stage exits, critical path, pending decisions — is [planning/ROADMAP.md](planning/ROADMAP.md) (Chinese); authoritative task and acceptance status is in [`planning/`](planning). What is implemented and what is only planned is described in the [architecture guide](docs/ARCHITECTURE.md) (the frozen [handoff specification](docs/handoff/00_START_HERE.md) is the target design, not the implementation). Every change merged to `main` is in the [CHANGELOG](CHANGELOG.md).

> Most project documents (architecture guide, ADRs, implementation notes, CHANGELOG) are written in Chinese; identifiers and public API names are in English.

## Quick start

You need Python 3.12 ([uv](https://docs.astral.sh/uv/)), Node 24.13.0 (`.nvmrc`), pnpm 10, and PostgreSQL 18 with pgvector (tests only create disposable instances and never connect to an existing database; set `NEXLOOP_TEST_PG_BIN` to the bin directory if it is not in the default location).

```bash
nvm use
```

```bash
uv sync --frozen && pnpm install --frozen-lockfile
```

Run one targeted test:

```bash
LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 PYTHONPATH=packages/eios-core/src:tests uv run --frozen pytest -q tests/test_bootstrap.py
```

Start a disposable workbench smoke environment on your machine (development machines only; synthetic data, loopback only, cleaned up on exit):

```bash
scripts/dev/workbench_smoke.sh
```

Python static checks (ruff and the ty type checker, configured in `pyproject.toml`; the same step runs in the CI `static` stage). Basic rules apply to every Python file; the files listed in `scripts/ci/python-strict-files.txt` (currently the HTTP entry modules) must also pass all of pyflakes, `ruff format --check` and `ty check`:

```bash
uv run --frozen python scripts/check_python_static.py
```

Full local CI (takes tens of minutes). Local CI is the release authority; GitHub Actions is not required:

```bash
bash scripts/ci/check
```

More (community test Compose, test conventions, contribution notes) is in [architecture guide §5](docs/ARCHITECTURE.md#5-开发者上手).

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Business and technical architecture as implemented, module index, developer onboarding, known limitations |
| [docs/handoff/](docs/handoff/00_START_HERE.md) | Frozen handoff specification (PRD, target architecture, data model, deployment, acceptance); target design, not the implementation |
| [adr/](adr) | Architecture decisions from ADR-019 on (ADR-001–018 are in [16_ADR](docs/handoff/docs/16_ADR.md)) |
| [docs/implementation/](docs/implementation) | Per-task design notes, implementation notes and evidence |
| [CHANGELOG.md](CHANGELOG.md) | User-visible changes of every merge to `main` |
| [AGENTS.md](AGENTS.md) | Engineering contract |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Operations handbook: entry points for deployment, doctor, alerts, backup/restore, release and rollback |
| [docs/CONNECTORS.md](docs/CONNECTORS.md) | Connector development guide: inbound channels, effect provider interface, signed commercial events, loopback and synthetic providers |
| [docs/EVALUATION.md](docs/EVALUATION.md) | Evaluation guide: deterministic regressions, opt-in real-model verification, merge calibration, load matrix |
| [GOVERNANCE.md](GOVERNANCE.md) | Maintainers, decision making, the ADR process, how to propose changes |
| [docs/release/public-release-checklist.md](docs/release/public-release-checklist.md) | Public release checklist |

## Contributing and security

How to contribute and the DCO sign-off are in [CONTRIBUTING.md](CONTRIBUTING.md); report vulnerabilities as described in [SECURITY.md](SECURITY.md); the code of conduct is [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

This repository is public. Never commit `.env` files, keys, passwords, private network addresses or runtime data; model credentials belong only in the git-ignored `.env` or in private secret files. Run `uv run python scripts/check_publication.py --staged` before committing and `scripts/ci/prepush-scan.sh` before pushing.

## License

Our own code is licensed under [MIT](LICENSE) ([ADR-026](adr/ADR-026-license-mit.md), which supersedes the Apache-2.0 suggestion in handoff ADR-016). Third-party sources and licenses are listed in [NOTICE](NOTICE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [licenses/](licenses) and [versions.lock.json](versions.lock.json).
