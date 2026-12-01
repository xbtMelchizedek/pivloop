# Changelog

## v0.1.0 — 2026-12-01
- Plan → implement → verify loop with bounded rounds, verifier review and adjudication, a replan budget, and escalation files (exit 3).
- Routes: OpenAI-compatible (OpenRouter by default, llama.cpp, Ollama), mock, and native CLI stub. TOML config, swappable per role.
- Spend guard: per-run and daily USD caps, pre-call worst case from a pinned OpenRouter price snapshot, fail-closed ledger.
- aimeter record per call; proofroute job/bid/receipt/verdict bundle with independent hidden-test verdict.
- Two real local runs (Qwen2.5-Coder 3B/1.5B on llama.cpp), 0/5 passes each, committed with receipts.
