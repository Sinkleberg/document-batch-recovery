'use strict';

const { summary, bridge, counts, batches, proof, case: example, rows } = window.batchReport;
const number = new Intl.NumberFormat('en-US');
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const get = id => document.getElementById(id);
const set = (id, value) => { get(id).textContent = String(value); };
const money = cents => currency.format(cents / 100);

set('title-count', number.format(summary.pages));
set('exact', number.format(summary.exact_clears) + '/' + number.format(summary.eligible));
set('blocked', number.format(summary.blocked_exceptions) + '/' + number.format(summary.planted_exceptions));
set('false', summary.false_clears);
set('delta', money(bridge.eligible_held_cents));
set('checkpoint', number.format(proof.committed));
set('resume', number.format(proof.processed));
set('replay', number.format(proof.no_op));
set('case-ref', 'Reference ' + example.reference);
set('case-expected', 'Register total ' + money(example.expected_cents) + '. Compare both source pages before releasing either record.');
set('run-scope', batches + ' scanned PDFs · ' + Math.round(proof.seconds) + ' s for the interruption and verification trial');
set('clear-variance', money(bridge.clear_variance_cents) + ' difference on cleared pages. ' + bridge.eligible_held_pages + ' eligible pages held.');
set('input-guard', proof.changed_input_rejected ? 'Changed input rejected. Original export preserved.' : 'Input protection failed.');

for (const source of example.paired) {
  const figure = document.createElement('figure');
  const label = document.createElement('span');
  label.className = 'file-label';
  label.textContent = source.file + ' · p.' + source.page;
  const excerpt = document.createElement('div');
  excerpt.className = 'excerpt';
  const image = document.createElement('img');
  image.src = 'evidence/' + source.image;
  image.alt = 'Printed total on ' + source.file + ', page ' + source.page + ': ' + money(source.cents);
  const marker = document.createElement('span');
  marker.setAttribute('aria-hidden', 'true');
  const [left, top, width, height] = source.marker;
  Object.assign(marker.style, { left: left + '%', top: top + '%', width: width + '%', height: height + '%' });
  const caption = document.createElement('figcaption');
  caption.textContent = 'Printed ' + money(source.cents);
  excerpt.append(image, marker);
  figure.append(label, excerpt, caption);
  get('source-pair').append(figure);
}
const excluded = rows.filter(row => row.disposition !== 'CLEAR');

function draw(filter) {
  const visible = excluded.filter(row => filter === 'all' || filter === row.disposition);
  const cards = visible.map(row => {
    const card = document.createElement('article');
    card.dataset.status = row.disposition;
    const badge = document.createElement('strong');
    badge.textContent = row.disposition === 'HOLD' ? 'Hold for review' : 'Duplicate excluded';
    const key = document.createElement('p');
    key.textContent = row.ref ? 'Ref ' + row.ref : 'Reference unreadable';
    const source = document.createElement('small');
    source.textContent = row.file + ' · p.' + row.page;
    key.append(source);
    const reason = document.createElement('p');
    reason.textContent = row.reason;
    if (row.linked_source) {
      const linked = document.createElement('small');
      linked.textContent = 'Related ' + row.linked_source[0] + ' · p.' + row.linked_source[1];
      reason.append(linked);
    }
    card.append(badge, key, reason);
    return card;
  });
  get('queue-items').replaceChildren(...cards);
  set('queue-status', number.format(visible.length) + ' displayed · ' + counts.HOLD + ' held · ' + counts.DUPLICATE + ' exact duplicates excluded');
}
get('filter').addEventListener('change', event => draw(event.target.value));
for (const view of ['overview', 'queue']) {
  get('show-' + view).addEventListener('click', () => {
    for (const id of ['overview', 'queue']) {
      get(id).hidden = id !== view;
      get('show-' + id).setAttribute('aria-pressed', String(id === view));
    }
  });
}
draw('all');
