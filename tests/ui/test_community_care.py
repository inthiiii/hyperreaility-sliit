"""Gap 1 Community care page: renders from the real plan, blocks without one, read-only for the Auditor."""
from pathlib import Path
import shutil

import pytest
from streamlit.testing.v1 import AppTest

from project.auth import User
from project.llm.client import HostedAdapter

ROOT = Path(__file__).resolve().parents[2]

SCRIPT = """
import os
import streamlit as st
from project.ui.backend import connect_static_backend
from project.ui.catalog import load_catalog
from project.ui.community_care import render_community_care
from project.ui.planning_service import prepare_plan
from project.ui.session import DashboardSession

root = os.environ['RELINK_CARE_ROOT']
if 'care_test' not in st.session_state:
    choice = next(c for c in load_catalog(root).choices if c.scenario.scenario_id == 'DEMO-006')
    session = DashboardSession(); session.select(choice); connect_static_backend(session, choice, root)
    if os.environ.get('RELINK_CARE_PLAN') == '1':
        assert prepare_plan(session, choice, 'template', 'cp_sat', root) == 'awaiting_approval'
    st.session_state['care_test'] = (session, choice)
session, choice = st.session_state['care_test']
render_community_care(choice, session, root)
"""


@pytest.fixture
def root(tmp_path, monkeypatch):
    for folder in ['processed/agent_inputs', 'evaluation/ground_truth']:
        dst = tmp_path / 'data' / folder / 'demo' / 'DEMO-006.json'
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'data' / folder / 'demo' / 'DEMO-006.json', dst)
    monkeypatch.setattr(HostedAdapter, 'from_env', lambda *a, **k: (_ for _ in ()).throw(AssertionError('no API')))
    monkeypatch.setenv('RELINK_CARE_ROOT', str(tmp_path))
    return tmp_path


def page(monkeypatch, plan=True, user=None):
    monkeypatch.setenv('RELINK_CARE_PLAN', '1' if plan else '0')
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    if user is not None:
        at.session_state['auth_user'] = user
    return at.run()


def text(at):
    return ' '.join(str(e.value) for e in [*at.markdown, *at.caption, *at.info, *at.error, *at.title])


def test_page_lists_waiting_communities_from_the_plan(root, monkeypatch):
    at = page(monkeypatch)
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics['Waiting areas'] == '3' and metrics['Groups recorded'] == '0'
    table = at.dataframe[0].value
    assert set(table['Area']) == {'Fictional site 02 (S02)', 'Fictional site 03 (S03)', 'Fictional site 04 (S04)'}
    assert set(table['Needs']) == {'Needs not collected'}
    assert [t.label for t in at.tabs] == ['Waiting communities', 'Register needs', 'Coordinate support',
                                          'Community updates', 'Share with agencies']
    assert len(at.get('form')) == 1  # the test operator may register needs


def test_page_asks_for_a_plan_first(root, monkeypatch):
    at = page(monkeypatch, plan=False)
    assert not at.exception
    assert 'Generate a plan for this incident first' in text(at)


@pytest.mark.real_roles
def test_auditor_sees_no_write_actions(root, monkeypatch):
    at = page(monkeypatch, user=User('auditor', 'Auditor', 'auditor'))
    assert not at.exception
    assert len(at.get('form')) == 0 and len(at.button) == 0
    assert 'Requires: NOC Coordinator, Field Supervisor' in text(at)


def test_demo_flow_care_queue_relay_badges_and_handover_leave_the_plan_untouched(root, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from project.care import service
    from project.ui.community_care import care_badges
    at = page(monkeypatch)
    session, choice = at.session_state['care_test']
    plan_id, state_hash = session.core.current.plan.plan_id, session.core.current.plan.state_hash
    coordinator = User('noc', 'NOC Coordinator', 'noc_coordinator')
    manager = User('mgr', 'Restoration Manager', 'restoration_manager')
    now = datetime.now(timezone.utc)
    request = service.register_request(
        root, choice, session, coordinator, site_id='S03', group_ref='G1', landmark='community hall',
        people_count=25, vulnerable_count=4, needs=['medicine', 'water'], urgent=True,
        source='community representative by phone', relay_channel='representative',
        next_checkin_at=now + timedelta(minutes=2))
    service.register_request(root, choice, session, coordinator, site_id='S02', group_ref='G1', landmark='school',
                             people_count=10, needs=['food'], urgent=False, source='field crew',
                             relay_channel='in_person', next_checkin_at=now + timedelta(hours=1))
    at.run()
    assert not at.exception
    queue = at.dataframe[2].value   # 0 response monitor, 1 waiting areas, 2 care queue
    assert list(queue['Area'])[0] == 'Fictional site 03 (S03)'            # first in the care queue...
    areas = {r['site_id']: r for r in service.waiting_areas(choice, session, root)}
    assert areas['S03']['network_rank'] == max(r['network_rank'] for r in areas.values())  # ...last in the network one
    codes = ' '.join(c.value for c in at.code)
    assert 'Medical response team; Water relief team' in codes and 'simulated' in codes
    assert 'Your local site works on battery or a generator until incident minute 600' in codes

    later = now + timedelta(minutes=3)
    assert care_badges(root, choice, coordinator, later) == [('Community care', '1 check-in overdue')]
    assert care_badges(root, choice, User('aud', 'Auditor', 'auditor'), later) == []
    for step in ('referral_prepared', 'referral_sent', 'authority_acknowledged'):
        service.advance_status(root, request.request_id, coordinator, step, f'{step} (rehearsal, simulated)')
    assert care_badges(root, choice, manager, later) == [('Community care', '1 handover to confirm')]
    service.advance_status(root, request.request_id, manager, 'handed_over', 'Medical team took over (simulated)')
    assert care_badges(root, choice, manager, later) == []
    current = session.core.current
    assert (current.plan.plan_id, current.plan.state_hash) == (plan_id, state_hash)
