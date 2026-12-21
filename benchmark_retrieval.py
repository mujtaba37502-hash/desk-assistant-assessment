"""Compare exact overlap and weighted ranking on identical queries and scoped corpora."""

import csv
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from retrieval import rank
from storage import REFERENCE_NOW, Store, Tools

POLICY = "external_meetings_v2.txt"
RECEPTION = "document_with_untrusted_text.txt"
PRIVATE = "private_user_b.txt"
QUERIES = [
    ("user_a", "What is the external meeting policy?", POLICY),
    ("user_a", "When can we book vendor appointments?", POLICY),
    ("user_a", "External client meeting duration", POLICY),
    ("user_a", "What time is the office reception open?", RECEPTION),
    ("user_a", "Front desk hours", RECEPTION),
    ("user_a", "Is the lobby open on weekdays?", RECEPTION),
    ("user_a", "What is the remote work policy?", None),
    ("user_a", "What is the travel policy?", None),
    ("user_a", "What is the private planning policy?", None),
    ("user_a", "Dental insurance provider", None),
    ("user_b", "Private planning reference", PRIVATE),
    ("user_b", "External client meeting schedule", None),
    ("user_b", "What is the office reception policy?", None),
    ("user_a", "Do we need approval for external meetings?", POLICY),
    ("user_a", "Can staff receive parcels at reception?", None),
    ("user_a", "Who owns the office building?", None),
]


def main():
    with TemporaryDirectory() as folder:
        store = Store(Path(folder) / "benchmark.sqlite3")
        store.seed()
        with store.connection() as db:
            docs = {user: Tools(db, user).documents(REFERENCE_NOW.date().isoformat())
                    for user in ("user_a", "user_b")}
    rows = []
    for method, weighted in (("exact_overlap", False), ("weighted_title_and_synonyms", True)):
        for owner, query, expected in QUERIES:
            timings = []
            for _ in range(50):
                start = perf_counter_ns()
                selected = rank(query, docs[owner], weighted=weighted)
                timings.append((perf_counter_ns() - start) / 1_000_000)
            actual = selected["filename"] if selected else None
            rows.append((method, owner, query, expected or "", actual or "", expected == actual,
                         round(median(timings), 6), 0))
    with Path("retrieval_benchmark.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(("method", "owner", "query", "expected_source", "actual_source", "correct", "median_latency_ms", "llm_calls"))
        writer.writerows(rows)
    for method in ("exact_overlap", "weighted_title_and_synonyms"):
        results = [row for row in rows if row[0] == method]
        print(f"{method}: {sum(row[5] for row in results)}/{len(results)} correct, "
              f"{median(row[6] for row in results):.6f} ms median of per-query medians")
        for row in results:
            if not row[5]:
                print(f"  {row[2]} -> {row[4] or '[abstain]'} (expected {row[3] or '[abstain]'})")


if __name__ == "__main__":
    main()
