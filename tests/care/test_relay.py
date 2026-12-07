"""Gap 1 Community Relay: authorities, nearest working signal, crew courier, message text."""
import re
from datetime import datetime, timedelta, timezone

import pytest

from project.care.schemas import CareRequest
from project.care.relay import (AUTHORITY, URGENT, community_update_text, crew_contacts, recommend_authorities,
                                referral_text, signal_points)
from project.core.coordinator import Coordinator
from project.core.integration import CoreSession
from project.data.loader import CaseLoader, load_case

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(scope='module')
def demo6():
    scenario = load_case(CaseLoader().find('DEMO-006'))
    run = CoreSession().prepare(Coordinator(), scenario, 'template')
    assert run.status == 'awaiting_approval', run.reasons
    return run


def request(**over):
    fields = dict(request_id='REQ-1', scenario_id='DEMO-006', site_id='S03', group_ref='G1', landmark='community hall',
                  people_count=25, vulnerable_count=4, needs=['medicine', 'water'], urgent=True,
                  source='community representative by phone', relay_channel='representative', notes='',
                  recorded_by='NOC Coordinator', created_at=NOW, next_checkin_at=NOW + timedelta(minutes=2),
                  status='reported')
    fields.update(over)
    return CareRequest(**fields)


def test_authorities_are_generic_categories_without_duplicates():
    assert recommend_authorities(['medicine', 'water']) == ['Medical response team', 'Water relief team']
    assert recommend_authorities(['shelter', 'power_charging']) == ['Local disaster management team']
    assert set(AUTHORITY) == {'food', 'water', 'medicine', 'shelter', 'evacuation', 'power_charging', 'communication'}


def test_battery_site_is_its_own_signal_point(demo6):
    points = signal_points(demo6.state, demo6.plan, 'S03', 0)
    assert points[0] == {'site_id': 'S03', 'label': 'Fictional site 03', 'distance': 0.0, 'until_min': 600,
                         'local': True}
    assert [p['site_id'] for p in points] == ['S03']  # S01, S02 broken; S04 behind a failed link


def test_waiting_area_gets_the_nearest_working_signal(demo6):
    points = signal_points(demo6.state, demo6.plan, 'S02', 0)
    assert points[0]['site_id'] == 'S03' and not points[0]['local']
    assert points[0]['distance'] == 10.0 and points[0]['until_min'] == 600


def test_signal_ends_with_the_battery(demo6):
    assert signal_points(demo6.state, demo6.plan, 'S02', 600) == []


def test_crew_contact_times_match_the_plan(demo6):
    contacts = crew_contacts(demo6.plan, 'S03')
    planned = [a for a in demo6.plan.actions if a.target_id == 'S03']
    assert contacts == [{'crew_id': planned[0].crew_id, 'arrives_min': planned[0].work_start_min,
                         'action_id': planned[0].action_id, 'passing': False}]
    assert crew_contacts(None, 'S03') == []


def test_passing_crew_time_needs_road_minutes(demo6):
    action = demo6.plan.actions[0].model_copy(update={'travel_route': ['DEPOT', 'S03', 'DEPOT', 'S02'],
                                                      'departure_min': 100, 'target_id': 'S02'})
    plan = demo6.plan.model_copy(update={'actions': [action]})
    assert crew_contacts(plan, 'S03') == []
    assert crew_contacts(plan, 'S03', demo6.state.scenario)[0] == {
        'crew_id': action.crew_id, 'arrives_min': 110, 'action_id': action.action_id, 'passing': True}


def test_update_uses_only_recorded_facts(demo6):
    area = {'site_id': 'S03', 'label': 'Fictional site 03', 'network_rank': 4, 'scheduled_at_min': 270}
    text = community_update_text(request(), area, signal_points(demo6.state, demo6.plan, 'S03', 0),
                                 crew_contacts(demo6.plan, 'S03'))
    assert 'Your local site works on battery or a generator until incident minute 600' in text
    assert 'planned to finish at incident minute 270' in text and 'not a promise' in text
    assert 'Crew C1 is planned to work at S03' in text and 'not a dispatch' in text
    assert URGENT in text and 'Medical response team; Water relief team' in text
    assert '25 people (4 vulnerable)' in text and '10:02 UTC' in text


def test_no_arrival_time_without_a_plan_time():
    area = {'site_id': 'S03', 'label': 'Fictional site 03', 'network_rank': None, 'scheduled_at_min': None}
    text = community_update_text(request(urgent=False), area, [], [])
    assert 'No network repair is scheduled' in text and 'No working network signal' in text
    assert not re.search(r'minute \d', text)
    assert URGENT not in text and 'Crew' not in text


def test_referral_is_labelled_simulated_and_flags_urgency():
    area = {'site_id': 'S03', 'label': 'Fictional site 03', 'network_rank': 4, 'scheduled_at_min': 270}
    text = referral_text(request(notes='Two elderly residents need daily insulin.'), area)
    assert text.startswith('RE:L!NK CARE referral (simulated')
    assert 'URGENT' in text and 'Network queue position: 4.' in text
    assert 'Notes: Two elderly residents need daily insulin.' in text
    assert 'Group counts may overlap' in text
