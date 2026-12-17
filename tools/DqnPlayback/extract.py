"""Выгрузка исходных весов только в локальный каталог артефактов."""
from pathlib import Path
import hashlib
import sqlite3
from contextlib import closing

root = Path(__file__).resolve().parents[2]
dst = root / "artifacts" / "dqn-playback" / "weights"
dst.mkdir(exist_ok=True, parents=True)
steps = (0, 500000, 1000000, 2000000, 3000000, 4000000, 4600000, 4700000, 5400000, 5450000, 5451806)
with closing(sqlite3.connect((root / "data/tanksai.db").as_uri() + "?mode=ro", uri=True)) as db:
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    run, runtime, total, experiment = db.execute(
        "SELECT id, runtime, steps, experiment_id FROM runs ORDER BY started_utc,id LIMIT 1 OFFSET 129"
    ).fetchone()
    expected = db.execute("SELECT id FROM experiments ORDER BY created_utc,id LIMIT 1 OFFSET 129").fetchone()[0]
    if experiment != expected or not runtime.startswith("4.") or total != 5451806:
        raise ValueError("Нужен исходный запуск R130")
    for step in steps:
        records = db.execute("SELECT payload,sha256 FROM checkpoints WHERE run_id=? AND step=?",
                                  (run, step)).fetchall()
        if len(records) != 1:
            raise ValueError(f"Ожидается одно сохранение на шаге {step}")
        data, digest = records[0]
        if hashlib.sha256(data).hexdigest() != digest.lower():
            raise ValueError(f"Контрольная сумма не совпала для шага {step}")
        path = dst / f"{step}.gz"
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError(f"Существующий файл отличается от снимка {step}")
        else:
            with path.open("xb") as stream:
                stream.write(data)
print(f"Проверено сохранений E130: {len(steps)}")
