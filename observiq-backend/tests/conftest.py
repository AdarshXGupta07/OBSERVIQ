"""
Test fixtures.

The Supabase client is replaced with an in-memory fake so the suite runs
with no network, no credentials and no shared database — `pytest` works
straight after a clone.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

# Settings are validated at import time, so these must exist before any
# app module is imported.
os.environ.setdefault("SUPABASE_URL", "http://test.local")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test-key")
os.environ.setdefault("GROQ_API_KEY", "")


class FakeResult:
    def __init__(self, data, count=None):
        self.data = data
        self.count = count


class FakeQuery:
    """
    Chainable stand-in for supabase-py's query builder.

    Supports the subset the app actually uses: select / eq / gte / order /
    range / limit / insert / update, terminated by execute().
    """

    def __init__(self, table):
        self._table = table
        self._filters = []
        self._order = None
        self._desc = False
        self._range = None
        self._limit = None
        self._count = False
        self._op = "select"
        self._payload = None

    # -- builders --

    def select(self, _columns="*", count=None):
        self._op = "select"
        self._count = count == "exact"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def eq(self, column, value):
        self._filters.append(("eq", column, value))
        return self

    def gte(self, column, value):
        self._filters.append(("gte", column, value))
        return self

    def order(self, column, desc=False):
        self._order, self._desc = column, desc
        return self

    def range(self, start, end):
        self._range = (start, end)
        return self

    def limit(self, n):
        self._limit = n
        return self

    # -- terminal --

    def execute(self):
        if self._op == "insert":
            return FakeResult([self._table.insert(self._payload)])

        if self._op == "update":
            return FakeResult(self._table.update(self._payload, self._filters))

        rows = self._table.select(self._filters)

        if self._order:
            rows = sorted(
                rows,
                key=lambda r: r.get(self._order) or "",
                reverse=self._desc,
            )

        total = len(rows)

        if self._range:
            start, end = self._range
            rows = rows[start:end + 1]
        if self._limit is not None:
            rows = rows[:self._limit]

        return FakeResult(rows, count=total if self._count else None)


class FakeTable:
    def __init__(self):
        self.rows = []

    def insert(self, payload):
        row = dict(payload)
        row.setdefault("id", str(uuid.uuid4()))
        row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        self.rows.append(row)
        return row

    def update(self, payload, filters):
        matched = self._apply(filters)
        for row in matched:
            row.update(payload)
        return matched

    def select(self, filters):
        return [dict(r) for r in self._apply(filters)]

    def _apply(self, filters):
        rows = self.rows
        for op, column, value in filters:
            if op == "eq":
                rows = [r for r in rows if r.get(column) == value]
            elif op == "gte":
                rows = [r for r in rows if str(r.get(column) or "") >= str(value)]
        return rows


class FakeSupabase:
    def __init__(self):
        self.tables = {}

    def table(self, name):
        return FakeQuery(self.tables.setdefault(name, FakeTable()))


@pytest.fixture
def db(monkeypatch):
    """Swap the real Supabase client into an in-memory fake, everywhere it's imported."""
    fake = FakeSupabase()

    import app.database
    import app.routers.anomalies
    import app.routers.teams
    import app.routers.traces
    import app.utils.auth
    import app.utils.queries

    for module in (
        app.database,
        app.routers.teams,
        app.routers.traces,
        app.routers.anomalies,
        app.utils.auth,
        app.utils.queries,
    ):
        monkeypatch.setattr(module, "supabase", fake, raising=False)

    return fake


@pytest.fixture
def client(db):
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def team(client):
    """A registered team. Yields the response body, including the raw API key."""
    response = client.post(
        "/teams/register",
        json={"name": "Test Team", "email": f"{uuid.uuid4().hex[:8]}@example.com"},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def auth(team):
    return {"Authorization": f"Bearer {team['api_key']}"}


@pytest.fixture
def seed_traces(db, team):
    """Insert traces directly, bypassing the API."""
    def _seed(count=5, **overrides):
        table = db.tables.setdefault("traces", FakeTable())
        created = []
        for i in range(count):
            row = {
                "team_id": team["id"],
                "model": "llama-3.1-8b-instant",
                "input": f"prompt {i}",
                "output": f"completion {i}",
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "latency_ms": 100 + i,
                "cost_usd": 0.001,
                "status": "success",
                "error_message": None,
                "feature_name": "search",
                "user_identifier": "user_1",
                "created_at": (
                    datetime.now(timezone.utc) - timedelta(minutes=count - i)
                ).isoformat(),
            }
            row.update(overrides)
            created.append(table.insert(row))
        return created

    return _seed
