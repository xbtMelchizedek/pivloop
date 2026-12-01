# pivloop

**Plan → implement → verify** with three swappable models, a bounded retry loop, a signed receipt for every model call, and a hard USD cap.

- **Planner** writes a spec and executable pytest acceptance tests. The tests must fail against a stub, or they test nothing.
- **Implementer** writes the module.
- **Verifier** runs the tests in a sandboxed subprocess with a timeout (bubblewrap, no network, no API key in env). It returns the exact failures, reviews passing code, and decides whether a failure is the code's fault or the tests'. If it blames the tests, the planner rewrites them, within a bounded budget.
- After `max_rounds` failed rounds, pivloop writes `ESCALATION-<task>.md` for a human and exits with code **3**.
- Every model call is wrapped in [aimeter](https://github.com/xbtMelchizedek/aimeter) and gets an ed25519-signed record of tokens, bytes, latency, server CPU time and USD.
- Each task also emits a [proofroute](https://github.com/xbtMelchizedek/proofroute) `{job, bid, receipt, verdict}` row. Proofroute's own verifier re-runs the planner's tests *plus hidden tests the loop never saw*. A task counts as passing only if that signed verdict passes.

Clean-room and MIT licensed. The idea is the 3-model planner/implementer/verifier team described in [this post](https://x.com/perceptualpeak/status/2127520671575982290), whose author's harness is unreleased. Nothing here is copied. pivloop is not affiliated with OpenRouter, Google, Anthropic, OpenAI or llama.cpp.

## Quickstart (local, free)

```bash
pip install "git+https://github.com/xbtMelchizedek/pivloop@v0.1.0"      # needs bubblewrap: apt install bubblewrap
llama-server -m qwen2.5-coder-3b-instruct-q4_k_m.gguf --port 8093 -c 8192 & echo $! > ~/.pivloop/srv3b.pid
pivloop check-config configs/local.toml
pivloop run --config configs/local.toml --tasks-dir tasks --out runs
pivloop report runs/*/results.jsonl
pivloop verify runs/<run-id>                    # every signature, every link, every pass flag
proofroute verify-runs runs/<run-id>/bundle.jsonl
```

Offline, with no model at all: `pivloop run --config configs/mock.toml --task examples/adder_demo.toml`.

## OpenRouter (paid; one key for all three roles)

```bash
export OPENROUTER_API_KEY=...        # from a secret store; never in the config, never logged
export MAX_USD_PER_RUN=0.50 MAX_USD_PER_DAY=5.00
pivloop check-config configs/openrouter.toml
pivloop run --config configs/openrouter.toml --tasks-dir tasks --out runs
```

Default models in [`configs/openrouter.toml`](configs/openrouter.toml). The IDs were checked against `https://openrouter.ai/api/v1/models` on 2026-12-01 at 6:40 AM ET, with list prices per 1M tokens in / out:

| role | post says | OpenRouter id | list $ in / out per 1M |
|---|---|---|---|
| planner | Gemini Neon 4 | `google/gemini-4-neon` | 3 / 15 |
| implementer | Opus 5.5 (or Fable 5.2) | `anthropic/claude-opus-5.5` (`anthropic/claude-fable-5.2`) | 4 / 20 (8 / 40) |
| verifier | GPT Astra 6 | `openai/gpt-6-astra` (newer: `openai/gpt-6.2-astra`) | 10 / 50 (8 / 40) |

**Spend cap.** A paid route is refused unless both a per-run and a daily cap are set. Before every paid call, pivloop computes the worst case: request bytes, as an upper bound on input tokens, plus `max_tokens`, priced at the pinned list rate. If that would push spend past either cap, it stops *before sending a byte* and exits **4**. Actual cost comes from OpenRouter's `usage.cost` when present; otherwise the worst case is booked. Failed calls are booked too. The daily ledger is `~/.pivloop/spend.jsonl`, mode 600, with days in America/New_York. A paid model that isn't in the pinned price table is refused.

## Config: swap any role

```toml
[routes.openrouter]                  # kind = openai | mock | cli
kind = "openai"
paid = true                          # must be declared; nothing is assumed free
base_url = "https://openrouter.ai/api/v1"
key_env = "OPENROUTER_API_KEY"       # the NAME of an env var; a key is only sent over https or to loopback

[roles.implementer]
route = "openrouter"
model = "anthropic/claude-fable-5.2"
max_tokens = 4000
```

Mix routes freely. For example, the planner can run on OpenRouter while the implementer runs on local llama.cpp. Configs shipped: `openrouter.toml`, `local.toml` (llama.cpp), `ollama.toml` (not exercised here), `mock.toml`, and `native-cli.example.toml`. The last is an **optional stub** that pipes each role's prompt to a vendor CLI; its argv examples were not run here. A CLI call still gets a signed record (bytes, latency, child CPU time), but tokens and USD are null.

Exit codes: `0` all passed · `2` config error · `3` escalated (see `ESCALATION-*.md`) · `4` spend cap stop · `5` route unreachable.

## Real local runs in this repo

Both runs were on 2026-12-01 on this box: 8 vCPU, no GPU, llama.cpp b12870, Qwen2.5-Coder Instruct Q4_K_M. The tasks were the 5 in [`tasks/`](tasks) (rle, roman, brackets, flatten, top_words), with hidden tests. No paid API was called. All numbers come from [`pivloop report`](pivloop/report.py) over the committed JSONL. Every record verifies (`pivloop verify`: 22/22 and 31/31). Proofroute's `verify-runs` passes 5/5 rows each.

| run | roles (planner / implementer / verifier) | passes | model calls | tokens in / out | server CPU s | model latency s | USD |
|---|---|---|---|---|---|---|---|
| [`20261201-065027-22e1b3`](results/20261201-065027-22e1b3) 6:50–6:59 AM ET | 3B / 3B / 1.5B, no adjudication | **0/5** | 22 | 15,631 / 6,286 | 2,133.0 | 540.3 | n/a (local) |
| [`20261201-070135-a9a828`](results/20261201-070135-a9a828) 7:01–7:13 AM ET | 3B / 3B / 3B, verifier adjudication on | **0/5** | 31 | 29,312 / 7,394 | 2,891.2 | 735.0 | n/a (local) |

Cost per passing task is undefined for these runs, because nothing passed. The report prints `null`, not a number.

**What failed: the planner's tests, not the code.** [`scripts/hidden_only.py`](scripts/hidden_only.py) re-runs each final candidate against only the hidden tests ([`hidden_only.jsonl`](results/20261201-070135-a9a828/hidden_only.jsonl)). It is a diagnostic, not a pass metric. In both runs, **3 of 5 final candidates pass all hidden tests** (brackets, flatten, roman). The 3B planner wrote tests that contradict the task, such as `assert to_roman(4000) == "ValueError"` and `flatten([(1,)]) == [1]`, so the loop escalated correctly. Run 1 exposed that the loop had no way to dispute bad tests. Run 2 added verifier adjudication with a bounded replan, but the 3B verifier sided with the tests in 8 of the 9 adjudications that could still trigger a replan. Only top_words got a replan, and it still failed; its final candidate also fails the hidden tests. Hidden tests and pass rules were not changed between runs. A frontier planner and verifier on OpenRouter should do better here, but that is **untested**: no paid run has been made yet.

## Files per run

`results.jsonl` (one row per task: status, rounds, steps, full signed aimeter records, proofroute ids, candidate, tests) · `records.jsonl` (aimeter store) · `bundle.jsonl` (proofroute rows) · `summary.json` · `ESCALATION-*.md`.

## Tests

`python -m pytest -q` (59 tests: config validation, spend invariants S1–S4, routes with a loopback fake OpenAI server, loop and escalation, timeout, sandbox env, tamper detection, proofroute compatibility) · `ruff check .` · `python3 scripts/secret_scan.py`. CI runs all three.

See [SPEC.md](SPEC.md) for the invariants and honest gaps.
