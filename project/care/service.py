"""RE:L!NK CARE service: waiting communities, needs intake, the care queue, status, check-ins and messages.

Permission checks live here, not only in the UI. Nothing here changes the incident input, the plan
or its approval: care records are stored separately and never feed the planner.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from project.auth import require
from project.care import store
from project.care.relay import AUTHORITY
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


# ---- Life-safety escalation and response monitoring -------------------------------------------------
# The towers come first in the network queue, but a life-safety need in a waiting area must not wait for them.
# These rules are deterministic and fixed here (no model sets them); a person decides every escalation.

LIFE_SAFETY_NEEDS = ('medicine', 'evacuation')
FAR_MIN = 60                                     # network help this far away (or none) counts as "not soon"
TARGETS = {True: {'referral_sent': 15, 'authority_acknowledged': 30},     # urgent: minutes from report
           False: {'referral_sent': 60, 'authority_acknowledged': 120}}
PRIORITY_DECISIONS = ('raise_network_priority', 'keep_network_priority')


def life_safety(request, area, current_min) -> bool:
    """Urgent, a life-safety need (or vulnerable people), and the network will not reach the area soon."""
    if request.status == 'handed_over' or not request.urgent:
        return False
    serious = any(n in LIFE_SAFETY_NEEDS for n in request.needs) or bool(request.vulnerable_count)
    planned = (area or {}).get('scheduled_at_min')
    far = planned is None or planned - current_min >= FAR_MIN
    return serious and far


def response_monitor(root, scenario_id, areas, current_min, now=None) -> list[dict]:
    """One row per open request: the response clock, the next target, whether it is breached, the escalation state
    and the next quick action. Life-safety rows first."""
    now = _now(now)
    by_site = {a['site_id']: a for a in areas}
    rows = []
    for row in care_queue(root, scenario_id, now):
        request = row['request']
        if not row['open']:
            continue
        updates = history(root, request.request_id)
        reached = {u.status_to: u.at for u in updates if u.kind == 'status'}
        escalation = next((u for u in reversed(updates) if u.kind == 'escalation'), None)
        review = next((u for u in reversed(updates) if u.kind == 'priority_review'), None)
        age = int((now - request.created_at).total_seconds() // 60)
        target, due_in = None, None
        for step, limit in TARGETS[request.urgent].items():
            if step not in reached:
                target, due_in = step, limit - age
                break
        flag = life_safety(request, by_site.get(request.site_id), current_min)
        if flag and escalation is None:
            action = 'Escalate to the Restoration Manager'
        elif escalation is not None and review is None:
            action = 'Manager decision on network priority'
        elif request.status in ('reported', 'referral_prepared'):
            action = 'Send the referral to the authority'
        elif row['overdue']:
            action = 'Check in with the community'
        else:
            action = 'Wait for authority acknowledgement' if request.status == 'referral_sent' else 'Confirm handover'
        rows.append({'request': request, 'age_min': age, 'life_safety': flag, 'target': target, 'due_in_min': due_in,
                     'breached': due_in is not None and due_in < 0, 'overdue': row['overdue'],
                     'escalated': escalation is not None, 'review': review.recipient if review else None,
                     'next_action': action})
    return sorted(rows, key=lambda r: (not r['life_safety'], not r['breached'], not r['request'].urgent,
                                       r['request'].created_at))


def escalate(root, request_id, user, note, now=None) -> CareUpdate:
    """Ask the Restoration Manager to weigh a life-safety need against the network queue."""
    require(user, 'coordinate_care')
    if not note.strip():
        raise CareBlocked('Say why this cannot wait for the network (a short note is required).')
    with store.connect(root) as conn:
        request = _load(conn, request_id)
        update = CareUpdate(update_id=str(uuid4()), request_id=request_id, kind='escalation', actor=user.label,
                            at=_now(now), recipient='Restoration Manager', note=note.strip())
        store.save(conn, request, update)
    return update


def decide_priority_review(root, request_id, user, decision, note, now=None) -> CareUpdate:
    """The manager's answer. Raising network priority is recorded as a signed request to replan with this area
    first; it never edits the approved plan or policy by itself (approvals stay bound to the plan and state)."""
    require(user, 'decide_priority')
    if decision not in PRIORITY_DECISIONS:
        raise CareBlocked('Choose raise or keep.')
    if not note.strip():
        raise CareBlocked('Record the reason for this decision.')
    with store.connect(root) as conn:
        request = _load(conn, request_id)
        updates = store.list_updates(conn, request_id)
        if not any(u.kind == 'escalation' for u in updates):
            raise CareBlocked('Nothing was escalated for this request.')
        update = CareUpdate(update_id=str(uuid4()), request_id=request_id, kind='priority_review', actor=user.label,
                            at=_now(now), recipient=decision, note=note.strip())
        store.save(conn, request, update)
    return update


def pending_reviews(root, scenario_id) -> list[CareRequest]:
    out = []
    for request in list_requests(root, scenario_id):
        kinds = [u.kind for u in history(root, request.request_id)]
        if 'escalation' in kinds and 'priority_review' not in kinds[kinds.index('escalation'):]:
            out.append(request)
    return out


def situation_report(root, choice, areas, now=None) -> dict:
    """A shareable report for disaster management and relief agencies: group-level only, no personal data.
    Counts are reported people per group; groups may overlap, so they are not unique victims."""
    now = _now(now)
    scenario = choice.scenario
    monitor = {r['request'].request_id: r for r in response_monitor(root, scenario.scenario_id, areas,
                                                                       scenario.current_time_min, now)}
    labels = {s.site_id: s for s in scenario.sites}
    groups = []
    for row in care_queue(root, scenario.scenario_id, now):
        r = row['request']
        site = labels.get(r.site_id)
        m = monitor.get(r.request_id, {})
        groups.append({
            'reference': r.request_id, 'area_id': r.site_id, 'area_label': site.label if site else r.site_id,
            'district': getattr(site, 'district', None), 'lat': getattr(site, 'lat', None),
            'lon': getattr(site, 'lon', None), 'meeting_point': r.landmark, 'group': r.group_ref,
            'people_reported': r.people_count, 'vulnerable_reported': r.vulnerable_count,
            'needs_reported': list(r.needs), 'needs_outstanding': row['outstanding_needs'], 'urgent': r.urgent,
            'life_safety': m.get('life_safety', False), 'status': r.status, 'reported_at_utc': r.created_at.isoformat(),
            'next_checkin_utc': r.next_checkin_at.isoformat(), 'checkin_overdue': row['overdue'],
            'response_target_breached': m.get('breached', False),
            'suggested_authorities': sorted({AUTHORITY[n]
                                             for n in row['outstanding_needs']}),
            'network_repair_planned_at_min': next((a['scheduled_at_min'] for a in areas if a['site_id'] == r.site_id),
                                                  None)})
    return {'format': 'relink-care-sitrep/1', 'generated_at_utc': now.isoformat(), 'incident': scenario.scenario_id,
            'incident_minute': scenario.current_time_min, 'synthetic': True,
            'notes': ['Group-level data only; no names or phone numbers are recorded.',
                      'people_reported is per group; groups may overlap and must not be summed as unique people.',
                      'Network repair times are plans, not promises. Authority actions in this demo are simulated.'],
            'summary': {'groups': len(groups), 'open': sum(g['status'] != 'handed_over' for g in groups),
                        'urgent_open': sum(g['urgent'] and g['status'] != 'handed_over' for g in groups),
                        'life_safety_open': sum(g['life_safety'] for g in groups),
                        'checkins_overdue': sum(g['checkin_overdue'] for g in groups)},
            'groups': groups}


def situation_csv(report) -> str:
    import csv, io
    fields = ['reference', 'area_id', 'area_label', 'district', 'lat', 'lon', 'meeting_point', 'group',
              'people_reported', 'vulnerable_reported', 'needs_outstanding', 'urgent', 'life_safety', 'status',
              'reported_at_utc', 'next_checkin_utc', 'checkin_overdue', 'response_target_breached',
              'suggested_authorities', 'network_repair_planned_at_min']
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for g in report['groups']:
        writer.writerow({**g, 'needs_outstanding': ';'.join(g['needs_outstanding']),
                         'suggested_authorities': ';'.join(g['suggested_authorities'])})
    return out.getvalue()
