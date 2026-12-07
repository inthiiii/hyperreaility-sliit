"""Gap 1 care service on the real DEMO-006 plan: waiting areas, intake, queue, status, check-ins, isolation."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

import pytest

from project.auth import PermissionDenied, User
from project.care import service
from project.care.service import CareBlocked
from project.core.state import digest
from project.llm.client import HostedAdapter
from project.ui.backend import connect_static_backend
from project.ui.catalog import load_catalog
from project.ui.planning_service import prepare_plan
from project.ui.review_service import active_approval, record_decision, review_context
from project.ui.session import DashboardSession

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
COORD = User('coordinator', 'Coordinator', 'noc_coordinator')
FIELD = User('field', 'Field', 'field_supervisor')
MANAGER = User('manager', 'Manager', 'restoration_manager')
AUDITOR = User('auditor', 'Auditor', 'auditor')


@pytest.fixture
def root(tmp_path, monkeypatch):
    for case in ('DEMO-005', 'DEMO-006'):
        for folder in ['processed/agent_inputs', 'evaluation/ground_truth']:
            dst = tmp_path / 'data' / folder / 'demo' / f'{case}.json'
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / 'data' / folder / 'demo' / f'{case}.json', dst)
    monkeypatch.setattr(HostedAdapter, 'from_env', lambda *a, **k: (_ for _ in ()).throw(AssertionError('no API')))
    return tmp_path


def planned(root, case='DEMO-006'):
    choice = next(c for c in load_catalog(root).choices if c.scenario.scenario_id == case)
    session = DashboardSession(); session.select(choice); connect_static_backend(session, choice, root)
    assert prepare_plan(session, choice, 'template', 'cp_sat', root) == 'awaiting_approval'
    return choice, session


def register(root, choice, session, user=COORD, **overrides):
    fields = dict(site_id='S03', group_ref='G1', landmark='community hall', people_count=25, vulnerable_count=4,
                  needs=['medicine', 'water'], urgent=True, source='community representative by phone',
                  relay_channel='representative', next_checkin_at=NOW + timedelta(minutes=2), now=NOW)
    return service.register_request(root, choice, session, user, **{**fields, **overrides})


def test_waiting_areas_come_from_the_real_plan_and_start_unassessed(root):
    choice, session = planned(root)
    rows = {r['site_id']: r for r in service.waiting_areas(choice, session, root)}
    assert set(rows) == {'S02', 'S03', 'S04'}                 # S01 is critical, so it is not a waiting area
    assert rows['S03']['network_rank'] == max(r['network_rank'] for r in rows.values())
    assert not rows['S03']['assessed'] and rows['S03']['people_reported'] is None


def test_without_a_plan_for_this_input_waiting_areas_are_blocked(root):
    choice = next(c for c in load_catalog(root).choices if c.scenario.scenario_id == 'DEMO-006')
    session = DashboardSession(); session.select(choice)
    with pytest.raises(CareBlocked, match='Generate a plan'):
        service.waiting_areas(choice, session, root)
    _, planned_session = planned(root)
    other = next(c for c in load_catalog(root).choices if c.scenario.scenario_id == 'DEMO-005')
    with pytest.raises(CareBlocked):                       # a plan for another incident is stale here
        service.waiting_areas(other, planned_session, root)


def test_registration_persists_and_the_same_group_updates_instead_of_duplicating(root):
    choice, session = planned(root)
    first = register(root, choice, session)
    again = register(root, choice, session)
    assert again == first
    bigger = register(root, choice, session, people_count=30)
    assert bigger.request_id == first.request_id and bigger.created_at == first.created_at
    assert [r.people_count for r in service.list_requests(root, 'DEMO-006')] == [30]
    rows = {r['site_id']: r for r in service.waiting_areas(choice, session, root)}
    assert rows['S03']['assessed'] and rows['S03']['people_reported'] == 30


def test_invalid_input_and_unknown_sites_are_rejected(root):
    choice, session = planned(root)
    with pytest.raises(CareBlocked):
        register(root, choice, session, site_id='S99')
    with pytest.raises(ValueError):
        register(root, choice, session, people_count=0)
    with pytest.raises(ValueError):
        register(root, choice, session, notes='ring +94 77 123 4567')
    assert service.list_requests(root, 'DEMO-006') == []


def test_roles_are_checked_in_the_service(root):
    choice, session = planned(root)
    with pytest.raises(PermissionDenied):
        register(root, choice, session, user=AUDITOR)
    request = register(root, choice, session, user=FIELD)
    with pytest.raises(PermissionDenied):
        service.advance_status(root, request.request_id, FIELD, 'referral_prepared', now=NOW)
    with pytest.raises(PermissionDenied):
        service.record_message(root, request.request_id, AUDITOR, 'Medical response team', 'representative',
                               'text', 'prepared', now=NOW)


def test_records_are_isolated_by_incident(root):
    choice, session = planned(root)
    register(root, choice, session)
    assert service.list_requests(root, 'DEMO-005') == []
    assert service.care_queue(root, 'DEMO-005', NOW) == []


def test_urgent_requests_lead_the_care_queue_whatever_their_network_rank(root):
    choice, session = planned(root)
    register(root, choice, session, site_id='S04', group_ref='G1', urgent=False, needs=['food'],
             now=NOW - timedelta(minutes=30), next_checkin_at=NOW + timedelta(hours=1))
    register(root, choice, session)                          # S03: last in the network queue, urgent
    queue = service.care_queue(root, 'DEMO-006', NOW)
    assert [r['request'].site_id for r in queue] == ['S03', 'S04']
    ranks = {r['site_id']: r['network_rank'] for r in service.waiting_areas(choice, session, root)}
    assert ranks['S03'] > ranks['S04']


def test_status_moves_one_step_at_a_time_and_only_the_manager_hands_over(root):
    choice, session = planned(root)
    rid = register(root, choice, session).request_id
    with pytest.raises(CareBlocked, match='one step'):
        service.advance_status(root, rid, COORD, 'referral_sent', 'sent', now=NOW)
    service.advance_status(root, rid, COORD, 'referral_prepared', now=NOW)
    with pytest.raises(CareBlocked, match='note'):
        service.advance_status(root, rid, COORD, 'referral_sent', now=NOW)
    service.advance_status(root, rid, COORD, 'referral_sent', 'Read to the medical team by radio (simulated).', now=NOW)
    service.advance_status(root, rid, COORD, 'authority_acknowledged', 'Acknowledged (simulated).', now=NOW)
    with pytest.raises(PermissionDenied):
        service.advance_status(root, rid, COORD, 'handed_over', 'done', now=NOW)
    service.advance_status(root, rid, MANAGER, 'handed_over', 'Medical team on site (simulated).', now=NOW)
    assert [u.status_to for u in service.history(root, rid) if u.kind == 'status'] == \
        ['referral_prepared', 'referral_sent', 'authority_acknowledged', 'handed_over']
    with pytest.raises(CareBlocked):
        service.record_checkin(root, rid, COORD, ['water'], now=NOW)


def test_missed_checkins_become_overdue_and_a_checkin_records_interim_support(root):
    choice, session = planned(root)
    rid = register(root, choice, session).request_id
    assert service.overdue(root, 'DEMO-006', NOW + timedelta(minutes=1)) == []
    later = NOW + timedelta(minutes=3)
    assert [r.request_id for r in service.overdue(root, 'DEMO-006', later)] == [rid]
    service.record_checkin(root, rid, FIELD, ['medicine'], later + timedelta(minutes=30),
                           'Water delivered by volunteers.', now=later)
    assert service.overdue(root, 'DEMO-006', later) == []
    row = service.care_queue(root, 'DEMO-006', later)[0]
    assert row['outstanding_needs'] == ['medicine'] and row['request'].status == 'reported'   # support is not handover


def test_messages_record_prepared_and_sent_separately(root):
    choice, session = planned(root)
    rid = register(root, choice, session).request_id
    for delivery in ('prepared', 'sent'):
        service.record_message(root, rid, COORD, 'community representative', 'representative',
                               'Update for the community hall group.', delivery, now=NOW)
    assert [u.delivery for u in service.history(root, rid) if u.kind == 'message'] == ['prepared', 'sent']


def test_open_requests_stay_listed_when_the_site_is_no_longer_waiting(root, monkeypatch):
    choice, session = planned(root)
    register(root, choice, session)
    monkeypatch.setattr('project.ui.watchlist.rows_for', lambda *a, **k: [])   # e.g. the site is restored
    rows = service.waiting_areas(choice, session, root)
    assert [(r['site_id'], r['waiting'], r['open_requests']) for r in rows] == [('S03', False, 1)]


def test_care_writes_never_change_the_plan_state_or_approval(root):
    choice, session = planned(root)
    record_decision(session, choice, review_context(session, choice)[1], 'approve', 'Rehearsal operator', 'ok', root)
    before = (session.core.current.plan.plan_id, digest(session.core.current.state), choice.content_hash)
    approval = active_approval(session, choice)
    assert approval
    rid = register(root, choice, session).request_id
    service.advance_status(root, rid, COORD, 'referral_prepared', now=NOW)
    service.record_checkin(root, rid, COORD, ['medicine'], now=NOW)
    assert (session.core.current.plan.plan_id, digest(session.core.current.state), choice.content_hash) == before
    assert active_approval(session, choice) == approval


def test_life_safety_needs_are_escalated_and_only_the_manager_decides(root):
    choice, session = planned(root)
    rid = register(root, choice, session).request_id                        # S03: medicine, urgent, help at 270
    areas = service.waiting_areas(choice, session, root)
    row = service.response_monitor(root, 'DEMO-006', areas, 0, NOW)[0]
    assert row['life_safety'] and row['next_action'] == 'Escalate to the Restoration Manager'
    with pytest.raises(CareBlocked):
        service.escalate(root, rid, COORD, '  ', now=NOW)
    service.escalate(root, rid, COORD, '25 people need medicine; network help is hours away.', now=NOW)
    assert [r.request_id for r in service.pending_reviews(root, 'DEMO-006')] == [rid]
    with pytest.raises(PermissionDenied):
        service.decide_priority_review(root, rid, COORD, 'raise_network_priority', 'x', now=NOW)
    service.decide_priority_review(root, rid, MANAGER, 'raise_network_priority', 'Life first.', now=NOW)
    assert service.pending_reviews(root, 'DEMO-006') == []
    later = service.response_monitor(root, 'DEMO-006', areas, 0, NOW + timedelta(minutes=20))[0]
    assert later['review'] == 'raise_network_priority' and later['breached']   # referral not sent within 15 min


def test_not_urgent_or_soon_served_requests_are_not_life_safety(root):
    choice, session = planned(root)
    register(root, choice, session, site_id='S04', urgent=False)
    areas = service.waiting_areas(choice, session, root)
    assert not service.response_monitor(root, 'DEMO-006', areas, 0, NOW)[0]['life_safety']


def test_situation_report_is_shareable_and_has_no_personal_fields(root):
    choice, session = planned(root)
    register(root, choice, session)
    areas = service.waiting_areas(choice, session, root)
    report = service.situation_report(root, choice, areas, NOW)
    assert report['format'] == 'relink-care-sitrep/1' and report['summary']['life_safety_open'] == 1
    group = report['groups'][0]
    assert group['suggested_authorities'] == ['Medical response team', 'Water relief team']
    assert not {'recorded_by', 'source', 'notes', 'name', 'phone'} & set(group)
    csv_text = service.situation_csv(report)
    assert csv_text.splitlines()[0].startswith('reference,area_id') and 'S03' in csv_text
