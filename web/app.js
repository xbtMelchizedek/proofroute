const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sci = (s) => (s == null ? '—' : Number(s).toExponential(2));
const b = await (await fetch('data/board.json')).json();
document.getElementById('label').textContent = b.label;
const rows = b.rows.slice().sort((x, y) => y.passes - x.passes || Number(x.server_cpu_s_per_pass ?? 1e9) - Number(y.server_cpu_s_per_pass ?? 1e9));
const att = rows.reduce((a, r) => a + r.attempts, 0), pas = rows.reduce((a, r) => a + r.passes, 0);
document.getElementById('metrics').innerHTML = [['jobs', att], ['passing fixes', pas], ['models', rows.length], ['receipts verified', `${att} / ${att + b.runs_rejected}`]]
  .map(([k, v]) => `<div class="metric"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join('');
const pay = (r) => r.buyer_cost_per_pass == null ? '—' : `${esc(r.buyer_cost_per_pass)} <span class="badge" title="${esc(r.asset)}: ledger credits, not money">${esc(r.asset)}</span>`;
document.querySelector('#board tbody').innerHTML = rows.map((r) => `<tr>
  <td>${esc(r.model)}</td><td>${esc(r.venue)}</td><td class="num">${r.passes}</td><td class="num">${esc(r.pass_rate)}</td>
  <td class="num">${pay(r)}</td><td class="num">${esc(r.server_cpu_s_per_pass ?? '—')}</td><td class="num">${esc(r.wall_s_per_pass ?? '—')}</td>
  <td class="num">${sci(r.flops_per_pass_est)}</td><td class="num">${(r.median_latency_ms / 1000).toFixed(1)} s</td></tr>`).join('');
document.querySelector('#pending tbody').innerHTML = (b.pending ?? []).map((p) => `<tr><td>${esc(p.venue)}</td><td>${esc(p.status)}</td></tr>`).join('') || '<tr><td colspan="2" class="muted">None.</td></tr>';
document.querySelector('#receipts tbody').innerHTML = rows.flatMap((r) => r.receipts.map((x) => `<tr><td>${esc(x.task)}</td><td>${esc(r.model)}</td>
  <td><span class="badge ${x.pass ? 'success' : 'danger'}">${x.pass ? 'pass' : 'fail'}</span></td><td>${esc(x.reason)}</td>
  <td><code title="${esc(x.receipt)}">${esc(x.receipt.slice(0, 12))}…</code></td><td><code title="${esc(x.meter)}">${esc(x.meter.slice(0, 12))}…</code></td></tr>`)).join('');
