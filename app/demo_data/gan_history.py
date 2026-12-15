"""Build three new, self-contained synthetic manufacturing stores. No user state."""

from __future__ import annotations

import heapq
import json
import random
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from .database import _seed_default_defect_types
from .gan_recipes import PRODUCTS, REWORK_STRIP, recipe_for, route
from .schemas import DEPARTMENT_SCHEMAS, SCHEMA_VERSION

PROFILE = "gan-duty-v2"
FILES = {
    "main": "manufacturing_operations.db",
    "equipment": "equipment_engineering.db",
    "quality": "yield_quality.db",
}
EXTRA = """
CREATE TABLE gan_recipes(recipe TEXT PRIMARY KEY, product TEXT NOT NULL, layer TEXT NOT NULL,
 process_step TEXT NOT NULL, module TEXT NOT NULL, revision INTEGER NOT NULL,
 equipment_json TEXT NOT NULL, duration_min INTEGER NOT NULL, setpoint_c REAL NOT NULL,
 metric TEXT NOT NULL, unit TEXT NOT NULL, target REAL NOT NULL, lsl REAL NOT NULL, usl REAL NOT NULL);
CREATE TABLE gan_pass_details(run_id INTEGER PRIMARY KEY REFERENCES process_runs(run_id),
 pass_id TEXT UNIQUE NOT NULL, track_out_at TEXT NOT NULL, allocation_complete INTEGER NOT NULL,
 rework_of INTEGER REFERENCES process_runs(run_id));
CREATE TABLE gan_wafer_passes(run_id INTEGER NOT NULL REFERENCES process_runs(run_id),
 wafer_no INTEGER NOT NULL, chamber TEXT NOT NULL, track_in_at TEXT NOT NULL, track_out_at TEXT NOT NULL,
 PRIMARY KEY(run_id,wafer_no));
CREATE TABLE gan_measurements(run_id INTEGER NOT NULL, wafer_no INTEGER NOT NULL, value REAL NOT NULL,
 measured_at TEXT NOT NULL, PRIMARY KEY(run_id,wafer_no),
 FOREIGN KEY(run_id,wafer_no) REFERENCES gan_wafer_passes(run_id,wafer_no));
CREATE TABLE gan_holds(run_id INTEGER PRIMARY KEY REFERENCES process_runs(run_id),
 reason TEXT NOT NULL, held_at TEXT NOT NULL, released_at TEXT,
 action_taken TEXT NOT NULL, next_action TEXT NOT NULL);
CREATE TABLE gan_rechecks(run_id INTEGER PRIMARY KEY REFERENCES process_runs(run_id),
 requested_at TEXT NOT NULL, due_at TEXT NOT NULL, received_at TEXT, value REAL,
 CHECK((received_at IS NULL) = (value IS NULL)));
CREATE VIEW recipe_measurement_samples AS
 SELECT p.process_step,p.equipment_id,m.measured_at AS run_time,
        p.measurement_name || ' · ' || p.recipe AS measurement_name,p.measurement_unit,
        p.spec_lsl,p.spec_usl,m.value AS measurement_value
 FROM gan_measurements AS m JOIN process_runs AS p USING(run_id);
"""


def stamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def duty_today() -> date:
    return datetime.now(timezone(timedelta(hours=8))).date()


