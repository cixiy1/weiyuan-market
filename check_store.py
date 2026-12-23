"""Read-only consistency check on the local recorder and vn.py metadata."""

import sqlite3
from pathlib import Path

db = sqlite3.connect(
    (Path(__file__).resolve().parent / "runtime/.vntrader/database.db").as_uri()
    + "?mode=ro",
    uri=True,
)
db.execute("begin")
assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
for name, key in (("bar", "symbol,exchange,interval"), ("tick", "symbol,exchange")):
    rows = db.execute(
        f"select {key},count(*),min(datetime),max(datetime) from db{name}data group by {key} order by {key}"
    ).fetchall()
    overview = db.execute(
        f"select {key},count,start,end from db{name}overview order by {key}"
    ).fetchall()
    assert rows and rows == overview, (rows, overview)
    for row in rows:
        print(name, *row)
    assert not db.execute(
        f"select 1 from db{name}data group by {key},datetime having count(*)>1 limit 1"
    ).fetchone()
assert not db.execute(
    "select 1 from dbbardata where high_price < max(open_price,close_price) or low_price > min(open_price,close_price) or volume<0 limit 1"
).fetchone()
print("PASS")
db.close()
