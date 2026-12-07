"""Gap 2 end to end on DEMO-006: plan, approve, battery telemetry pauses the incident,
the watch list escalates the battery site, replan, re-approve and measure."""
from pathlib import Path
import shutil

import pytest

from project.llm.client import HostedAdapter
from project.ui.backend import connect_static_backend
from project.ui.catalog import load_catalog
from project.ui.continuation import accept_checkpoint
from project.ui.planning_service import prepare_plan
from project.ui.review_service import record_decision, review_context
from project.ui.session import DashboardSession
from project.ui.simulation_service import simulate_approved
from project.ui.watchlist import committed_work, rows_for

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def root(tmp_path, monkeypatch):
    for folder in ['processed/agent_inputs', 'evaluation/ground_truth']:
        dst = tmp_path / 'data' / folder / 'demo' / 'DEMO-006.json'
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'data' / folder / 'demo' / 'DEMO-006.json', dst)
    monkeypatch.setattr(HostedAdapter, 'from_env', lambda *a, **k: (_ for _ in ()).throw(AssertionError('no API')))
    return tmp_path


def run(session, choice, root):
    assert prepare_plan(session, choice, 'template', 'cp_sat', root) == 'awaiting_approval'
    record_decision(session, choice, review_context(session, choice)[1], 'approve', 'Rehearsal operator', 'ok', root)
    assert simulate_approved(session, choice, review_context(session, choice)[1], 'Rehearsal operator', root) == 'completed'
    return session.simulation_result


def test_battery_telemetry_escalates_the_waiting_site_and_shortens_its_dark_time(root):
    choice = next(c for c in load_catalog(root).choices if c.scenario.scenario_id == 'DEMO-006')
    session = DashboardSession(); session.select(choice); connect_static_backend(session, choice, root)

    first = run(session, choice, root)
    rows = {r['site_id']: r for r in rows_for(session.core.current)}
    assert rows['S03']['tier'] == 'standard' and rows['S03']['severe_at_min'] == 600
    assert first.run_metadata.get('replan_required')          # paused by the NMS battery event at minute 60

    checkpoint = accept_checkpoint(session, choice, root)
    assert checkpoint.scenario.current_time_min == 60
    s03 = next(s for s in checkpoint.scenario.sites if s.site_id == 'S03')
    assert (s03.backup_until_min, s03.backup_evidence_id) == (90, 'NMS-002')

    final = run(session, checkpoint, root)
    rows = {r['site_id']: r for r in rows_for(session.core.current, session.previous_plan, committed_work(session))}
    assert rows['S03']['tier'] == 'escalated' and 'NMS-002' in rows['S03']['evidence_ids']
    assert rows['S03']['rank'] == 1 and rows['S03']['previous_rank'] > 1
    assert rows['S01']['scheduled_at_min'] is not None          # work under way still counts as help
    assert not final.run_metadata.get('replan_required')
    assert final.metrics['dark_after_backup_min'] < 180          # without the monitor it was dark for 180 min
