"""Gap 1 Community care page (RE:L!NK CARE): a second queue, for people, beside the network queue.

Records what waiting communities need, where they are and how many people need help, and
coordinates them until an authority takes over. It never changes the plan, its approval or
any weight. Authorities and messages are simulated; nothing is dispatched or sent from here.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import streamlit as st
from pydantic import ValidationError

from project.auth import PermissionDenied, can
from project.care import service
from project.care.relay import (NEED_LABELS, community_update_text, crew_contacts, recommend_authorities,
                                referral_text, signal_points)
from project.care.schemas import CHANNELS, NEEDS, STATUSES
from project.ui.auth_view import current_user, needs_role

STATUS_LABELS = {'reported': 'Reported', 'referral_prepared': 'Referral prepared', 'referral_sent': 'Referral sent',
                 'authority_acknowledged': 'Authority acknowledged (simulated)',
                 'handed_over': 'Handed over (simulated)'}
TIER_LABELS = {'standard': 'Standard', 'waiting': 'Waiting long', 'escalated': 'Escalated', 'critical': 'Critical',
               'not waiting': 'No longer waiting (request still open)'}
LIMITS = ('Synthetic data. Authorities and messages are simulated: nothing is dispatched or sent. '
          'Planned times are plans, not promises. Group counts can overlap, so they are never added up as '
          'unique people. The waiting list checks each site\'s own equipment, link and power, so a site behind '
          'a broken parent link can be missed.')


def _now():
    return datetime.now(timezone.utc)


def _clock(moment):
    return moment.strftime('%H:%M UTC')


def _needs(needs):
    return ', '.join(NEED_LABELS.get(n, n) for n in needs)


def _run(action, success):
    """Call a service write and show its error instead of crashing the page."""
    try:
        action()
    except PermissionDenied as error:
        st.error(str(error))
    except (ValueError, ValidationError) as error:
        st.error(f'Not saved: {error}')
    else:
        st.toast(success)
        st.rerun()


def render_community_care(choice, session, root):
    user = current_user()
    st.html('<div class="relink-eyebrow">Community care</div>')
    st.title('People waiting behind the network queue.')
    st.write('A community can be last in the network queue and first in the care queue. This page records what '
             'waiting areas need and keeps them informed until an authority takes over. '
             '**It never changes the restoration plan or its approval.**')
    st.caption(LIMITS)
    try:
        areas = service.waiting_areas(choice, session, root)
    except service.CareBlocked as blocked:
        st.info(str(blocked))
        return
    result = session.core.current
    scenario = choice.scenario
    sid = scenario.scenario_id
    now = _now()
    rows = service.care_queue(root, sid, now)
    queue = [row['request'] for row in rows]
    requests = {r.request_id: r for r in queue}
    late = {row['request'].request_id for row in rows if row['overdue']}
    by_site = {row['site_id']: row for row in areas}
    labels = {s.site_id: s.label for s in scenario.sites}

    open_requests = [r for r in requests.values() if r.status != 'handed_over']
    cols = st.columns(5)
    cols[0].metric('Waiting areas', sum(1 for row in areas if row['waiting']))
    cols[1].metric('Areas assessed', sum(1 for row in areas if row['assessed']))
    cols[2].metric('Groups recorded', len(requests))
    cols[3].metric('Urgent open', sum(1 for r in open_requests if r.urgent))
    cols[4].metric('Check-ins overdue', len(late))
    for request in queue:
        if request.request_id in late:
            st.error(f'Check-in overdue: {request.site_id} · {request.landmark} · group {request.group_ref} '
                     f'(due {_clock(request.next_checkin_at)}). Contact the community and record a check-in.')

    _monitor(root, user, choice, areas, labels, now)

    tabs = st.tabs(['Waiting communities', 'Register needs', 'Coordinate support', 'Community updates',
                    'Share with agencies'])
    with tabs[0]:
        _waiting(areas)
    with tabs[1]:
        _register(root, choice, session, user, areas, labels)
    with tabs[2]:
        _coordinate(root, user, queue, late, by_site, labels)
    with tabs[3]:
        _updates(root, user, queue, by_site, labels, result, scenario)
    with tabs[4]:
        _share(root, user, choice, areas, now)


def _waiting(areas):
    st.subheader('Waiting communities')
    st.caption('Built from the Gap 2 watch list of the current plan: every queued area that is not critical. '
               'Network rank orders repairs; it does not order care.')
    if not areas:
        st.caption('No community is waiting for the network right now.')
        return
    st.dataframe([{
        'Network rank': row['network_rank'] if row['network_rank'] is not None else 'not queued',
        'Area': f"{row['label']} ({row['site_id']})",
        'Tier': TIER_LABELS.get(row['tier'], row['tier']),
        'Network help planned at': (f"minute {row['scheduled_at_min']}" if row['scheduled_at_min'] is not None
                                    else 'not scheduled'),
        'Needs': (f"{row['open_requests']} open request(s) · {row['people_reported']} people reported"
                  if row['assessed'] else 'Needs not collected'),
    } for row in areas], hide_index=True, width='stretch')


def _register(root, choice, session, user, areas, labels):
    st.subheader('Register needs')
    st.caption('Group level only: no names or phone numbers. Registering the same group again updates its record.')
    if not can(user, 'register_need'):
        st.caption(needs_role('register_need'))
        return
    sites = [row['site_id'] for row in areas]
    if not sites:
        st.caption('No waiting area to register.')
        return
    with st.form('care_register', clear_on_submit=False):
        left, right = st.columns(2)
        site = left.selectbox('Area', sites, format_func=lambda s: f'{labels.get(s, s)} ({s})')
        group = right.text_input('Group reference', value='G1', max_chars=20)
        landmark = st.text_input('Where they are (landmark)', placeholder='community hall', max_chars=120)
        left, right = st.columns(2)
        people = left.number_input('People needing help', min_value=1, value=1, step=1)
        vulnerable = right.number_input('Of whom vulnerable (optional)', min_value=0, value=0, step=1)
        needs = st.multiselect('What they need', NEEDS, format_func=lambda n: NEED_LABELS[n])
        urgent = st.checkbox('Urgent')
        left, right = st.columns(2)
        source = left.text_input('Reported by', value='community representative by phone', max_chars=120)
        channel = right.selectbox('Relay channel', CHANNELS, format_func=lambda c: c.replace('_', ' '))
        notes = st.text_area('Notes (no names or phone numbers)', max_chars=500)
        checkin = st.number_input('Next check-in in (minutes)', min_value=1, max_value=1440, value=30, step=1)
        submitted = st.form_submit_button('Record needs', type='primary')
    if submitted:
        now = _now()
        _run(lambda: service.register_request(
            root, choice, session, user, site_id=site, group_ref=group.strip(), landmark=landmark.strip(),
            people_count=int(people), vulnerable_count=int(vulnerable) or None, needs=list(needs), urgent=urgent,
            source=source.strip(), relay_channel=channel, notes=notes.strip(),
            next_checkin_at=now + timedelta(minutes=int(checkin))), f'Needs recorded for {site}.')


def _next_status(status):
    i = STATUSES.index(status)
    return STATUSES[i + 1] if i + 1 < len(STATUSES) else None


def _coordinate(root, user, queue, late, by_site, labels):
    st.subheader('Care queue')
    st.caption('Urgent first, then overdue check-ins, then the longest waiting. Network rank is never used.')
    if not queue:
        st.caption('No needs recorded yet. Register a group in the Register needs tab.')
        return
    st.dataframe([{
        'Care order': i + 1, 'Area': f"{labels.get(r.site_id, r.site_id)} ({r.site_id})",
        'Network rank': (by_site.get(r.site_id) or {}).get('network_rank') or '—',
        'Where': r.landmark, 'People': r.people_count, 'Needs': _needs(r.needs),
        'Urgent': 'yes' if r.urgent else '', 'Status': STATUS_LABELS[r.status],
        'Next check-in': _clock(r.next_checkin_at) + (' · overdue' if r.request_id in late else ''),
    } for i, r in enumerate(queue)], hide_index=True, width='stretch')
    for i, request in enumerate(queue):
        title = (f'{i + 1}. {request.site_id} · {request.landmark} · group {request.group_ref} · '
                 f'{request.people_count} people' + (' · URGENT' if request.urgent else '') +
                 f' · {STATUS_LABELS[request.status]}')
        with st.expander(title, expanded=i == 0):
            _request_detail(root, user, request, by_site.get(request.site_id))


def _request_detail(root, user, request, area):
    rid = request.request_id
    st.write('**Suggested authority:** ' + '; '.join(recommend_authorities(request.needs)))
    text = referral_text(request, area)
    st.code(text, language=None)
    st.download_button('Download referral', text, file_name=f'referral-{request.site_id}-{request.group_ref}.txt',
                       key=f'care_dl_ref_{rid}')
    trail = ' → '.join(('**' + STATUS_LABELS[s] + '**') if s == request.status else STATUS_LABELS[s]
                       for s in STATUSES)
    st.caption(trail)
    nxt = _next_status(request.status)
    if nxt is not None:
        permission = 'confirm_handover' if nxt == 'handed_over' else 'coordinate_care'
        note = st.text_input('Note for this step', key=f'care_note_{rid}',
                             placeholder=('Required: who confirmed this and how' if nxt in service.NOTE_REQUIRED
                                          else 'Optional'))
        if can(user, permission):
            if st.button(f'Mark: {STATUS_LABELS[nxt]}', key=f'care_adv_{rid}'):
                _run(lambda: service.advance_status(root, rid, user, nxt, note.strip()),
                     f'{request.site_id}: {STATUS_LABELS[nxt]}')
        else:
            st.caption(needs_role(permission))
    else:
        st.success('Handed over to the responsible authority (simulated). Kept here for the record.')
    if request.status != 'handed_over':
        st.markdown('**Record a check-in**')
        if can(user, 'register_need'):
            with st.form(f'care_checkin_{rid}'):
                outstanding = st.multiselect('Still needed', NEEDS, default=list(request.needs),
                                             format_func=lambda n: NEED_LABELS[n])
                interim = st.text_input('Interim support given', placeholder='water delivered by volunteers',
                                        max_chars=200)
                minutes = st.number_input('Next check-in in (minutes)', min_value=1, max_value=1440, value=30)
                note = st.text_input('Note', max_chars=500)
                if st.form_submit_button('Record check-in'):
                    _run(lambda: service.record_checkin(
                        root, rid, user, list(outstanding), next_checkin_at=_now() + timedelta(minutes=int(minutes)),
                        interim_support=interim.strip() or None, note=note.strip()),
                         'Check-in recorded.')
        else:
            st.caption(needs_role('register_need'))
    history = service.history(root, rid)
    if history:
        st.dataframe([{'When': _clock(u.at), 'What': u.kind, 'By': u.actor,
                       'Detail': ' · '.join(x for x in [
                           STATUS_LABELS.get(u.status_to, '') if u.status_to else '',
                           f'{u.delivery} via {u.channel}' if u.delivery else '',
                           u.interim_support or '',
                           ('still needed: ' + _needs(u.outstanding_needs)) if u.outstanding_needs else '',
                           u.note] if x)} for u in history], hide_index=True, width='stretch')


def _updates(root, user, queue, by_site, labels, result, scenario):
    st.subheader('Community updates')
    st.caption('A plain message for a community representative to pass on, built only from recorded facts. '
               'Community Relay: the nearest working signal, a crew already planned to pass, or a person.')
    active = [r for r in queue if r.status != 'handed_over']
    if not active:
        st.caption('No open request to update.')
        return
    request = st.selectbox('Request', active, key='care_update_request',
                           format_func=lambda r: f'{r.site_id} · {r.landmark} · group {r.group_ref}')
    minute = scenario.current_time_min
    signal = signal_points(result.state, result.plan, request.site_id, minute)
    crews = crew_contacts(result.plan, request.site_id, scenario)
    left, right = st.columns(2)
    with left:
        st.markdown('**Nearest working signal**')
        if signal:
            for point in signal[:3]:
                st.write(f"{'Your own site' if point['local'] else point['label']} ({point['site_id']}) · "
                         f"{point['distance']} grid units" +
                         (f" · stored power until minute {point['until_min']}" if point['until_min'] is not None
                          else ''))
        else:
            st.caption('No working site is known right now.')
    with right:
        st.markdown('**Crew courier (planned)**')
        if crews:
            for crew in crews:
                st.write(f"Crew {crew['crew_id']} · {'passes' if crew['passing'] else 'works at'} "
                         f"{request.site_id} from minute {crew['arrives_min']} ({crew['action_id']})")
        else:
            st.caption('No crew is planned to reach this area.')
    guidance = st.text_area('Extra guidance (optional, replaces the general advice)', key=f'care_guid_{request.request_id}',
                            max_chars=500)
    text = community_update_text(request, by_site.get(request.site_id), signal, crews, guidance)
    st.code(text, language=None)
    st.download_button('Download update', text, file_name=f'update-{request.site_id}-{request.group_ref}.txt',
                       key=f'care_dl_upd_{request.request_id}')
    if not can(user, 'coordinate_care'):
        st.caption(needs_role('coordinate_care'))
        return
    cols = st.columns(3)
    for col, delivery in zip(cols, ('prepared', 'sent', 'received')):
        if col.button(f'Mark {delivery}', key=f'care_msg_{delivery}_{request.request_id}'):
            _run(lambda d=delivery: service.record_message(root, request.request_id, user, 'community representative',
                                                           request.relay_channel, text, d),
                 f'Update marked {delivery}.')
    st.caption('Prepared, sent and received are recorded separately. Nothing is sent from this page.')


DECISION_LABELS = {'raise_network_priority': 'Raise network priority (replan with this area first)',
                   'keep_network_priority': 'Keep network priority (humanitarian response only)'}


def _monitor(root, user, choice, areas, labels, now):
    """Response monitor: life-safety first, a response clock per request and one quick action each."""
    rows = service.response_monitor(root, choice.scenario.scenario_id, areas, choice.scenario.current_time_min, now)
    st.subheader('Response monitor')
    st.caption(f'Life-safety = urgent, needs medicine or evacuation (or vulnerable people), and network help is '
               f'{service.FAR_MIN}+ minutes away or not scheduled. Targets from report: urgent referral sent in '
               f'{service.TARGETS[True]["referral_sent"]} min and acknowledged in '
               f'{service.TARGETS[True]["authority_acknowledged"]} min; others '
               f'{service.TARGETS[False]["referral_sent"]} and {service.TARGETS[False]["authority_acknowledged"]} min.')
    if not rows:
        st.caption('No open request. Register needs to start monitoring.')
        return
    st.dataframe([{
        'Area': f"{labels.get(r['request'].site_id, r['request'].site_id)} ({r['request'].site_id})",
        'Group': r['request'].group_ref, 'People': r['request'].people_count,
        'Life-safety': 'YES' if r['life_safety'] else '', 'Waiting (min)': r['age_min'],
        'Next target': (f"{r['target'].replace('_', ' ')} " +
                        (f"overdue by {-r['due_in_min']} min" if r['breached'] else f"in {r['due_in_min']} min"))
                       if r['target'] else 'done',
        'Escalation': (DECISION_LABELS.get(r['review'], r['review']) if r['review'] else
                       'waiting for manager' if r['escalated'] else ''),
        'Next action': r['next_action'],
    } for r in rows], hide_index=True, width='stretch')
    for r in rows:
        request, rid = r['request'], r['request'].request_id
        if not (r['life_safety'] or r['breached']):
            continue
        box = st.container(border=True)
        box.error(f"{'LIFE-SAFETY' if r['life_safety'] else 'TARGET MISSED'}: {request.site_id} · {request.landmark} · "
                  f"{request.people_count} people · {_needs(request.needs)}. Next: {r['next_action']}.")
        if r['next_action'] == 'Escalate to the Restoration Manager' and can(user, 'coordinate_care'):
            note = box.text_input('Why this cannot wait for the network', key=f'care_esc_note_{rid}',
                                  value=f'{request.people_count} people need {_needs(request.needs)}; network help is '
                                        'not soon.')
            if box.button('Escalate now', key=f'care_esc_{rid}', type='primary'):
                _run(lambda: service.escalate(root, rid, user, note), 'Escalated to the Restoration Manager.')
        elif r['next_action'] == 'Manager decision on network priority':
            if can(user, 'decide_priority'):
                choice_ = box.radio('Decision', service.PRIORITY_DECISIONS, key=f'care_dec_{rid}',
                                    format_func=lambda d: DECISION_LABELS[d])
                note = box.text_input('Reason', key=f'care_dec_note_{rid}')
                if box.button('Record decision', key=f'care_dec_btn_{rid}', type='primary'):
                    _run(lambda: service.decide_priority_review(root, rid, user, choice_, note),
                         'Decision recorded.')
                box.caption('Raising priority is a signed request to replan with this area first; the approved plan '
                            'stays unchanged until a new plan is generated and approved.')
            else:
                box.caption('Waiting for the Restoration Manager. ' + needs_role('decide_priority'))
        elif r['next_action'] == 'Send the referral to the authority' and can(user, 'coordinate_care'):
            nxt = _next_status(request.status)
            if box.button(f'Quick action: mark {STATUS_LABELS[nxt].lower()}', key=f'care_quick_{rid}', type='primary'):
                _run(lambda: service.advance_status(root, rid, user, nxt,
                                                    'Quick action from the response monitor (simulated).'),
                     f'{request.site_id}: {STATUS_LABELS[nxt]}')
        if any(u for u in [r['review']] if u == 'raise_network_priority'):
            box.info('Manager raised network priority: the coordinator replans on Planning with this area first.')


def _share(root, user, choice, areas, now):
    st.subheader('Share with agencies')
    st.caption('A situation report for disaster management, health and relief agencies: group-level, no names or '
               'phone numbers. Standard JSON and CSV, so any agency system or spreadsheet can read it.')
    report = service.situation_report(root, choice, areas, now)
    cols = st.columns(5)
    for col, (label, key) in zip(cols, [('Groups', 'groups'), ('Open', 'open'), ('Urgent open', 'urgent_open'),
                                        ('Life-safety', 'life_safety_open'), ('Overdue', 'checkins_overdue')]):
        col.metric(label, report['summary'][key])
    if not can(user, 'export_records'):
        st.caption(needs_role('export_records'))
    else:
        import json
        stamp = now.strftime('%Y%m%dT%H%MZ')
        left, right = st.columns(2)
        left.download_button('Download situation report (JSON)', json.dumps(report, indent=2),
                             file_name=f'relink-care-{report["incident"]}-{stamp}.json', mime='application/json',
                             key='care_share_json')
        right.download_button('Download situation report (CSV)', service.situation_csv(report),
                              file_name=f'relink-care-{report["incident"]}-{stamp}.csv', mime='text/csv',
                              key='care_share_csv')
    with st.expander('What is shared'):
        st.json(report['summary'])
        st.write('; '.join(report['notes']))
    st.html('<div style="margin-top:14px"><button disabled title="Coming soon in a future release" '
            'style="width:100%;padding:14px 18px;border-radius:12px;border:1px solid var(--rl-border-strong);'
            'background:var(--rl-bg);color:var(--rl-text-2);font-weight:600;cursor:not-allowed;text-align:left">'
            '📡 Live agency link + cell broadcast: push alerts to every phone in a waiting area and stream this '
            'report to the national disaster management system in real time'
            '<span style="float:right;color:var(--rl-amber)">Coming soon · future release</span></button></div>')


def care_badges(root, choice, user, now=None):
    """[(page, message)] for the sidebar: overdue check-ins and handovers waiting for the manager."""
    if choice is None or user is None:
        return []
    now = now or _now()
    sid = choice.scenario.scenario_id
    out = []
    if can(user, 'register_need') or can(user, 'coordinate_care'):
        late = len(service.overdue(root, sid, now))
        if late:
            out.append(('Community care', f'{late} check-in{"s" if late != 1 else ""} overdue'))
    if can(user, 'confirm_handover'):
        waiting = sum(1 for r in service.list_requests(root, sid) if r.status == 'authority_acknowledged')
        if waiting:
            out.append(('Community care', f'{waiting} handover{"s" if waiting != 1 else ""} to confirm'))
    if can(user, 'decide_priority'):
        reviews = len(service.pending_reviews(root, sid))
        if reviews:
            out.append(('Community care', f'{reviews} life-safety escalation{"s" if reviews != 1 else ""} to decide'))
    return out

