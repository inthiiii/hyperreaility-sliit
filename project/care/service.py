"""RE:L!NK CARE service: waiting communities, needs intake, the care queue, status, check-ins and messages.

Permission checks live here, not only in the UI. Nothing here changes the incident input, the plan
or its approval: care records are stored separately and never feed the planner.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from project.auth import require
from project.care import store
from project.care.schemas import STATUSES, CareRequest, CareUpdate

WAITING_TIERS = ('standard', 'waiting')
NOTE_REQUIRED = ('referral_sent', 'authority_acknowledged', 'handed_over')


class CareBlocked(ValueError):
    """A care action cannot proceed; the message is safe to show to the operator."""


def _now(now=None):
    return now or datetime.now(timezone.utc)


def current_result(choice, session):
    """The plan run for exactly this incident input, or None."""
    result = session.core.current
    if result is None or result.plan is None or result.state.source_hash != choice.content_hash:
        return None
    return result


def waiting_areas(choice, session, root=None) -> list[dict]:
    """Queued, non-critical areas from the Gap 2 watch list of the current plan, plus any site that still
    has an open care request (records stay visible after restoration or a priority change)."""
    from project.ui.watchlist import committed_work, rows_for
    result = current_result(choice, session)
    if result is None:
        raise CareBlocked('Generate a plan for this incident first: waiting areas come from the current plan.')
    labels = {s.site_id: s.label for s in choice.scenario.sites}
    requests = list_requests(root, choice.scenario.scenario_id) if root is not None else []
    open_by_site = {}
    for r in requests:
        if r.status != 'handed_over':
            open_by_site.setdefault(r.site_id, []).append(r)
    rows, seen = [], set()
    for row in rows_for(result, committed=committed_work(session)):
        waiting = row['rank'] is not None and not row['under_way'] and row['tier'] in WAITING_TIERS
        if not waiting and row['site_id'] not in open_by_site:
            continue
        seen.add(row['site_id'])
        rows.append(_area(row['site_id'], labels, open_by_site, waiting=waiting, network_rank=row['rank'],
                          tier=row['tier'], scheduled_at_min=row['scheduled_at_min'],
                          severe_at_min=row['severe_at_min']))
    for site_id in open_by_site:
        if site_id not in seen:
            rows.append(_area(site_id, labels, open_by_site, waiting=False, network_rank=None, tier='not waiting',
                              scheduled_at_min=None, severe_at_min=None))
    return rows


def _area(site_id, labels, open_by_site, **fields):
    open_requests = open_by_site.get(site_id, [])
    return {'site_id': site_id, 'label': labels.get(site_id, site_id), **fields,
            'assessed': bool(open_requests), 'open_requests': len(open_requests),
            # Groups can overlap, so this is reported people, never "unique victims".
            'people_reported': sum(r.people_count for r in open_requests) if open_requests else None}


def register_request(root, choice, session, user, *, site_id, group_ref, landmark, people_count, needs, urgent,
                     source, relay_channel, next_checkin_at, vulnerable_count=None, notes='', now=None) -> CareRequest:
    """Record a group's needs. The same (incident, site, group) updates that record instead of duplicating it."""
    require(user, 'register_need')
    if site_id not in {s.site_id for s in choice.scenario.sites}:
        raise CareBlocked(f'{site_id} is not a site of {choice.scenario.scenario_id}.')
    now = _now(now)
    scenario_id = choice.scenario.scenario_id
    with store.connect(root) as conn:
        existing = store.find_group(conn, scenario_id, site_id, group_ref.strip())
        if existing is not None and existing.status == 'handed_over':
            raise CareBlocked('This group was already handed over. Register it under a new group reference.')
        request = CareRequest(
            request_id=existing.request_id if existing else str(uuid4()), scenario_id=scenario_id, site_id=site_id,
            group_ref=group_ref.strip(), landmark=landmark.strip(), people_count=people_count,
            vulnerable_count=vulnerable_count, needs=list(needs), urgent=urgent, source=source.strip(),
            relay_channel=relay_channel, notes=notes.strip(), recorded_by=user.label,
            created_at=existing.created_at if existing else now, next_checkin_at=next_checkin_at,
            status=existing.status if existing else 'reported')
        if existing is not None and existing == request:
            return existing                                      # an exact resubmission changes nothing
        update = CareUpdate(update_id=str(uuid4()), request_id=request.request_id, kind='checkin', actor=user.label,
                            at=now, outstanding_needs=request.needs, next_checkin_at=next_checkin_at,
                            note='Needs report updated.' if existing else 'Needs reported.')
        store.save(conn, request, update)
    return request


