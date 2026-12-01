# pivloop SPEC v0.1.0

## One pain, one tool
Run a planner → implementer → verifier team over a coding task with any three models, and never lose track of what each step cost, whether the result actually works, or how much money can be spent.

## Loop
1. **Plan.** The planner returns a spec and one python block of pytest tests (`test_spec.py`). These are rejected if they don't parse, define no `test_*` function, never import the target module, use `pytest.*` without importing it, or **pass against the stub**. The stub is a module whose every attribute is a function raising `NotImplementedError`. Rejected tests are replanned with the reason, within the replan budget.
2. **Implement.** Round *r* ≤ `max_rounds`. The implementer gets the task, spec and tests, plus the previous candidate, the exact failures and the verifier's notes.
3. **Verify.**
   - The candidate is screened with proofroute's static deny list.
   - The tests run via `proofroute.verifier.run_suite`, which is a separate process. It uses bubblewrap (`--unshare-all`, read-only root, private /tmp), an env reduced to PATH/HOME/LANG, `RLIMIT_AS` 1 GiB and a wall-clock timeout. Pass means exit 0 and every defined test passed per the junit report.
   - Passing code gets a review (`review = on_pass | always | never`). `review_must_approve` makes a non-APPROVE review a failure.
   - Failing code gets adjudication (`adjudicate = true`): the verifier answers CODE or TESTS, with the task statement as the only authority. TESTS triggers a replan, within the shared replan budget.
4. **Escalate.** If no round passes, pivloop writes `ESCALATION-<task>.md` (task, spec, tests, last candidate, exact failures, review, record ids) and exits 3.
5. **Independent verdict.** For every task with a candidate, pivloop builds and signs a proofroute job, bid, receipt and verdict. Proofroute's `verifier.check` re-runs the planner's tests plus the task's hidden tests from scratch, and checks the baseline-fails rule against the stub. **Pass = that signed verdict passes.** A loop pass with a failing verdict is `hidden_fail` and is escalated.

Bounds: model calls per task ≤ (1 + replans) planner + `max_rounds` implementer + `max_rounds` verifier. `max_rounds` ≤ 10 and replans ≤ 3, both enforced by config validation.

## Invariants (each has a test)
| id | invariant | test |
|---|---|---|
| S1 | a paid route is refused unless both `max_usd_per_run` and `max_usd_per_day` are set | test_spend::test_s1_*, test_cli::test_paid_route_without_caps_exits_4_and_sends_nothing |
| S2 | before each paid call, spent + worst case ≤ cap (run and day). Checked before any byte is sent; equality is allowed | test_spend::test_s2_*, test_routes::test_cap_stops_before_any_byte_is_sent, test_cli::test_run_cap_hits_mid_task_exit_4 |
| S3 | a paid model missing from the pinned price table is refused | test_spend::test_s3_* |
| S4 | every paid call is booked after it returns, including errors: reported USD, else worst case. A corrupt ledger fails closed | test_spend::test_s4_*, test_corrupt_ledger_fails_closed, test_routes::test_http_error_is_booked_redacted_and_metered |
| K1 | the API key appears only in the HTTP Authorization header, never in records, results, escalations, errors or the ledger | test_routes::test_paid_call_*, test_cli::test_paid_run_under_cap_*, test_http_error_* |
| K2 | untrusted code never sees the key: the sandbox env is scrubbed | test_loop::test_sandbox_env_has_no_api_key |
| K3 | a key is sent only over https or to loopback; config holds an env var name, never a key | test_config::test_rejects |
| M1 | every model call yields exactly one signed aimeter record, and the steps list equals the record set | test_cli::test_verify_detects_tampering, `pivloop verify` |
| M2 | the proofroute receipt embeds one of the run's own records, and the result pass flag equals the signed verdict | `pivloop verify`, test_cli::test_bundle_is_proofroute_verify_runs_compatible |
| L1 | implement rounds ≤ `max_rounds`; replans ≤ budget; escalation exits 3 | test_loop::test_escalates_*, test_dispute_budget_is_bounded |
| L2 | a planner test suite that passes on the stub is rejected | test_loop::test_planner_tests_that_pass_on_stub_are_rejected |
| L3 | an infinite loop in a candidate is killed by the timeout and the harness continues | test_loop::test_infinite_loop_candidate_times_out_in_subprocess |
| L4 | a loop pass that fails hidden tests is not a pass | test_loop::test_hidden_tests_catch_a_cheating_planner |

