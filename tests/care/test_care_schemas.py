"""Gap 1 care records: group-level, validated, no personal identifiers."""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from project.auth import ROLES, User, can
from project.care.schemas import CareRequest, CareUpdate

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)


def request(**overrides):
    fields = dict(request_id='r1', scenario_id='DEMO-006', site_id='S03', group_ref='G1', landmark='community hall',
                  people_count=25, vulnerable_count=4, needs=['medicine', 'water'], urgent=True,
                  source='community representative by phone', relay_channel='representative',
                  recorded_by='Coordinator', created_at=NOW, next_checkin_at=NOW + timedelta(minutes=2))
    return CareRequest(**{**fields, **overrides})


def test_a_valid_group_report():
    assert request().status == 'reported'


@pytest.mark.parametrize('overrides', [
    {'people_count': 0}, {'vulnerable_count': 26}, {'needs': []}, {'needs': ['water', 'water']},
    {'needs': ['money']}, {'relay_channel': 'telepathy'}, {'notes': 'call Amal on 077 123 4567'},
    {'next_checkin_at': NOW}, {'created_at': NOW.replace(tzinfo=None)}, {'unexpected': 1},
])
def test_invalid_reports_are_rejected(overrides):
    with pytest.raises(ValidationError):
        request(**overrides)


def test_only_status_updates_change_status():
    with pytest.raises(ValidationError):
        CareUpdate(update_id='u', request_id='r1', kind='checkin', actor='a', at=NOW, status_to='handed_over')
    with pytest.raises(ValidationError):
        CareUpdate(update_id='u', request_id='r1', kind='status', actor='a', at=NOW)


def test_care_permissions_keep_prepare_and_handover_apart():
    users = {role: User(role, role, role) for role in ROLES}
    assert can(users['noc_coordinator'], 'coordinate_care') and not can(users['noc_coordinator'], 'confirm_handover')
    assert can(users['restoration_manager'], 'confirm_handover') and not can(users['restoration_manager'], 'coordinate_care')
    assert can(users['field_supervisor'], 'register_need') and not can(users['field_supervisor'], 'coordinate_care')
    assert not any(can(users['auditor'], p) for p in ('register_need', 'coordinate_care', 'confirm_handover'))
