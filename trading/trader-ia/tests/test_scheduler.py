from datetime import datetime, timezone

import pytest

from trader.scheduler import Job, next_run, run_job


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.mark.parametrize("now, minute, hour, expected", [
    (utc(2026, 10, 30, 5, 1), 3, None, utc(2026, 10, 30, 5, 3)),     # cada hora a :03, aún no llegó
    (utc(2026, 10, 30, 5, 3), 3, None, utc(2026, 10, 30, 6, 3)),     # justo a la hora: la siguiente
    (utc(2026, 10, 30, 23, 59), 3, None, utc(2026, 10, 31, 0, 3)),   # cambio de día
    (utc(2026, 10, 30, 0, 10), 20, 0, utc(2026, 10, 30, 0, 20)),     # diario a las 00:20
    (utc(2026, 10, 30, 0, 20), 20, 0, utc(2026, 10, 31, 0, 20)),
    (utc(2026, 12, 31, 12, 0), 20, 0, utc(2027, 1, 1, 0, 20)),       # cambio de año
])
def test_next_run(now, minute, hour, expected):
    assert next_run(now, minute=minute, hour=hour) == expected


def test_failing_step_stops_the_job_but_not_the_scheduler():
    ran = []
    job = Job("x", minute=0, steps=[["true"], ["false"], ["echo", "no debe correr"]])
    assert run_job(job, runner=lambda cmd: ran.append(cmd) or (1 if cmd == ["false"] else 0)) is False
    assert ran == [["true"], ["false"]]


def test_successful_job():
    assert run_job(Job("ok", minute=0, steps=[["a"], ["b"]]), runner=lambda cmd: 0) is True


def test_catch_up_runs_every_job_once_at_startup():
    from trader.scheduler import catch_up
    ran = []
    jobs = [Job("a", minute=3, steps=[["x"]]), Job("b", minute=20, hour=0, steps=[["y"]])]
    catch_up(jobs, runner=lambda cmd: ran.append(cmd) or 0)
    assert ran == [["x"], ["y"]]


@pytest.mark.parametrize("now, expected", [
    (utc(2026, 11, 8, 3, 0), utc(2026, 11, 8, 23, 30)),     # domingo, antes de la hora
    (utc(2026, 11, 8, 23, 30), utc(2026, 11, 15, 23, 30)),  # domingo, justo a la hora: el siguiente
    (utc(2026, 11, 10, 12, 0), utc(2026, 11, 15, 23, 30)),  # martes
])
def test_next_run_weekly(now, expected):
    assert next_run(now, minute=30, hour=23, weekday=6) == expected   # 6 = domingo
