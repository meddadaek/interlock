/* ============================================================
   Interlock — Review Console

   Reads the response contract defined in /contracts/README.md.
   Today that comes from mock/queue.json. When the Check Engine
   exists, change SOURCE to the gateway URL and nothing else moves.
   ============================================================ */

const SOURCE = 'mock/queue.json';

const state = {
  proposals: [],
  policy: null,
  selectedId: null,
  filter: 'pending',
  showSuppressed: {},
};

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const SEV_ORDER = { contraindicated: 4, major: 3, moderate: 2, minor: 1 };

function timeAgo(iso) {
  const then = new Date(iso).getTime();
  const mins = Math.max(0, Math.round((Date.parse('2026-08-27T12:00:00Z') - then) / 60000));
  if (mins < 1) return 'now';
  if (mins < 60) return mins + 'm ago';
  const h = Math.floor(mins / 60);
  return h < 24 ? h + 'h ago' : Math.floor(h / 24) + 'd ago';
}

function actionLabel(p) {
  const a = p.proposed_action;
  return `${a.type === 'prescribe' ? 'Prescribe' : a.type} ${a.drug.name} ${a.dose}`;
}

/* ---------------------------------------------------------- load */

async function load() {
  let data;
  try {
    const res = await fetch(SOURCE, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    data = await res.json();
  } catch (err) {
    $('#detail').innerHTML =
      `<div class="empty"><div class="empty-mark"></div>
       <p>Could not load ${esc(SOURCE)} — ${esc(err.message)}.<br>
       Serve this directory over HTTP rather than opening the file directly.</p></div>`;
    return;
  }

  state.proposals = data.proposals || [];
  state.policy = data.policy || null;

  renderStats();
  renderPolicy();
  renderQueue();
  $('#detail').innerHTML = $('#tpl-empty').innerHTML;
}

/* ---------------------------------------------------------- topbar */

function renderStats() {
  const n = (v) => state.proposals.filter(
    (p) => p.verdict === v && p.status === 'pending').length;

  $('#stats').innerHTML = `
    <div class="stat"><span class="stat-n is-block">${n('block')}</span><span class="stat-l">Blocked</span></div>
    <div class="stat"><span class="stat-n is-review">${n('review')}</span><span class="stat-l">Awaiting review</span></div>
    <div class="stat"><span class="stat-n is-allow">${n('allow')}</span><span class="stat-l">Cleared</span></div>
    <div class="stat"><span class="stat-n">${state.proposals.reduce((s, p) => s + (p.suppressed_count || 0), 0)}</span><span class="stat-l">Suppressed</span></div>`;
}

function renderPolicy() {
  if (!state.policy) return;
  $('#policy-chip').innerHTML =
    `policy <b>${esc(state.policy.id)}</b> &middot; auto-allow &le; ${esc(state.policy.auto_allow_at_or_below)}`;
}

/* ---------------------------------------------------------- queue */

function visibleProposals() {
  const list = state.proposals.filter((p) =>
    state.filter === 'all' ? true :
    state.filter === 'pending' ? p.status === 'pending' :
    p.status === 'decided');

  // Highest-severity, highest-triage first — the queue is itself a triage device.
  return list.sort((a, b) => {
    const top = (p) => Math.max(0, ...(p.findings || []).map((f) => SEV_ORDER[f.severity] || 0));
    const ts  = (p) => Math.max(0, ...(p.findings || []).map((f) => f.triage_score || 0));
    return (top(b) - top(a)) || (ts(b) - ts(a)) ||
           (Date.parse(b.received_at) - Date.parse(a.received_at));
  });
}

function renderQueue() {
  const list = visibleProposals();

  $('#queue-list').innerHTML = list.length ? list.map((p, i) => `
    <li class="qi ${p.proposal_id === state.selectedId ? 'is-selected' : ''} ${p.status === 'decided' ? 'is-decided' : ''}"
        data-id="${esc(p.proposal_id)}" style="animation-delay:${i * 28}ms">
      <div class="qi-top">
        <span class="verdict" data-v="${esc(p.verdict)}">${esc(p.verdict)}</span>
        <span class="qi-action">${esc(actionLabel(p))}</span>
        <span class="qi-time">${esc(timeAgo(p.received_at))}</span>
      </div>
      <div class="qi-meta">
        <span class="qi-ref">${esc(p.patient_ref)}</span>
        <span class="qi-dot">&middot;</span>
        <span>${esc(p.agent.name)}</span>
        ${p.findings.length ? `<span class="qi-dot">&middot;</span><span>${p.findings.length} finding${p.findings.length > 1 ? 's' : ''}</span>` : ''}
      </div>
    </li>`).join('')
    : `<li class="qi" style="cursor:default;color:var(--text-3)">Nothing here.</li>`;

  $$('.qi[data-id]').forEach((el) =>
    el.addEventListener('click', () => select(el.dataset.id)));
}

function select(id) {
  state.selectedId = id;
  renderQueue();
  renderDetail();
  $('#detail').scrollTop = 0;
}

/* ---------------------------------------------------------- detail */

function renderDetail() {
  const p = state.proposals.find((x) => x.proposal_id === state.selectedId);
  if (!p) { $('#detail').innerHTML = $('#tpl-empty').innerHTML; return; }

  const c = p.patient_context;
  const a = p.proposed_action;

  const findings = [...p.findings].sort(
    (x, y) => (SEV_ORDER[y.severity] || 0) - (SEV_ORDER[x.severity] || 0));

  $('#detail').innerHTML = `
    <div class="d-inner">

      <div class="d-head">
        <div class="d-eyebrow">
          <span class="verdict" data-v="${esc(p.verdict)}">${esc(p.verdict)}</span>
          <span>${esc(p.proposal_id)}</span>
          <span class="qi-dot">&middot;</span>
          <span>${esc(p.agent.name)} / ${esc(p.agent.model)}</span>
          <span class="qi-dot">&middot;</span>
          <span>${esc(timeAgo(p.received_at))}</span>
        </div>
        <h1 class="d-title">${esc(a.drug.name)} <em>${esc(a.dose)}</em> ${esc(a.frequency)}${a.duration_days ? `, ${a.duration_days} days` : ''}</h1>
        <div class="d-rationale">
          <span>Agent rationale</span>${esc(p.rationale)}
        </div>
      </div>

      ${renderContext(c, p)}
      ${renderFindings(findings, p)}
      ${p.status === 'decided' ? renderDecided(p) : renderDecisionBar(p)}

    </div>`;

  wireDetail(p);
}

function renderContext(c, p) {
  const egfrFlag = c.egfr != null && c.egfr < 60;
  const ageFlag  = c.age_years >= 65;

  return `
    <div class="sec">
      <div class="sec-h"><h3>Patient context</h3><div class="rule"></div>
        <span class="count">${esc(p.patient_ref)}</span></div>

      <div class="ctx">
        <div class="ctx-cell"><div class="ctx-k">Age</div>
          <div class="ctx-v ${ageFlag ? 'is-flag' : ''}">${esc(c.age_years)} ${esc(c.sex)}</div></div>
        <div class="ctx-cell"><div class="ctx-k">Weight</div>
          <div class="ctx-v">${esc(c.weight_kg)} kg</div></div>
        <div class="ctx-cell"><div class="ctx-k">eGFR</div>
          <div class="ctx-v ${egfrFlag ? 'is-flag' : ''}">${esc(c.egfr)}</div></div>
        <div class="ctx-cell"><div class="ctx-k">Active meds</div>
          <div class="ctx-v">${c.current_medications.length}</div></div>
        <div class="ctx-cell"><div class="ctx-k">Allergies</div>
          <div class="ctx-v ${c.allergies.length ? 'is-flag' : ''}">${c.allergies.length || 'none'}</div></div>
      </div>

      ${c.allergies.length ? `
        <div class="chips-label">Allergies</div>
        <div class="chips">${c.allergies.map((al) =>
          `<span class="chip is-allergy"><b>${esc(al.substance)}</b> &mdash; ${esc(al.reaction)}</span>`).join('')}</div>` : ''}

      ${c.current_medications.length ? `
        <div class="chips-label">Current medications</div>
        <div class="chips">${c.current_medications.map((m) =>
          `<span class="chip"><b>${esc(m.name)}</b> ${esc(m.dose)} ${esc(m.frequency)}</span>`).join('')}</div>` : ''}

      ${c.conditions.length ? `
        <div class="chips-label">Conditions</div>
        <div class="chips">${c.conditions.map((k) => `<span class="chip">${esc(k)}</span>`).join('')}</div>` : ''}
    </div>`;
}

function renderFindings(findings, p) {
  const supp = p.suppressed_count || 0;

  const suppressedBlock = supp ? `
    <div class="suppressed">
      <span class="sup-n">${supp}</span>
      <span class="sup-t">further finding${supp > 1 ? 's were' : ' was'} <b>suppressed by policy</b>
        &mdash; at or below <b>${esc(state.policy?.auto_allow_at_or_below ?? 'minor')}</b> severity.
        Suppression is recorded in the audit log, never silent.</span>
      <button class="sup-btn" data-act="show-suppressed">Show anyway</button>
    </div>` : '';

  if (!findings.length) {
    return `
      <div class="sec">
        <div class="sec-h"><h3>Findings</h3><div class="rule"></div><span class="count">0 escalated</span></div>
        <div class="cleared-panel">
          <div class="cleared-mark">&#10003;</div>
          <div class="cleared-t">Nothing required a human decision.
            <span>No finding reached the escalation threshold under policy
              <b>${esc(state.policy?.id ?? '')}</b>. The agent may proceed.</span></div>
        </div>
        ${suppressedBlock}
      </div>`;
  }

  return `
    <div class="sec">
      <div class="sec-h"><h3>Findings</h3><div class="rule"></div>
        <span class="count">${findings.length} escalated</span></div>

      ${findings.map((f, i) => `
        <div class="finding" data-sev="${esc(f.severity)}" style="animation-delay:${i * 55}ms">
          <div class="finding-bar"></div>
          <div class="finding-body">

            <div class="finding-top">
              <span class="sev">${esc(f.severity)}</span>
              <span class="ftype">${esc(f.type.replace(/_/g, ' '))}</span>
              <span class="triage ${f.unlearned ? 'is-unlearned' : ''}">
                <span class="triage-label">triage</span>
                <span class="triage-bar"><span class="triage-fill" style="width:${Math.round((f.triage_score || 0) * 100)}%"></span></span>
                <span class="triage-n">${(f.triage_score ?? 0).toFixed(2)}</span>
              </span>
            </div>

            <div class="finding-summary">${esc(f.summary)}</div>

            <div class="subjects">${(f.subjects || []).map((s) =>
              `<span class="subject">${esc(s)}</span>`).join('')}</div>

            ${f.management ? `
              <div class="mgmt">
                <div class="mgmt-l">Suggested management</div>
                <div class="mgmt-t">${esc(f.management)}</div>
              </div>` : ''}

            ${(f.evidence || []).map((e) => `
              <div class="evidence">
                <div class="ev-head">
                  <span class="ev-verbatim">verbatim</span>
                  <span>source text &mdash; not model output</span>
                </div>
                <div class="ev-quote">${esc(e.quote)}</div>
                <div class="ev-foot">
                  <span class="ev-src">${esc(e.source)}</span>
                  ${e.url ? `<span class="qi-dot">&middot;</span>
                    <a class="ev-link" href="${esc(e.url)}" target="_blank" rel="noopener">open label</a>` : ''}
                </div>
              </div>`).join('')}

          </div>
        </div>`).join('')}

      ${suppressedBlock}
    </div>`;
}

function renderDecisionBar(p) {
  const blocked = p.verdict === 'block';

  return `
    <div class="decision-bar">
      <div class="sec-h"><h3>Decision</h3><div class="rule"></div></div>

      <textarea class="reason-input" id="reason"
        placeholder="${blocked
          ? 'This proposal is blocked. Record why it was raised, or override with a documented reason.'
          : 'Reason for your decision (recorded in the audit log).'}"></textarea>

      <div class="actions">
        <button class="btn btn-approve" data-act="approve" ${blocked ? 'disabled' : ''}>Approve</button>
        <button class="btn" data-act="modify" ${blocked ? 'disabled' : ''}>Approve with modification</button>
        <button class="btn btn-deny" data-act="deny">Deny</button>
      </div>

      <p class="signal-note">
        Each decision records, per finding, whether you acted on it.<br>
        That is the training signal for the triage model &mdash; <span style="color:var(--text-2)">triage
        scores marked&nbsp;* are label-derived, not yet learned.</span>
      </p>
    </div>`;
}

function renderDecided(p) {
  const d = p.decision;
  return `
    <div class="decided-panel">
      <div class="dp-top">
        <span class="dp-verdict" data-d="${esc(d.decision)}">${esc(d.decision.replace(/_/g, ' '))}</span>
        <span class="dp-who">${esc(d.clinician_name)} &middot; ${esc(timeAgo(d.decided_at))}</span>
      </div>
      <div class="dp-reason">${esc(d.reason)}</div>
    </div>`;
}

/* ---------------------------------------------------------- interaction */

function wireDetail(p) {
  $$('#detail [data-act]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const act = btn.dataset.act;

      if (act === 'show-suppressed') {
        btn.textContent = 'Not implemented — engine required';
        btn.disabled = true;
        return;
      }

      const reason = ($('#reason')?.value || '').trim();
      if (!reason) {
        const t = $('#reason');
        t.focus();
        t.style.borderColor = 'var(--major)';
        setTimeout(() => (t.style.borderColor = ''), 1400);
        return;
      }

      // Local only. POST /v1/proposals/{id}/decision replaces this.
      p.status = 'decided';
      p.decision = {
        decision: act === 'modify' ? 'approve_with_modification' : act,
        clinician_id: 'clin_7742',
        clinician_name: 'Dr. A. Meddad',
        reason,
        decided_at: new Date().toISOString(),
        finding_responses: p.findings.map((f) => ({ finding_id: f.id, acted_on: act !== 'approve' })),
      };

      renderStats();
      renderQueue();
      renderDetail();
    });
  });
}

$$('.filter').forEach((b) => b.addEventListener('click', () => {
  $$('.filter').forEach((x) => x.classList.remove('is-active'));
  b.classList.add('is-active');
  state.filter = b.dataset.filter;
  renderQueue();
}));

load();