def build(directory: Path, days: int, end: date, seed: int = 20261211) -> dict:
    if not 1 <= days <= 730:
        raise ValueError("synthetic horizon must be 1..730 days")
    directory.mkdir(parents=True, exist_ok=True)
    if any((directory / name).exists() for name in FILES.values()):
        raise FileExistsError("build requires unused manufacturing store paths")
    for role, name in FILES.items():
        with closing(sqlite3.connect(directory / name)) as db, db:
            db.executescript(DEPARTMENT_SCHEMAS[role])
            db.execute(
                "INSERT INTO schema_migrations(version,description) VALUES (?,?)",
                (SCHEMA_VERSION, "department schema: " + role),
            )
            if role != "main":
                db.execute(
                    "CREATE TABLE gan_dataset(profile_id TEXT, start_date TEXT, end_date TEXT, seed INTEGER)"
                )
                db.execute(
                    "INSERT INTO gan_dataset VALUES(?,?,?,?)",
                    (
                        PROFILE,
                        (end - timedelta(days=days - 1)).isoformat(),
                        end.isoformat(),
                        seed,
                    ),
                )
            if role == "main":
                db.executescript(EXTRA)
            elif role == "equipment":
                db.execute("""CREATE TABLE gan_workorder_events(
                    event_id INTEGER PRIMARY KEY REFERENCES equipment_events(event_id),
                    ticket TEXT NOT NULL, module TEXT NOT NULL, chamber TEXT NOT NULL,
                    related_lot TEXT NOT NULL, state TEXT NOT NULL, next_action TEXT NOT NULL)""")
            elif role == "quality":
                _seed_default_defect_types(db)
                db.execute(
                    "CREATE TABLE gan_cp_sites(lot_id TEXT,wafer_no INTEGER,x INTEGER,y INTEGER,"
                    "bin INTEGER NOT NULL,PRIMARY KEY(lot_id,wafer_no,x,y))"
                )
    with closing(sqlite3.connect(directory / FILES["main"])) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("ATTACH DATABASE ? AS eq", (str(directory / FILES["equipment"]),))
        db.execute("ATTACH DATABASE ? AS qy", (str(directory / FILES["quality"]),))
        return _populate(db, days, end, seed)