## Units and sources
- **Tokens** are provider-reported only. They are null when absent (mock, CLI).
- **USD** is OpenRouter's `usage.cost` (`extra_body = {usage = {include = true}}`). Without it, the spend guard books the worst case and the record says `unpriced` or `pinned-table` (aimeter's table is flagged as an estimate). Local is `n/a (local)`.
- **Server CPU s** is the `/proc/<pid>/stat` utime+stime delta of the model server (`pid_file`). It is measured, but it includes anything else that server did during the call.
- **Cost per passing task** = sum over all tasks, failed ones included, ÷ passes. It is null when passes = 0.
- **FLOPs/Wh** are aimeter estimates, always labeled `estimated: true` and null for closed models.

## Honest gaps (v0.1.0)
1. **Planner quality bounds everything.** With local 3B models, the planner's tests contradicted the task in most runs, and 3 of 5 correct candidates were escalated (see README). Adjudication by a weak verifier did not fix it. No frontier-model run has been made yet, because that needs palmer's key and caps.
2. **The worst-case cap assumes `max_tokens` bounds billed output.** For reasoning models, OpenRouter's billing of hidden reasoning tokens against `max_tokens` is provider-dependent. Keep caps conservative until a paid run confirms that reported `usage.cost` ≤ the pre-call worst case.
3. **The pinned price snapshot** (`pivloop/data/prices.json`, 2026-12-01 6:40 AM ET) goes stale. A stale-low price could under-estimate the worst case. Re-pin before paid runs; v0 has no automatic refresh.
4. **The daily cap is per box.** The ledger is a local file, with no cross-machine or cross-user lock. Two concurrent runs can each pass the check before either books (TOCTOU). Run one paid job at a time.
5. **Sandbox.** bubblewrap plus rlimits plus a timeout is not a VM. The static deny list is cheap and bypassable in principle, though proofroute re-runs the tests from scratch. pytest runs the candidate in the same interpreter as the tests inside the sandbox, so a hostile candidate could fake a green run there. The hidden-test verdict is the second line, not proof.
6. **Native CLI adapters** are stubs. Their argv examples were not executed. Tokens and USD are null, and they can't be paid routes.
7. **No streaming, no tool use, single-file targets only** (proofroute's `code-fix/python-pytest` shape). Multi-file repos are out of scope for v0.
8. **The review verdict is parsed from the first line** (APPROVE/REJECT, CODE/TESTS). Anything else is UNCLEAR, which counts as not approved and not a test dispute.
9. **The proofroute bundle prices are USDC-sim 0.** v0 moves no money. Real USD lives in the embedded aimeter record.

## Ship note (dev-taste)
- **G0.** One pain: a governed 3-model loop with receipts and a hard cap. Reproduced first: two real local runs committed before any README number was written. The spec and invariants above were written with the tests.
- **G1.** Every feature is load-bearing; there is no admin. One choke point: `Caller.call` → `Guard.before` → send → `Meter.record` → `Guard.after`. Built from known primitives (aimeter, proofroute, bubblewrap). Every loop is bounded (L1). Pay is tied to proven work, since pass means a signed verdict re-run from scratch. No surprises: `check-config` makes no network call. Launch gate: paid routes are refused without caps. Scope: a new tool, not a flag in proofroute.
- **R.** Non-contract code, so R1–R20 are N/A except where they apply. Trust boundaries checked in `routes.py`/`loop.py` (model output is data; code runs only in the sandbox). Missing data = error, checked in `spend.Guard.day_spent` (a corrupt ledger fails closed) and `_junit` (no report = fail). Rounding is checked in `spend` (Decimal, with `>` vs `>=` tested at equality).
