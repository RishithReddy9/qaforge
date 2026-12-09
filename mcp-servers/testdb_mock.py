"""Mock Test DB MCP server: a read-only SQL interface to a small test database (orders)."""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import STATE_DIR, load_state  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("testdb-mock")
DB = STATE_DIR / "testdb.sqlite"


def _ensure_db() -> None:
    if DB.exists():
        return
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    orders = load_state("testdb")["orders"]
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE orders (order_id TEXT PRIMARY KEY, customer TEXT, email TEXT, amount REAL, paid_by TEXT, "
                "status TEXT, refunded REAL, refund_count INTEGER, chargeback TEXT)")
    con.executemany("INSERT INTO orders VALUES (:order_id,:customer,:email,:amount,:paid_by,:status,:refunded,:refund_count,:chargeback)", orders)
    con.commit()
    con.close()


@app.tool()
def testdb_describe() -> dict:
    """List tables and columns."""
    _ensure_db()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    cols = [r[1] for r in con.execute("PRAGMA table_info(orders)")]
    con.close()
    return {"tables": {"orders": cols}}


@app.tool()
def testdb_query(sql: str, limit: int = 50) -> dict:
    """Run a read-only SELECT. Any other statement is rejected."""
    _ensure_db()
    if not re.match(r"^\s*select\b", sql, re.I) or ";" in sql.strip().rstrip(";"):
        return {"error": "Only single SELECT statements are allowed (read-only replica)"}
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(sql).fetchmany(limit)]
    except sqlite3.Error as e:
        return {"error": str(e)}
    finally:
        con.close()
    return {"rows": rows, "count": len(rows)}


if __name__ == "__main__":
    app.run()