def _populate(db, days, end, seed):
    rng = random.Random(seed)
    first = datetime.combine(end - timedelta(days=days - 1), time.min)
    cutoff = datetime.combine(end + timedelta(days=1), time.min)
    maintenance = (
        cutoff - timedelta(days=min(days, 3)) + timedelta(hours=10),
        cutoff - timedelta(days=min(days, 3)) + timedelta(hours=11),
    )
    drift_from = max(first, cutoff - timedelta(days=7))
    drift_until = min(cutoff, drift_from + timedelta(days=4))
    db.execute(
        "INSERT INTO simulation_metadata VALUES(1,?,?,?,?,?,?,?,?,?)",
        (
            PROFILE,
            "synthetic_non_production",
            first.date().isoformat(),
            end.isoformat(),
            cutoff.date().isoformat(),
            stamp(cutoff - timedelta(seconds=1)),
            seed,
            json.dumps(["fictional GaN HEMT duty scenario"]),
            json.dumps(
                {
                    "products": PRODUCTS,
                    "forecast": False,
                    "technology_nm": "synthetic gate CD",
                    "yield_rate": "accepted wafers / probed wafers",
                    "timezone": "UTC+08:00",
                    "DF": "simulated contact anneal, not a site assignment",
                }
            ),
        ),
    )
    db.execute(
        "INSERT INTO simulation_scenarios VALUES(?,?,?,?,?,?,?,?,?,0)",
        (
            "OPEN-B-CD",
            "ETCH",
            "ETCH-07",
            "CD drift",
            drift_from.date().isoformat(),
            (drift_until - timedelta(seconds=1)).date().isoformat(),
            "synthetic chamber B drift",
            "OPEN CD; sampled wafers; equipment warning",
            PROFILE,
        ),
    )
    db.execute(
        "INSERT INTO eq.equipment_events(equipment_id,event_time,event_type,duration_minutes,severity,reason)"
        " VALUES('ETCH-07',?,'PM',60,'Info','Synthetic scheduled maintenance')",
        (stamp(maintenance[0]),),
    )
    states = defaultdict(list)
    for chamber in ("CH-A", "CH-B"):
        states["ETCH-07", chamber].append((*maintenance, "Scheduled Downtime"))
    available = {}
    released_for_next_pass = {}
    jobs = []
    for serial in range(days * 4):
        start = first + timedelta(hours=serial * 6, minutes=15)
        product = PRODUCTS[serial % 2]
        lot = f"GN-{start:%y%m%d}-{serial % 4 + 1:02d}"
        db.execute(
            "INSERT INTO lots VALUES(?,?,?,?,?,?,NULL,'Running',?,NULL,NULL,NULL,0)",
            (
                lot,
                product,
                500 if product == PRODUCTS[0] else 800,
                "GAN-" + product[-1] + "-01",
                "Hot" if serial % 9 == 0 else "Normal",
                stamp(start),
                12,
            ),
        )
        heapq.heappush(jobs, (start, serial, 0, lot, product, start, 1, 0, None))
    observed_recipes = set()
    drift_wafers = defaultdict(set)
    run_count = 0
    while jobs:
        ready, serial, pos, lot, product, lot_start, seq, stage, previous = (
            heapq.heappop(jobs)
        )
        ops = route(product)
        op = REWORK_STRIP if stage == 1 else ops[pos]
        rev = 1 + int(
            (op.step == "ETCH" and op.layer == "OPEN" and serial // 2 % 2 == 1)
            or (op.step == "EPI" and serial >= max(8, days * 4 * 2 // 3))
        )
        rec = recipe_for(op, product, rev)
        duration = timedelta(minutes=rec.minutes)
        equipment = list(rec.equipment)
        rng.shuffle(equipment)

        def earliest(eq, ready=ready, duration=duration):
            when = max(ready, available.get(eq, first))
            if (
                eq == "ETCH-07"
                and when < maintenance[1]
                and when + duration > maintenance[0]
            ):
                when = maintenance[1]
            return when

        eq = min(equipment, key=earliest)
        start = earliest(eq)
        finish = start + duration
        if finish >= cutoff:
            if start < cutoff:
                available[eq] = finish
                for ch in ("CH-A", "CH-B") if eq == "ETCH-07" else ("CH-A",):
                    states[eq, ch].append((start, cutoff, "Productive"))
            continue  # The pass has no completed result as of the snapshot.
        available[eq] = finish
        if rec.name not in observed_recipes:
            db.execute(
                "INSERT INTO gan_recipes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rec.name,
                    product,
                    op.layer,
                    op.step,
                    op.module,
                    rev,
                    json.dumps(rec.equipment),
                    rec.minutes,
                    rec.temp,
                    op.metric,
                    op.unit,
                    rec.target,
                    rec.target - rec.tolerance,
                    rec.target + rec.tolerance,
                ),
            )
            observed_recipes.add(rec.name)
        multi = eq == "ETCH-07" and op.layer == "OPEN"
        groups = {"CH-A": list(range(1, 9 if multi else 13))}
        if multi:
            groups["CH-B"] = list(range(9, 13))
        incomplete = multi and serial % 13 == 0
        anomaly = multi and drift_from <= start < drift_until
        if anomaly:
            drift_wafers[lot].update(groups["CH-B"])
        redo = stage == 0 and pos == 1 and serial % 9 == 0
        # Two S-product lots with the same qualified EPI v1. Their independent
        # confirmation samples have different reporting histories.
        epi_drift = op.step == "EPI" and rev == 1 and serial in (8, 12)
        samples = []
        allocations = []
        for chamber, wafers in groups.items():
            states[eq, chamber].append((start, finish, "Productive"))
            for n, wafer in enumerate(wafers):
                if incomplete and wafer == 12:
                    continue  # Deliberately unreported by the source.
                allocations.append(
                    (
                        wafer,
                        chamber,
                        stamp(start + duration * n / len(wafers)),
                        stamp(start + duration * (n + 1) / len(wafers)),
                    )
                )
            wafer = wafers[0]
            offset = (
                1.6
                if redo or epi_drift or (anomaly and chamber == "CH-B")
                else (0.15 if rev == 2 else 0)
            )
            val = rec.target + rec.tolerance * (offset + rng.uniform(-0.32, 0.32))
            samples.append(
                (wafer, round(val) if op.unit == "count" else round(val, 4), chamber)
            )
        lower, upper = rec.target - rec.tolerance, rec.target + rec.tolerance
        passed = all(lower <= val <= upper for _, val, _ in samples)
        mean = sum(x[1] for x in samples) / len(samples)
        density = round(rng.uniform(0.02, 0.12) + (0 if passed else 0.25), 4)
        actual_temp = round(rec.temp + rng.uniform(-0.8, 0.8), 2)
        # Atmospheric pressure for wet/photo/probe operations; synthetic chamber pressure elsewhere.
        pressure = (
            760.0
            if op.step in {"CLEAN", "LITHO", "CP", "METROLOGY"}
            else (0.1 if op.step == "ETCH" else 2.0)
        )
        run = db.execute(
            """INSERT INTO process_runs(lot_id,process_step,equipment_id,chamber,recipe,
            run_time,temperature_c,pressure_torr,duration_sec,thickness_nm,uniformity_pct,defect_density,
            measurement_name,measurement_value,measurement_unit,spec_lsl,spec_usl,pass_flag,excursion_code,
            operation_seq,layer_name,queue_hours,rework_flag,scenario_id) VALUES("""
            + ",".join("?" * 24)
            + ")",
            (
                lot,
                op.step,
                eq,
                "" if multi else "CH-A",
                rec.name,
                stamp(start),
                actual_temp,
                pressure,
                duration.total_seconds(),
                mean if "thickness" in op.metric and op.unit == "nm" else None,
                None,
                density,
                op.metric,
                mean,
                op.unit,
                lower,
                upper,
                int(passed),
                None if passed else ("THICK-OOS" if epi_drift else "CD-OOS"),
                seq,
                op.layer,
                round(
                    (start - released_for_next_pass.get(lot, lot_start)).total_seconds()
                    / 3600,
                    3,
                ),
                int(stage == 2),
                "EPI-THK" if epi_drift else ("OPEN-B-CD" if anomaly else None),
            ),
        ).lastrowid
        db.execute(
            "INSERT INTO gan_pass_details VALUES(?,?,?,?,?)",
            (
                run,
                f"{lot}-P{seq:02d}",
                stamp(finish),
                int(not incomplete),
                previous if stage == 2 else None,
            ),
        )
        db.executemany(
            "INSERT INTO gan_wafer_passes VALUES(?,?,?,?,?)",
            [(run, *row) for row in allocations],
        )
        for wafer, value, ch in samples:
            db.execute(
                "INSERT INTO gan_measurements VALUES(?,?,?,?)",
                (run, wafer, value, stamp(finish)),
            )
            db.execute(
                """INSERT INTO eq.sensor_readings(lot_id,operation_seq,process_step,equipment_id,chamber,
                sample_time,signal_name,signal_value,signal_unit,is_missing,is_outlier)
                VALUES(?,?,?,?,?,?,?,?,?,0,?)""",
                (
                    lot,
                    seq,
                    op.step,
                    eq,
                    ch,
                    stamp(finish),
                    op.metric,
                    value,
                    op.unit,
                    int(not lower <= value <= upper),
                ),
            )
            db.execute(
                """INSERT INTO eq.sensor_readings(lot_id,operation_seq,process_step,equipment_id,chamber,
                sample_time,signal_name,signal_value,signal_unit,is_missing,is_outlier)
                VALUES(?,?,?,?,?,?,'Process temperature',?,'degC',0,0)""",
                (lot, seq, op.step, eq, ch, stamp(start + duration / 2), actual_temp),
            )
        if not passed:
            db.execute(
                "INSERT INTO qy.defect_records(lot_id,detected_time,process_step,defect_type,count,disposition)"
                " VALUES(?,?,?,?,1,?)",
                (
                    lot,
                    stamp(finish),
                    op.step,
                    "Thickness" if epi_drift else "CD Shift",
                    "Rework" if redo else "Review",
                ),
            )
        if op.step == "EPI":
            db.execute(
                """INSERT INTO eq.sensor_readings(lot_id,operation_seq,process_step,
                equipment_id,chamber,sample_time,signal_name,signal_value,signal_unit,is_missing,is_outlier)
                VALUES(?,?, 'EPI',?,'CH-A',?,'Reference thermocouple',?,'degC',?,0)""",
                (
                    lot,
                    seq,
                    eq,
                    stamp(start + duration / 2),
                    None if epi_drift else actual_temp + 0.2,
                    int(epi_drift),
                ),
            )
        if epi_drift:
            arrival = finish + timedelta(hours=12)
            reported = serial == 8 and arrival < cutoff
            db.execute(
                "INSERT INTO gan_rechecks VALUES(?,?,?,?,?)",
                (
                    run,
                    stamp(finish),
                    stamp(finish + timedelta(hours=2)),
                    stamp(arrival) if reported else None,
                    rec.target if reported else None,
                ),
            )
            db.execute(
                """INSERT OR IGNORE INTO simulation_scenarios VALUES(
                'EPI-THK','EPI','EPI-01','Thickness excursion',?,?,?,
                'out-of-spec primary sample; independent retest','gan-duty-v2',0)""",
                (
                    start.date().isoformat(),
                    min(end, first.date() + timedelta(days=3)).isoformat(),
                    "synthetic thickness excursion; equipment cause not established",
                ),
            )
        if anomaly:
            db.execute(
                "INSERT INTO eq.equipment_events(equipment_id,event_time,event_type,duration_minutes,severity,reason)"
                " VALUES(?,?,'Alarm',3,'Medium','Endpoint signal warning')",
                (eq, stamp(start + duration / 2)),
            )
        run_count += 1
        if op.step == "CP":
            good = 0
            sites = []
            for wafer in range(1, 13):
                # Deliberate synthetic correlation, with overlap between populations.
                failure_rate = 0.12 if wafer in drift_wafers[lot] else 0.025
                bins = [int(rng.random() < failure_rate) + 1 for _ in range(36)]
                fails = bins.count(2)
                good += int(fails <= 2)
                sites.extend((lot, wafer, i % 6, i // 6, b) for i, b in enumerate(bins))
                db.execute(
                    """INSERT INTO qy.wafer_maps(lot_id,wafer_no,detected_time,process_step,equipment_id,
                    pattern_class,tested_dies,failed_dies,map_seed) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        lot,
                        wafer,
                        stamp(finish),
                        "CP",
                        eq,
                        "Random" if fails else "None",
                        36,
                        fails,
                        serial * 12 + wafer,
                    ),
                )
            db.executemany("INSERT INTO qy.gan_cp_sites VALUES(?,?,?,?,?)", sites)
            db.execute(
                "UPDATE lots SET status='Completed',complete_time=?,good_wafers=?,yield_rate=?,"
                "cycle_time_hours=? WHERE lot_id=?",
                (
                    stamp(finish),
                    good,
                    good / 12,
                    round((finish - lot_start).total_seconds() / 3600, 3),
                    lot,
                ),
            )
            continue
        wait = timedelta(minutes=rng.randint(38, 115))
        released_for_next_pass[lot] = finish
        pending_review = serial == days * 4 - 1 and pos == 1 and stage == 0
        if redo or anomaly or pending_review:
            hold = timedelta(hours=24 if pending_review else (4 if redo else 8))
            release = finish + hold
            db.execute(
                "INSERT INTO gan_holds VALUES(?,?,?,?,?,?)",
                (
                    run,
                    "Pending disposition"
                    if pending_review
                    else ("Resist rework" if redo else "CD review"),
                    stamp(finish),
                    stamp(release) if release < cutoff else None,
                    "已登记暂挂及待复核项目",
                    "核对复核记录，未见放行记录时保持待处置",
                ),
            )
            db.execute(
                "UPDATE lots SET hold_hours=hold_hours+?,status=? WHERE lot_id=?",
                (
                    min(hold, cutoff - finish).total_seconds() / 3600,
                    "Hold" if release >= cutoff else "Running",
                    lot,
                ),
            )
            wait += hold
            released_for_next_pass[lot] = release
        nextpos, nextstage, ref = (
            (pos, 1, run)
            if redo
            else ((pos, 2, previous) if stage == 1 else (pos + 1, 0, None))
        )
        heapq.heappush(
            jobs,
            (
                finish + wait,
                serial,
                nextpos,
                lot,
                product,
                lot_start,
                seq + 1,
                nextstage,
                ref,
            ),
        )
    for (eq, ch), intervals in states.items():
        cursor = first
        for start, end_time, state in sorted(intervals):
            if start < cursor:
                raise ValueError("overlapping synthetic chamber use")
            for left, right, s in (
                (cursor, start, "Standby"),
                (start, end_time, state),
            ):
                if right > left:
                    db.execute(
                        "INSERT INTO eq.equipment_state_intervals(equipment_id,chamber,start_time,"
                        "duration_minutes,semi_e10_state,reason) VALUES(?,?,?,?,?,?)",
                        (
                            eq,
                            ch,
                            stamp(left),
                            (right - left).total_seconds() / 60,
                            s,
                            PROFILE,
                        ),
                    )
            cursor = end_time
        if cursor < cutoff:
            db.execute(
                "INSERT INTO eq.equipment_state_intervals(equipment_id,chamber,start_time,duration_minutes,"
                "semi_e10_state,reason) VALUES(?,?,?,?,?,?)",
                (
                    eq,
                    ch,
                    stamp(cursor),
                    (cutoff - cursor).total_seconds() / 60,
                    "Standby",
                    PROFILE,
                ),
            )
    _equipment_incident(db)
    return {
        "profile": PROFILE,
        "start": first.date().isoformat(),
        "end": end.isoformat(),
        "lots": days * 4,
        "passes": run_count,
        "recipes": len(observed_recipes),
    }


def _equipment_incident(db):
    """Place a handover and recovery inside real unoccupied CVD-02 time."""
    eq = "CVD-02"
    intervals = db.execute(
        """SELECT state_id,start_time,duration_minutes FROM eq.equipment_state_intervals
        WHERE equipment_id=? AND chamber='CH-A' AND semi_e10_state='Standby' ORDER BY start_time""",
        (eq,),
    )
    for state_id, raw_start, minutes in intervals.fetchall():
        left = datetime.fromisoformat(raw_start)
        right = left + timedelta(minutes=minutes)
        handoff = left.replace(hour=20, minute=0, second=0)
        if handoff < left + timedelta(minutes=30):
            handoff += timedelta(days=1)
        trip, restored = (
            handoff - timedelta(minutes=10),
            handoff + timedelta(minutes=30),
        )
        if restored >= right:
            continue
        previous = db.execute(
            """SELECT p.lot_id FROM process_runs p JOIN gan_pass_details d USING(run_id)
            WHERE p.equipment_id=? AND d.track_out_at<=? ORDER BY d.track_out_at DESC LIMIT 1""",
            (eq, raw_start),
        ).fetchone()
        if not previous:
            continue
        db.execute(
            "DELETE FROM eq.equipment_state_intervals WHERE state_id=?", (state_id,)
        )
        for lo, hi, state, reason in (
            (left, trip, "Standby", PROFILE),
            (trip, restored, "Unscheduled Downtime", "Interlock verification"),
            (restored, right, "Standby", PROFILE),
        ):
            db.execute(
                "INSERT INTO eq.equipment_state_intervals(equipment_id,chamber,start_time,"
                "duration_minutes,semi_e10_state,reason) VALUES(?,'CH-A',?,?,?,?)",
                (eq, stamp(lo), (hi - lo).total_seconds() / 60, state, reason),
            )
        ticket = f"EE-CVD02-{handoff:%y%m%d}"
        rows = (
            (-26, "Alarm", "warning", "压力预警，设备未停机", "观察下一次读数", "OBS"),
            (
                -24,
                "Recovery",
                "closed",
                "预警自行恢复，未登记停机或产品影响",
                "",
                "OBS",
            ),
            (
                -14,
                "Alarm",
                "open",
                "压力报警，已开始核查",
                "EE 核对报警和腔室状态",
                "WO",
            ),
            (
                -11,
                "Alarm",
                "open",
                "同腔压力报警再次出现",
                "核对联锁与设备状态记录",
                "WO",
            ),
            (
                -10,
                "Down",
                "down",
                "重复报警触发联锁，CH-A 停机",
                "交接设备及最近加工批，产品影响待核实",
                "WO",
            ),
            (
                8,
                "Maintenance",
                "repair",
                "已检查并维护压力反馈通道",
                "等待复机验证",
                "WO",
            ),
            (
                24,
                "Qualification",
                "verified",
                "模拟监控检查已通过，待解除停机",
                "核对恢复记录",
                "WO",
            ),
            (
                30,
                "Recovery",
                "closed",
                "已记录恢复待机，监控检查通过；未确认产品损失",
                "",
                "WO",
            ),
        )
        for offset, kind, status, note, action, suffix in rows:
            event = db.execute(
                "INSERT INTO eq.equipment_events(equipment_id,event_time,event_type,"
                "duration_minutes,severity,reason) VALUES(?,?,?,?,?,?)",
                (
                    eq,
                    stamp(handoff + timedelta(minutes=offset)),
                    kind,
                    40 if kind == "Down" else 0,
                    "High"
                    if kind == "Down"
                    else ("Medium" if kind == "Alarm" else "Info"),
                    note,
                ),
            )
            db.execute(
                "INSERT INTO eq.gan_workorder_events VALUES(?,?,'TF','CH-A',?,?,?)",
                (event.lastrowid, f"{ticket}-{suffix}", previous[0], status, action),
            )
        break  # Short fixtures without a qualified gap intentionally have no such work order.
