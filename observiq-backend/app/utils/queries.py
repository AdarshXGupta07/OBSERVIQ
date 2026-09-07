"""
Query helpers.

Supabase caps a single REST response at 1000 rows. The analytics
endpoints aggregate over a team's whole history, so reading one page and
summing it silently under-reports every metric once a team passes that
threshold. `fetch_all` pages until the table is exhausted.
"""

from typing import List

from app.database import supabase

# Supabase's per-response row limit.
PAGE_SIZE = 1000

# Hard ceiling so one enormous team cannot exhaust the process's memory.
# Beyond this the aggregation should move into SQL.
MAX_ROWS = 100_000


def fetch_all(table: str, columns: str, team_id: str, since: str = None) -> List[dict]:
    """
    Read every row of `table` belonging to `team_id`, one page at a time.

    `since` optionally filters on created_at (ISO-8601 string).
    """
    rows: List[dict] = []
    offset = 0

    while offset < MAX_ROWS:
        query = (
            supabase.table(table)
            .select(columns)
            .eq("team_id", team_id)
        )

        if since is not None:
            query = query.gte("created_at", since)

        page = query.range(offset, offset + PAGE_SIZE - 1).execute().data

        if not page:
            break

        rows.extend(page)

        # A short page means we've reached the end.
        if len(page) < PAGE_SIZE:
            break

        offset += PAGE_SIZE

    return rows
