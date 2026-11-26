"""Экспорт одной модели «Эры Блейма» в базу плеера и проверенный ZIP."""

import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def publish(temporary, output):
    try:
        os.link(temporary, output)
    except FileExistsError:
        pass  # Готовый файл проверяется после выхода из временной папки.


def export_model(campaign, checkpoint_id, database, archive):
    if campaign.resolve() == database.resolve():
        raise ValueError("База показа должна отличаться от базы кампании.")
    database.parent.mkdir(parents=True, exist_ok=True)
    archive.parent.mkdir(parents=True, exist_ok=True)
    source = readonly(campaign)
    source.row_factory = sqlite3.Row
    try:
        model = source.execute(
            "SELECT c.*, r.experiment_id, e.settings_json, m.seed, m.steps AS training_steps "
            "FROM checkpoints c JOIN runs r ON r.id=c.run_id JOIN experiments e ON e.id=r.experiment_id "
            "JOIN blame_models m ON m.run_id=c.run_id WHERE c.id=?", (checkpoint_id,),
        ).fetchone()
        if model is None or model["step"] != model["training_steps"]:
            raise ValueError("Ожидалась финальная контрольная точка парной серии.")
        if hashlib.sha256(model["payload"]).hexdigest() != model["sha256"]:
            raise ValueError("Хеш исходной контрольной точки не совпал.")

        # Файл появляется в каталоге назначения только после закрытия SQLite.
        if not database.exists():
            with tempfile.TemporaryDirectory(dir=database.parent) as temp:
                scratch = Path(temp) / "player.db"
                dest = sqlite3.connect(scratch)
                try:
                    dest.execute("PRAGMA foreign_keys=ON")
                    for kind in ("table", "index"):
                        for (ddl,) in source.execute(
                            "SELECT sql FROM sqlite_master WHERE type=? AND sql IS NOT NULL "
                            "AND name NOT LIKE 'sqlite_%' ORDER BY rowid", (kind,),
                        ):
                            dest.execute(ddl)
                    version = source.execute("PRAGMA user_version").fetchone()[0]
                    dest.execute(f"PRAGMA user_version={version}")
                    for table, key, value in (
                        ("experiments", "id", model["experiment_id"]),
                        ("parameters", "experiment_id", model["experiment_id"]),
                        ("runs", "id", model["run_id"]), ("episodes", "run_id", model["run_id"]),
                        ("metrics", "run_id", model["run_id"]), ("events", "run_id", model["run_id"]),
                        ("checkpoints", "id", checkpoint_id),
                    ):
                        for record in source.execute(f"SELECT * FROM {table} WHERE {key}=?", (value,)):
                            fields = dict(record)
                            if table == "runs":
                                fields["host"] = "local"
                            placeholders = ",".join("?" for _ in fields)
                            dest.execute(f"INSERT INTO {table} VALUES ({placeholders})", tuple(fields.values()))
                    dest.commit()
                finally:
                    dest.close()
                publish(scratch, database)
    finally:
        source.close()

    dest = readonly(database)
    try:
        if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or dest.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Нарушена целостность базы плеера.")
        saved = dest.execute("SELECT id,run_id,step,sha256,payload FROM checkpoints").fetchall()
        if saved != [(checkpoint_id, model["run_id"], model["step"], model["sha256"], model["payload"])]:
            raise ValueError("База плеера содержит другие веса.")
        profiles = dest.execute("SELECT id,settings_json FROM experiments").fetchall()
        runs = dest.execute("SELECT id,experiment_id,seed FROM runs").fetchall()
        if profiles != [(model["experiment_id"], model["settings_json"])] or runs != [(model["run_id"], model["experiment_id"], model["seed"])]:
            raise ValueError("Профиль плеера отличается от выбранного запуска.")
    finally:
        dest.close()
    if not archive.exists():
        with tempfile.TemporaryDirectory(dir=archive.parent) as temp:
            scratch = Path(temp) / "model.zip"
            with zipfile.ZipFile(scratch, "x", zipfile.ZIP_DEFLATED) as z:
                z.write(database, database.name)
            publish(scratch, archive)
    with zipfile.ZipFile(archive) as z:
        if z.namelist() != [database.name] or z.testzip() or z.read(database.name) != database.read_bytes():
            raise ValueError("Архив плеера не совпал с экспортированной базой.")
    print(f"seed={model['seed']} step={model['step']} checkpoint={checkpoint_id} sha256={model['sha256']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("checkpoint_id")
    parser.add_argument("database", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    export_model(args.campaign, args.checkpoint_id, args.database, args.archive)
