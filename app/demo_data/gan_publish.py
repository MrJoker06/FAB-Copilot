"""Offline publication of a matched set of synthetic business stores, excluding app state."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path

from .gan_history import FILES, PROFILE, build, duty_today

_KNOWN = {
    "main": {
        "simulation_metadata",
        "simulation_scenarios",
        "lots",
        "process_runs",
        "gan_recipes",
        "gan_pass_details",
        "gan_wafer_passes",
        "gan_measurements",
        "gan_holds",
        "gan_rechecks",
    },
    "equipment": {
        "equipment_events",
        "sensor_readings",
        "equipment_state_intervals",
        "gan_workorder_events",
        "gan_dataset",
    },
    "quality": {
        "defect_types",
        "defect_type_aliases",
        "defect_records",
        "wafer_maps",
        "gan_cp_sites",
        "gan_dataset",
    },
}


def _identity(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _inspect(paths, replace):
    if any(p.is_symlink() for p in paths.values()):
        raise ValueError("refusing linked business store")
    present = {key for key, p in paths.items() if p.exists()}
    if not present:
        return {}
    if present != set(paths):
        raise ValueError("incomplete business store set")
    # These are offline, sidecar-free inputs. immutable prevents SQLite from
    # creating a new WAL/SHM while inspecting a checkpointed WAL-mode database.
    identity = {}
    for key, p in paths.items():
        if (
            not p.is_file()
            or p.stat().st_nlink != 1
            or any(Path(str(p) + s).exists() for s in ("-wal", "-shm", "-journal"))
        ):
            raise ValueError("business store is linked, busy or uncheckpointed")
        identity[key] = _identity(p)
        with closing(
            sqlite3.connect(p.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as con:
            names = {
                r[0]
                for r in con.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%'"
                )
            }
            if names - _KNOWN[key] - {"schema_migrations"}:
                raise ValueError("unrecognized store contents; refusing replacement")
            if key == "main":
                meta = con.execute(
                    "SELECT classification,profile_id FROM simulation_metadata"
                ).fetchall()
                empty = not meta
                if not empty and (
                    not replace
                    or meta
                    not in (
                        [("synthetic_non_production", "public-2026-market-anchors-v1")],
                        [("synthetic_non_production", "gan-duty-v1")],
                        [("synthetic_non_production", PROFILE)],
                    )
                ):
                    raise ValueError(
                        "existing data requires a recognized synthetic profile and explicit replacement"
                    )
            if empty:
                for table in names - {
                    "schema_migrations",
                    "defect_types",
                    "defect_type_aliases",
                }:
                    if con.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone():
                        raise ValueError("unmarked non-empty business data")
    # Old fixtures have a provenance marker only in manufacturing. Check the cohort
    # before replacing companion files rather than trusting their filenames alone.
    if not empty:
        with closing(
            sqlite3.connect(
                paths["main"].resolve().as_uri() + "?mode=ro&immutable=1", uri=True
            )
        ) as con:
            for key, table in (
                ("equipment", "sensor_readings"),
                ("quality", "wafer_maps"),
                ("quality", "defect_records"),
            ):
                if key not in {r[1] for r in con.execute("PRAGMA database_list")}:
                    con.execute(
                        f"ATTACH DATABASE ? AS {key}",
                        (paths[key].resolve().as_uri() + "?mode=ro&immutable=1",),
                    )
                    marker = con.execute(
                        f"SELECT 1 FROM {key}.sqlite_schema WHERE name='gan_dataset'"
                    ).fetchone()
                    cohort = con.execute(
                        "SELECT profile_id,start_date,end_date,seed FROM simulation_metadata"
                    ).fetchall()
                    if bool(marker) != (cohort[0][0] == PROFILE) or (
                        marker
                        and con.execute(
                            f"SELECT profile_id,start_date,end_date,seed FROM {key}.gan_dataset"
                        ).fetchall()
                        != cohort
                    ):
                        raise ValueError(
                            "companion store belongs to a different synthetic dataset"
                        )
                if con.execute(
                    f"SELECT lot_id FROM {key}.{table} EXCEPT SELECT lot_id FROM lots LIMIT 1"
                ).fetchone():
                    raise ValueError("companion store contains unrelated lot IDs")
    return identity


def publish(
    directory: Path, days: int, end: date, *, replace: bool = False, empty_paths=None
) -> dict:
    """Run with readers stopped. Stage and validate before changing any live path."""
    root = directory.resolve()
    root.mkdir(parents=True, exist_ok=True)
    targets = {key: root / name for key, name in FILES.items()}
    if empty_paths is not None:
        if replace:
            raise ValueError("custom startup paths must be empty")
        targets = {key: Path(empty_paths[key]).absolute() for key in FILES}
        if len({p.resolve() for p in targets.values()}) != len(targets):
            raise ValueError("business stores must have distinct paths")
    old = _inspect(targets, replace)
    stage = Path(tempfile.mkdtemp(prefix=".gan-rebuild-", dir=root))
    stage_dirs = {root: stage}
    staging = {}
    saved, installed = [], []
    published = False
    try:
        result = build(stage, days, end)
        if old:
            # These two tables are governed locally; keep names, IDs and enabled flags.
            with (
                closing(
                    sqlite3.connect((stage / FILES["quality"]).as_uri(), uri=True)
                ) as con,
                con,
            ):
                con.execute(
                    "ATTACH DATABASE ? AS previous",
                    (targets["quality"].as_uri() + "?mode=ro&immutable=1",),
                )
                for table in ("defect_type_aliases", "defect_types"):
                    con.execute(f"DELETE FROM main.{table}")
                for table in ("defect_types", "defect_type_aliases"):
                    con.execute(
                        f"INSERT INTO main.{table} SELECT * FROM previous.{table}"
                    )
        for name in FILES.values():
            with closing(
                sqlite3.connect(
                    (stage / name).as_uri() + "?mode=ro&immutable=1", uri=True
                )
            ) as con:
                if (
                    con.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                    or con.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise ValueError("synthetic staging integrity check failed")
        for key, target in targets.items():
            parent = target.parent.resolve()
            if parent not in stage_dirs:
                parent.mkdir(parents=True, exist_ok=True)
                stage_dirs[parent] = Path(
                    tempfile.mkdtemp(prefix=".gan-rebuild-", dir=parent)
                )
            staging[key] = stage_dirs[parent] / FILES[key]
            if staging[key] != stage / FILES[key]:
                shutil.copyfile(stage / FILES[key], staging[key])
        if any(_identity(targets[k]) != v for k, v in old.items()) or any(
            Path(str(p) + s).exists()
            for p in targets.values()
            for s in ("-wal", "-shm", "-journal")
        ):
            raise RuntimeError(
                "source changed during generation; stop its users before retrying"
            )
        for key, target in targets.items():
            if key in old:
                os.replace(target, staging[key].with_name("previous-" + FILES[key]))
                saved.append(key)
            elif target.exists():
                raise FileExistsError("another process created the target store")
            os.replace(staging[key], target)
            installed.append(key)
        published = True
    except BaseException:
        for key in reversed(installed):
            targets[key].unlink()
        for key in reversed(saved):
            os.replace(staging[key].with_name("previous-" + FILES[key]), targets[key])
        raise
    finally:
        # If rollback itself failed, leave its originals available for recovery.
        for temp in stage_dirs.values():
            if published or not any(temp.glob("previous-*")):
                shutil.rmtree(temp)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Build only the three offline GaN business databases"
    )
    p.add_argument("--directory", type=Path, required=True)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--end-date", type=date.fromisoformat, default=duty_today())
    p.add_argument(
        "--replace-demo",
        action="store_true",
        help="Offline replacement of identified synthetic stores",
    )
    args = p.parse_args(argv)
    print(
        json.dumps(
            publish(args.directory, args.days, args.end_date, replace=args.replace_demo)
        )
    )


if __name__ == "__main__":
    main()
