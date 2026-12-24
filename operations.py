"""Rolling local copies of the derivatives ledger."""

from datetime import datetime

from universe import CN, save


def backup(engine):
    folder = engine.path.parent.parent / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / datetime.now(CN).strftime("%Y-%m-%d.futures.json")
    save(path, engine.book)
    for old in sorted(folder.glob("????-??-??.futures.json"))[:-14]:
        old.unlink()
    return path
