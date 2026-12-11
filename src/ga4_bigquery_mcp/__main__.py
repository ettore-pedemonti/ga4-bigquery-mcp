"""Run the three fixed analyses for a date range and print the rows."""

import argparse
from datetime import date

from ga4_bigquery_mcp.analyses import revenue_by_day, top_products, traffic_by_source


def _print_analysis(name: str, rows: list[dict[str, object]], estimated_bytes: int) -> None:
    estimated_mb = estimated_bytes / (1024 * 1024)
    print(f"{name}: {estimated_mb:.2f} MB")
    for row in rows:
        print(row)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()

    _print_analysis("traffic_by_source", *traffic_by_source(args.start, args.end))
    _print_analysis("revenue_by_day", *revenue_by_day(args.start, args.end))
    _print_analysis("top_products", *top_products(args.start, args.end, 10))


if __name__ == "__main__":
    main()
