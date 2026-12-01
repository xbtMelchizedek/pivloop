"""Cost per passing task, from results rows only (never typed in by hand).

cost per passing task = everything spent on ALL tasks (failed attempts included) / number of passing tasks,
the same rule as proofroute's board, so failures are not hidden by averaging over passes only.
"""
from __future__ import annotations

from decimal import Decimal


def _sum(xs):
    xs = list(xs)
    return None if not xs or any(x is None for x in xs) else sum(xs)


def _usd_per(usd, passes):
    if usd is None:
        return "n/a (local)"
    return format((usd / passes).quantize(Decimal("0.000001")).normalize(), "f") if passes else None


def summarize(rows: list[dict]) -> dict:
    steps = [s for r in rows for s in r["steps"]]
    passes = sum(1 for r in rows if r["pass"])
    paid = [s for s in steps if s["usd"] is not None]
    usd = sum((Decimal(s["usd"]) for s in paid), Decimal(0)) if paid else None
    tin, tout = _sum(s["tokens_in"] for s in steps), _sum(s["tokens_out"] for s in steps)
    cpu = _sum(s["server_cpu_ms"] for s in steps)
    lat = sum(s["latency_ms"] for s in steps)

    def per(x, scale=1, places=1):
        if x is None or not passes:
            return None
        return round(x / scale / passes, places)
    return {
        "tasks": len(rows), "passes": passes, "pass_rate": f"{passes}/{len(rows)}",
        "model_calls": len(steps),
        "usd_total": format(usd, "f") if usd is not None else "n/a (local)",
        "usd_per_pass": _usd_per(usd, passes),
        "tokens_in_total": tin, "tokens_out_total": tout,
        "tokens_per_pass": per((tin or 0) + (tout or 0), 1, 0) if tin is not None and tout is not None else None,
        "server_cpu_s_total": round(cpu / 1000, 1) if cpu is not None else None,
        "server_cpu_s_per_pass": per(cpu, 1000) if cpu is not None else None,
        "model_latency_s_total": round(lat / 1000, 1), "model_latency_s_per_pass": per(lat, 1000),
        "statuses": {k: sum(1 for r in rows if r["status"] == k) for k in sorted({r["status"] for r in rows})},
    }


def table(rows: list[dict]) -> str:
    lines = ["| task | status | rounds | proofroute verdict | calls | tokens in/out | server CPU s | model latency s | USD |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        st = r["steps"]
        tin, tout = _sum(s["tokens_in"] for s in st), _sum(s["tokens_out"] for s in st)
        cpu = _sum(s["server_cpu_ms"] for s in st)
        paid = [s for s in st if s["usd"] is not None]
        usd = format(sum((Decimal(s["usd"]) for s in paid), Decimal(0)), "f") if paid else "n/a (local)"
        vd = r.get("verdict_reason") or "-"
        cpu_s = round(cpu / 1000, 1) if cpu is not None else "n/a"
        lat_s = round(sum(s["latency_ms"] for s in st) / 1000, 1)
        lines.append(f"| {r['task']} | {r['status']} | {r['rounds']} | {'pass' if r['pass'] else 'fail'} ({vd}) | {len(st)} | "
                     f"{tin}/{tout} | {cpu_s} | {lat_s} | {usd} |")
    return "\n".join(lines)
