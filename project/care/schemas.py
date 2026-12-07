"""Group-level care records. Synthetic data only: no names, phone numbers or other personal identifiers."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from project.core.schemas import Contract

NEEDS = ('food', 'water', 'medicine', 'shelter', 'evacuation', 'power_charging', 'communication')
STATUSES = ('reported', 'referral_prepared', 'referral_sent', 'authority_acknowledged', 'handed_over')
CHANNELS = ('representative', 'crew_courier', 'signal_point', 'notice_board', 'in_person')
UPDATE_KINDS = ('status', 'message', 'checkin', 'interim_support', 'escalation', 'priority_review')
DELIVERY = ('prepared', 'sent', 'received', 'undelivered')

Need = Literal['food', 'water', 'medicine', 'shelter', 'evacuation', 'power_charging', 'communication']
Status = Literal['reported', 'referral_prepared', 'referral_sent', 'authority_acknowledged', 'handed_over']
Channel = Literal['representative', 'crew_courier', 'signal_point', 'notice_board', 'in_person']

# Seven or more digits, allowing spaces, dots, dashes and a leading +: looks like a phone number.
PHONE_LIKE = re.compile(r'\+?\d(?:[\s.\-]?\d){6,}')


def _no_identifiers(value: str) -> str:
    if PHONE_LIKE.search(value):
        raise ValueError('Do not record phone numbers or other personal identifiers; describe the group only.')
    return value


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None or value.utcoffset().total_seconds() != 0:
        raise ValueError('Times must be timezone-aware UTC.')
    return value


class CareRequest(Contract):
    request_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    site_id: str = Field(min_length=1)
    group_ref: str = Field(min_length=1, max_length=40)
    landmark: str = Field(min_length=1, max_length=120)
    people_count: int = Field(ge=1, le=100_000, strict=True)
    vulnerable_count: int | None = Field(default=None, ge=0, strict=True)
    needs: list[Need] = Field(min_length=1)
    urgent: bool = Field(strict=True)
    source: str = Field(min_length=1, max_length=200)
    relay_channel: Channel
    notes: str = Field(default='', max_length=500)
    recorded_by: str = Field(min_length=1)
    created_at: datetime
    next_checkin_at: datetime
    status: Status = 'reported'

    @field_validator('created_at', 'next_checkin_at')
    @classmethod
    def utc_times(cls, value):
        return _utc(value)

    @field_validator('group_ref', 'landmark', 'source', 'notes')
    @classmethod
    def no_identifiers(cls, value):
        return _no_identifiers(value)

    @model_validator(mode='after')
    def consistent(self):
        if len(set(self.needs)) != len(self.needs):
            raise ValueError('List each need once.')
        if self.vulnerable_count is not None and self.vulnerable_count > self.people_count:
            raise ValueError('Vulnerable people cannot exceed the group count.')
        if self.next_checkin_at <= self.created_at:
            raise ValueError('The next check-in must be after the report time.')
        return self


class CareUpdate(Contract):
    update_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    kind: Literal['status', 'message', 'checkin', 'interim_support', 'escalation', 'priority_review']
    actor: str = Field(min_length=1)
    at: datetime
    status_to: Status | None = None
    recipient: str | None = Field(default=None, max_length=200)
    channel: Channel | None = None
    message: str | None = Field(default=None, max_length=4000)
    delivery: Literal['prepared', 'sent', 'received', 'undelivered'] | None = None
    interim_support: str | None = Field(default=None, max_length=500)
    outstanding_needs: list[Need] = Field(default_factory=list)
    next_checkin_at: datetime | None = None
    note: str = Field(default='', max_length=1000)

    @field_validator('at', 'next_checkin_at')
    @classmethod
    def utc_times(cls, value):
        return value if value is None else _utc(value)

    @field_validator('note', 'interim_support')
    @classmethod
    def no_identifiers(cls, value):
        return value if value is None else _no_identifiers(value)

    @model_validator(mode='after')
    def shape(self):
        if self.kind == 'status' and self.status_to is None:
            raise ValueError('A status update needs the new status.')
        if self.kind != 'status' and self.status_to is not None:
            raise ValueError('Only a status update can change the status.')
        if self.kind == 'message' and (not self.message or self.delivery is None or self.channel is None):
            raise ValueError('A message needs its text, channel and delivery state.')
        return self
