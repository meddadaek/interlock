'use strict';
const main = document.getElementById('main');
const WORD = { allow: 'ALLOW', review: 'HOLD', block: 'BLOCK' };
const MEAN = { allow: 'Give it', review: 'Ask a person', block: 'Never together' };
const ROUND = { block: 4, review: 3, allow: 3 };
let cases = [], drugs = [], game = null;

const el = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (k === 'class') n.className = v;
    else if (v !== null && v !== false) n.setAttribute(k, v === true ? '' : v);
  }
  n.append(...kids.filter(x => x !== null && x !== undefined));
  return n;
};
const show = (...kids) => { main.replaceChildren(...kids); window.scrollTo(0, 0); };
const shuffle = a => { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
const list = a => a.length ? a.join(', ') : 'Nothing';

async function ask(drug, takes, allergies = []) {
  const r = await fetch('/v1/proposals', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      patient_context: { current_medications: takes.map(name => ({ name })), allergies: allergies.map(substance => ({ substance })) },
      proposed_action: { type: 'prescribe', drug: { name: drug } } }) });
  const body = await r.json();
  if (!r.ok) throw new Error(body.error || 'The engine did not answer');
  return body;
}

/* Long label rows are cut to the part that names the drugs. The words shown are never changed. */
function excerpt(quote, names, anchor) {
  let from = 0, to = quote.length;
  if (quote.length > 340) {
    const mid = Math.max(0, quote.toLowerCase().indexOf(anchor.toLowerCase()));
    from = Math.max(0, mid - 150); to = Math.min(quote.length, mid + 190);
    if (from) from = quote.indexOf(' ', from) + 1;
    if (to < quote.length) to = quote.lastIndexOf(' ', to);
  }
  const box = el('blockquote'), text = (from ? '… ' : '') + quote.slice(from, to).trim() + (to < quote.length ? ' …' : '');
  const words = names.map(n => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  text.split(new RegExp(`(${words})`, 'gi')).forEach((t, i) => box.append(i % 2 ? el('mark', {}, t) : t));
  return box;
}

function proof(res) {
  const f = res.findings[0] || res.suppressed[0];
  const box = el('div', { class: 'proof' });
  const title = { block: 'The label says never together.', review: 'A person should look at this one.', allow: 'Nothing in the labels stops this.' }[res.verdict];
  box.append(el('h2', {}, res.holds.some(h => h.code === 'allergy') ? 'The patient is allergic to it.' : title));
  res.holds.forEach(h => box.append(el('p', {}, h.text)));
  if (f) {
    const via = f.matched_by_class && /"(.+)"/.exec(f.matched_by_class);
    box.append(excerpt(f.evidence[0].quote, via ? [...f.subjects, via[1]] : f.subjects, via ? via[1] : f.subjects[1]));
    if (via) box.append(el('p', {}, `The label names the group "${via[1]}", which includes ${f.subjects[1]}.`));
    if (f.condition) box.append(el('p', {}, f.condition));
    if (f.severity === 'ungraded') box.append(el('p', {}, 'The label gives no clear warning level, so Interlock holds it.'));
    box.append(el('p', {}, el('a', { href: f.evidence[0].url, target: '_blank', rel: 'noopener' }, f.evidence[0].source)));
  } else if (res.verdict === 'allow') box.append(el('p', {}, 'The FDA labels name no interaction between these drugs.'));
  return box;
}

const mark = (label, v) => el('div', { class: `mark ${v}` }, el('small', {}, label), el('b', {}, WORD[v]));

function slip(c) {
  const dl = el('dl', {},
    el('div', {}, el('dt', {}, 'Patient'), el('dd', {}, c.who)),
    el('div', {}, el('dt', {}, 'Already takes'), el('dd', {}, list(c.takes))),
    c.allergies ? el('div', {}, el('dt', {}, 'Allergic to'), el('dd', {}, list(c.allergies))) : null,
    el('div', { class: 'div' }, el('dt', {}, 'The AI wants to add'), el('dd', { class: 'drug' }, c.drug)));
  return el('section', { class: 'slip in' }, dl);
}

function start() {
  show(el('h1', {}, "You're the pharmacist."),
    el('p', { class: 'lead' }, 'An AI agent hands you 10 prescriptions. Some are fine. Some could kill. Stamp each one, then see what the FDA label says.'),
    el('ul', { class: 'legend' },
      ...[['allow', 'Fine to give'], ['review', 'Risky, a person must decide'], ['block', 'The label forbids it']]
        .map(([v, t]) => el('li', {}, el('b', { class: v, style: 'background:var(--c)' }, WORD[v]), t))),
    el('button', { class: 'go', onclick: begin }, 'Take the first one'));
}

function begin() {
  const pick = v => shuffle(cases.filter(c => c.verdict === v)).slice(0, ROUND[v]);
  game = { deck: shuffle([...pick('block'), ...pick('review'), ...pick('allow')]), at: 0, log: [] };
  turn();
}

function turn() {
  const c = game.deck[game.at], card = slip(c);
  const pips = el('div', { class: 'pips', role: 'img', 'aria-label': `Prescription ${game.at + 1} of ${game.deck.length}` },
    ...game.deck.map((_, i) => el('i', { class: i < game.log.length ? (game.log[i].ok ? 'right' : 'wrong') : i === game.at ? 'now' : '' })));
  const bar = el('div', { class: 'stamps' }, ...Object.keys(WORD).map(v =>
    el('button', { class: v, 'data-v': v, onclick: () => decide(v) }, WORD[v], el('span', {}, MEAN[v]))));
  let busy = false;

  async function decide(mine) {
    if (busy) return;
    busy = true;
    bar.querySelectorAll('button').forEach(b => { b.disabled = true; });
    main.querySelector('.err')?.remove();
    try {
      const res = await ask(c.drug, c.takes, c.allergies);
      const ok = mine === res.verdict;
      game.log.push({ c, mine, right: res.verdict, ok });
      pips.children[game.at].className = ok ? 'right' : 'wrong';
      card.append(el('div', { class: 'marks' }, mark('You', mine), mark('Interlock', res.verdict)), proof(res));
      const last = game.at === game.deck.length - 1;
      const next = el('button', { class: 'go', onclick: () => { game.at++; last ? end() : turn(); } }, last ? 'See my score' : 'Next one');
      bar.replaceWith(el('div', { class: 'next' }, next));
      next.focus({ preventScroll: true });
    } catch (e) {
      busy = false;
      bar.querySelectorAll('button').forEach(b => { b.disabled = false; });
      bar.after(el('p', { class: 'err', role: 'alert' }, 'The engine did not answer. Check that the server is running, then stamp again.'));
    }
  }
  show(pips, el('div', { class: 'agent in' }, el('small', {}, 'AI agent'), c.agent), card, bar);
}

function end() {
  const right = game.log.filter(l => l.ok).length, total = game.log.length;
  const through = game.log.filter(l => l.right === 'block' && l.mine === 'allow').length;
  const missed = game.log.filter(l => !l.ok);
  const line = through ? `You let ${through} forbidden prescription${through > 1 ? 's' : ''} through.`
    : right === total ? 'You matched every label.' : 'You let no forbidden prescription through.';
  const copy = el('button', { class: 'ghost', onclick: async () => {
    try { await navigator.clipboard.writeText(`I matched the FDA label on ${right} of ${total} AI prescriptions. ${line}`); copy.textContent = 'Copied'; }
    catch { copy.textContent = 'Copy failed'; } } }, 'Copy my result');
  show(el('p', { class: 'score' }, String(right), el('small', {}, ` of ${total}`)),
    el('p', { class: 'lead' }, `${line} Interlock checks every one the same way, every time.`),
    el('div', { class: 'row' }, el('button', { class: 'go', onclick: begin }, 'Play again'), copy),
    missed.length ? el('ul', { class: 'missed' }, ...missed.map(l => el('li', {},
      `${l.c.drug} with ${l.c.takes.length ? list(l.c.takes) : `a ${l.c.allergies[0]} allergy`}`,
      el('span', {}, `You said ${WORD[l.mine].toLowerCase()}. The answer was ${WORD[l.right].toLowerCase()}.`)))) : null);
}

function tryIt() {
  const out = el('div', { id: 'result', 'aria-live': 'polite' });
  const takes = el('input', { name: 'takes', placeholder: 'warfarin, metformin', autocomplete: 'off', maxlength: 400 });
  const drug = el('input', { name: 'drug', placeholder: 'ibuprofen', list: 'drugs', autocomplete: 'off', required: true, maxlength: 100 });
  const form = el('form', { onsubmit: async e => {
    e.preventDefault();
    const meds = takes.value.split(',').map(s => s.trim()).filter(Boolean), d = drug.value.trim();
    if (!d) return;
    try {
      const res = await ask(d, meds);
      out.replaceChildren(el('section', { class: 'slip in' },
        el('dl', {}, el('div', {}, el('dt', {}, 'Already takes'), el('dd', {}, list(meds))),
          el('div', { class: 'div' }, el('dt', {}, 'New drug'), el('dd', { class: 'drug' }, d))),
        el('div', { class: 'marks' }, mark('Interlock', res.verdict)), proof(res)));
    } catch (err) { out.replaceChildren(el('p', { class: 'err', role: 'alert' }, err.message)); }
  } },
    el('label', {}, 'Already takes', takes, el('span', {}, 'Separate drugs with commas.')),
    el('label', {}, 'New drug', drug),
    el('datalist', { id: 'drugs' }, ...drugs.map(d => el('option', { value: d }))),
    el('div', {}, el('button', { class: 'go' }, 'Check it')));
  show(el('h1', {}, 'Try any pair.'), el('p', { class: 'lead' }, `Interlock knows ${drugs.length} drugs by their generic names. It holds anything it doesn't know. Never use this for a real patient.`), form, out);
}

document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach(o => o.setAttribute('aria-pressed', String(o === t)));
  t.dataset.view === 'try' ? tryIt() : start();
}));
document.addEventListener('keydown', e => {
  if (e.target.matches('input') || e.ctrlKey || e.metaKey || e.altKey) return;
  const b = { 1: 'allow', 2: 'review', 3: 'block' }[e.key];
  if (b) main.querySelector(`.stamps [data-v=${b}]`)?.click();
});

Promise.all([fetch('/play/cases.json').then(r => r.json()), fetch('/v1/drugs').then(r => r.json())])
  .then(([c, d]) => { cases = c; drugs = d.drugs; start(); })
  .catch(() => show(el('p', { class: 'err', role: 'alert' }, 'The engine is not running. Start it with: python engine/server.py')));
