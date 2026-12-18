"""Render a self-contained coverage dashboard from the same rows as the CSVs."""
from html import escape
import json
from pathlib import Path
from string import Template

from src.coverage_report import REGION, main


def render(tables, as_of, database):
    header, *ranking = tables["Ranking"]
    categories = len(header) - 7
    national = [r for r in ranking if r[1] != REGION]
    complete = sum(r[6] == categories for r in national)
    total = sum(r[4] for r in ranking)
    usable = sum(r[5] for r in ranking)
    series = tables["Series"][1:]
    future = sum(r.stored is not None and r.stored > as_of for r in series)
    cutoffs = sum(r.actual_year is not None for r in series)
    # Prevent database strings from terminating the inline script in a local file.
    payload = json.dumps([tables[k] for k in ("Ranking", "Detail", "Series")],
                         default=str, allow_nan=False).replace("<", r"\u003c")
    template = Path(__file__).with_name("coverage_template.html").read_text(encoding="utf-8")
    return Template(template).substitute(
        date=as_of.isoformat(), source=escape(database.name), categories=categories,
        countries=len(national), complete=complete, registered=f"{total:,}", usable=f"{usable:,}",
        empty=total - usable, future=future, cutoffs=cutoffs, data=payload,
        region=" + Euro area" if len(national) != len(ranking) else "",
    )


if __name__ == "__main__":
    main(render)
