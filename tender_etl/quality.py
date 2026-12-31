"""Write the data quality report: a short summary to read and a CSV with every single row.

Live notices change every day, so they get a summary of their own.
"""
import csv
from pathlib import Path

from .normalise import REASONS
from .sources import SOURCES

ORDER = {"rejected": 0, "repaired": 1, "flagged": 2}
TITLES = {"rejected": "Rejected: not loaded", "repaired": "Repaired: loaded after a fix", "flagged": "Flagged: loaded, but check before use"}


def write_report(db, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    issues = db.query("SELECT source, raw_id, severity, reason, detail FROM issue")
    issues.sort(key=lambda i: (ORDER[i["severity"]], i["reason"], i["source"], i["raw_id"]))

    rows_file = out_dir / "data_quality_rows.csv"
    with rows_file.open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["source", "raw_id", "severity", "reason", "meaning", "detail"])
        for i in issues:
            out.writerow([i["source"], i["raw_id"], i["severity"], i["reason"], REASONS[i["reason"]].meaning, i["detail"]])

    loaded = {r["source"]: r["n"] for r in db.query("SELECT source, COUNT(*) AS n FROM tender GROUP BY source")}
    summary, live = out_dir / "data_quality.md", out_dir / "data_quality_live.md"
    for path, used in ((summary, [s for s in SOURCES.values() if s.key in loaded and not s.live]),
                       (live, [s for s in SOURCES.values() if s.key in loaded and s.live])):
        if used:
            path.write_text(_summary(loaded, used, [i for i in issues if i["source"] in {s.key for s in used}]), encoding="utf-8", newline="\n")
    return summary, rows_file


def _summary(loaded, used, issues):
    lines = ["# Data quality report", "", "Every row counted here is listed with its id and reason in `data_quality_rows.csv`.", "",
             "| Source | Rows | Loaded | Rejected |", "|---|---:|---:|---:|"]
    for s in used:
        rejected = len({i["raw_id"] for i in issues if i["source"] == s.key and i["severity"] == "rejected"})
        lines.append(f"| {s.state} | {loaded[s.key] + rejected:,} | {loaded[s.key]:,} | {rejected:,} |")
    for severity, title in TITLES.items():
        chosen = sorted({i["reason"] for i in issues if i["severity"] == severity})
        if not chosen:
            continue
        lines += ["", f"## {title}", "", "| Reason | " + " | ".join(s.state for s in used) + " | What it means | Example |",
                  "|---|" + "---:|" * len(used) + "---|---|"]
        for reason in chosen:
            rows = [i for i in issues if i["reason"] == reason]
            counts = " | ".join(f"{sum(i['source'] == s.key for i in rows):,}" for s in used)
            example = rows[0]["raw_id"] + (f" ({rows[0]['detail']})" if rows[0]["detail"] else "")
            lines.append(f"| `{reason}` | {counts} | {REASONS[reason].meaning} | {example.replace('|', '/')[:110]} |")
    return "\n".join(lines) + "\n"
