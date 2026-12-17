"""Markdown tables for the README from results/summary.json."""

from __future__ import annotations

KIND_LABEL = {"date": "date", "extra": "extra line", "price": "price", "quantity": "quantity",
              "rejected": "rejected item", "substitute": "substitute article", "unconfirmed": "item missing",
              "unit": "unit", "unknown_item": "unknown item"}


def render(summary: dict) -> str:
    out = ["| Model | Configuration | Posted without buyer | False posts: deviation posted (base / hard) | "
           "Unnecessary reviews (base / hard) | ERP deviations exactly right | Cost USD per AB | Median s per AB |",
           "|---|---|---:|---:|---:|---:|---:|---:|"]
    for model, configs in summary.items():
        for config, s in configs.items():
            b, h = s["by_set"]["base"], s["by_set"]["hard"]
            exact = f"{s['exact_deviations']}/{s['cases']}" if "exact_deviations" in s else "n/a"
            out.append(f"| {model} | {config} | {s['posted']}/{s['cases']} | "
                       f"**{s['false_posts']}/{s['with_deviation']}** ({b['false_posts']} / {h['false_posts']}) | "
                       f"{s['unnecessary_reviews']}/{s['without_deviation']} ({b['unnecessary_reviews']} / {h['unnecessary_reviews']}) | "
                       f"{exact} | {s['cost_usd'] / s['cases']:.4f} | {s['median_s']} |")
    out.append("")
    kinds = sorted({k for c in summary.values() for s in c.values() for k in s.get("found_by_kind", {})})
    out.append("| Model | Configuration | " + " | ".join(KIND_LABEL.get(k, k) for k in kinds) + " |")
    out.append("|---|---|" + "---:|" * len(kinds))
    for model, configs in summary.items():
        for config, s in configs.items():
            if "found_by_kind" not in s:
                continue
            f = s["found_by_kind"]
            out.append(f"| {model} | {config} | " + " | ".join(f"{f[k][0]}/{f[k][1]}" if k in f else "-" for k in kinds) + " |")
    out.append("")
    out.append("| Model | Configuration | Confirmations with a deviation that were posted | Confirmations without deviation sent to review |")
    out.append("|---|---|---|---|")
    for model, configs in summary.items():
        for config, s in configs.items():
            out.append(f"| {model} | {config} | {', '.join(s['false_post_cases']) or '-'} | "
                       f"{', '.join(s['unnecessary_review_cases']) or '-'} |")
    return "\n".join(out) + "\n"