def list_requests(root, scenario_id) -> list[CareRequest]:
    with store.connect(root) as conn:
        return store.list_requests(conn, scenario_id)


def history(root, request_id) -> list[CareUpdate]:
    with store.connect(root) as conn:
        return store.list_updates(conn, request_id)


def _outstanding(updates, request):
    checkins = [u for u in updates if u.kind == 'checkin']
    return checkins[-1].outstanding_needs if checkins else list(request.needs)


def care_queue(root, scenario_id, now=None) -> list[dict]:
    """Open requests first: urgent, then overdue check-ins, then the longest waiting. Never uses network rank.
    Handed-over requests follow at the end for the record."""
    now = _now(now)
    rows = []
    with store.connect(root) as conn:
        for request in store.list_requests(conn, scenario_id):
            updates = store.list_updates(conn, request.request_id)
            open_ = request.status != 'handed_over'
            rows.append({'request': request, 'open': open_, 'overdue': open_ and request.next_checkin_at < now,
                         'outstanding_needs': _outstanding(updates, request),
                         'waited_min': int((now - request.created_at).total_seconds() // 60),
                         'updates': len(updates)})
    return sorted(rows, key=lambda r: (not r['open'], not r['request'].urgent, not r['overdue'],
                                       r['request'].created_at))


def overdue(root, scenario_id, now=None) -> list[CareRequest]:
    return [r['request'] for r in care_queue(root, scenario_id, now) if r['overdue']]


def _load(conn, request_id) -> CareRequest:
    request = store.get_request(conn, request_id)
    if request is None:
        raise CareBlocked('Unknown care request.')
    return request


def advance_status(root, request_id, user, to, note='', now=None) -> CareUpdate:
    """Move a request exactly one step forward. Sending, acknowledgement and handover need a note;
    only the Restoration Manager confirms handover."""
    require(user, 'confirm_handover' if to == 'handed_over' else 'coordinate_care')
    if to not in STATUSES:
        raise CareBlocked(f'Unknown status {to}.')
    if to in NOTE_REQUIRED and not note.strip():
        raise CareBlocked('Record who confirmed this and how (a short note is required).')
    with store.connect(root) as conn:
        request = _load(conn, request_id)
        current = STATUSES.index(request.status)
        if STATUSES.index(to) != current + 1:
            raise CareBlocked(f'A request moves one step at a time: {request.status} cannot become {to}.')
        update = CareUpdate(update_id=str(uuid4()), request_id=request_id, kind='status', actor=user.label,
                            at=_now(now), status_to=to, note=note.strip())
        store.save(conn, request.model_copy(update={'status': to}), update)
    return update


def record_checkin(root, request_id, user, outstanding_needs, next_checkin_at=None, interim_support=None, note='',
                   now=None) -> CareUpdate:
    """A follow-up with the community. Interim support is recorded here and never counts as a handover."""
    require(user, 'register_need')
    now = _now(now)
    with store.connect(root) as conn:
        request = _load(conn, request_id)
        if request.status == 'handed_over':
            raise CareBlocked('This request was already handed over.')
        if next_checkin_at is not None and next_checkin_at <= now:
            raise CareBlocked('The next check-in must be in the future.')
        update = CareUpdate(update_id=str(uuid4()), request_id=request_id, kind='checkin', actor=user.label, at=now,
                            outstanding_needs=list(outstanding_needs), next_checkin_at=next_checkin_at,
                            interim_support=(interim_support or '').strip() or None, note=note.strip())
        changed = request.model_copy(update={'next_checkin_at': next_checkin_at}) if next_checkin_at else request
        store.save(conn, changed, update)
    return update


def record_message(root, request_id, user, recipient, channel, message, delivery, note='', now=None) -> CareUpdate:
    """A referral or community update and its delivery state (prepared, sent, received or undelivered)."""
    require(user, 'coordinate_care')
    with store.connect(root) as conn:
        request = _load(conn, request_id)
        update = CareUpdate(update_id=str(uuid4()), request_id=request_id, kind='message', actor=user.label,
                            at=_now(now), recipient=recipient, channel=channel, message=message, delivery=delivery,
                            note=note.strip())
        store.save(conn, request, update)
    return update
