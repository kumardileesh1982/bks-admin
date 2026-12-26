/* What waits for another person: new members, payment vouchers and waive offs. */
import { api, can, counted, esc, route, shell, showError } from './app.js';
import { BD, D, options, post, press } from './ui.js';

const TAG = {pending: ['Waiting for approval', 'wa'], approved: ['Approved', 'ok'], refused: ['Refused', 'er']};
export const approvalTag = a => a ? `<span class="tag ${TAG[a.status][1]}">${TAG[a.status][0]}</span><div class="mu">${a.status === 'pending' ? (a.asked ? 'From ' + esc(a.asked) : '') : `${esc(a.decided_by)}, ${D(a.decided_on)}${a.note ? '<br>' + esc(a.note) : ''}`}</div>` : '';

/* The choice of the approver in a form. Empty when no approval is needed. */
export async function approverField(kind, id) {
  const r = await api('/approvals/people?kind=' + kind);
  if (!r.needed) return '';
  if (!r.people.length) return '<div class="msg wa">Nobody else can approve this yet. The admin gives the permission in Staff logins.</div>';
  return `<div class="f" style="max-width:360px"><label for="${id}">Approval from</label><select id="${id}">${options(r.people.map(p => [p.username, p.name + (p.title ? ` (${p.title})` : '')]), null, 'Anyone who can approve')}</select></div>`;
}

/* Approve and Refuse buttons for one request. */
export function decideButtons(el, id, done, again = false) {
  el.innerHTML = '<div class="lbar" style="margin:12px 0 0"><button class="p yes">Approve</button><input class="note" maxlength="300" placeholder="Reason, if you refuse" aria-label="Reason" style="flex:1;min-width:180px;max-width:340px"><button class="x no">Refuse</button></div><div class="ax"></div>';
  const send = async (what, force = false) => {
    const b = el.querySelectorAll('button'), out = el.querySelector('.ax');
    b.forEach(x => { x.disabled = true; });
    try { await post(`/approvals/${id}/${what}`, {note: el.querySelector('.note').value.trim(), force}); await done(); }
    catch (e) { b.forEach(x => { x.disabled = false; }); showError(out, e); if (again && what === 'approve' && e.status === 409 && !force) { out.insertAdjacentHTML('beforeend', '<button class="yes2" style="margin-top:10px">I checked the bank. Approve anyway</button>'); out.querySelector('.yes2').onclick = () => send('approve', true); } }
  };
  el.querySelector('.yes').onclick = () => send('approve');
  el.querySelector('.no').onclick = () => { if (el.querySelector('.note').value.trim().length < 3) { showError(el.querySelector('.ax'), new Error('Write the reason first')); el.querySelector('.note').focus(); return; } send('refuse'); };
}

export const seesApprovals = () => ['members.requests', 'payments.approve', 'vouchers.approve', 'members.approve', 'vouchers.create', 'members.edit', 'waiver.approve', 'waiver.approve_large', 'waiver.request'].some(can);

/* What the member wrote about a new child or spouse. */
const asked = d => [d.date_of_birth && `Born ${D(d.date_of_birth)}`, d.in_bahrain ? `CPR ${d.cpr}` : 'Not in Bahrain', d.school && `School: ${d.school}`, d.working && `Works at ${d.company_name}`, d.mobile && `Mobile ${d.mobile}`, d.email, d.blood_group && `Blood group ${d.blood_group}`, d.interests].filter(Boolean).map(esc).join('<br>');

export async function approvalsView(status = 'pending') {
  if (!TAG[status]) status = 'pending';
  const mem = can('members.approve') || can('members.edit'), vou = can('vouchers.approve') || can('vouchers.create'), wai = ['waiver.approve', 'waiver.approve_large', 'waiver.request'].some(can);
  const pay = can('payments.approve');
  const req = can('members.requests');
  const [members, vouchers, waivers, payments, requests] = await Promise.all([mem ? api('/approvals?kind=member&status=' + status) : [], vou ? api('/approvals?kind=voucher&status=' + status) : [], wai ? api('/waivers?status=' + (status === 'refused' ? 'rejected' : status)) : [], pay ? api('/approvals?kind=payment&status=' + status) : [], req ? api('/approvals?kind=request&status=' + status) : []]);
  const foot = x => `<div class="mu">${x.by === 'member-app' ? 'Sent from the app' : `Entered by ${esc(x.by)}`} on ${D(x.on)}${x.asked ? `. Approval from ${esc(x.asked)}` : ''}${x.decided_by ? `. ${TAG[x.status][0]} by ${esc(x.decided_by)} on ${D(x.decided_on)}` : ''}${x.note ? `. ${esc(x.note)}` : ''}</div>`;
  const box = (x, head, body) => `<div class="apr"><div class="lbar" style="margin:0"><div style="flex:1;min-width:200px">${head}</div>${status === 'pending' && !x.can ? `<span class="tag wa">${x.mine ? 'Another person must approve' : 'Waiting'}</span>` : ''}</div>${body}${foot(x)}<div ${x.can ? `data-a="${x.id}"` : ''}></div></div>`;
  const list = (title, rows, one) => `<section class="card lib"><h2>${title} <span class="cnt">${rows.length}</span></h2>${rows.map(one).join('') || '<p class="mu">Nothing here.</p>'}</section>`;
  shell(`<div><h1>Approvals</h1><div class="mu">The person who enters something can never approve it.</div></div>
    <div class="tabs">${Object.entries(TAG).map(([k, [n]]) => `<a class="btn ${k === status ? 'p' : ''}" href="#/approvals/${k}">${k === 'pending' ? 'Waiting' : n}</a>`).join('')}</div>
    ${pay ? list('BenefitPay from the app', payments, x => box(x, `<b>${BD(x.amount)}</b> from <a href="#/member/${encodeURIComponent(x.number)}"><b>${esc(x.name)}</b></a> <span class="mu">${esc(x.number)}</span>${x.receipt ? ` <span class="tag ok">${esc(x.receipt)}</span>` : ''}`, `<div>${x.covers.map(c => `${esc(c.name)}: ${D(c.from)} to ${D(c.to)} (${c.months} month${c.months > 1 ? 's' : ''})`).join('<br>')}</div><div class="mu">${x.reference ? `Reference ${esc(x.reference)}. ` : ''}${x.mobile ? `Mobile ${esc(x.mobile)}. ` : ''}</div>${x.same_reference ? '<div class="msg wa">This reference number was also sent with another payment. Please check.</div>' : ''}${status === 'pending' ? '<div class="mu"><b>Look in the bank account first.</b> A screenshot can be changed.</div>' : ''}${x.picture ? `<div><button data-shot="${x.claim}" style="margin-top:8px">See the screenshot</button><div></div></div>` : '<div class="mu">The screenshot is no longer kept.</div>'}`)) : ''}
    ${req ? list('Requests from the app', requests, x => box(x, `<b>${x.what === 'photo' ? 'New photo' : x.data.relation === 'child' ? 'New child' : 'Spouse'}</b>: ${x.family_id ? `<a href="#/person/${x.family_id}"><b>${esc(x.person)}</b></a>` : `<b>${esc(x.person)}</b>`}${x.given && x.what === 'family' ? ` <span class="tag ok">${esc(x.given)}</span>` : ''}`, `<div>Member <a href="#/member/${encodeURIComponent(x.number)}">${esc(x.name)}</a> <span class="mu">${esc(x.number)}</span></div>${x.what === 'family' ? `<div class="mu">${asked(x.data)}</div>` : ''}${x.warn.map(w => `<div class="msg wa">${esc(w)}</div>`).join('')}${x.picture ? `<div><button data-pic="${x.request}" style="margin-top:8px">See the photo</button><div></div></div>` : ''}`)) : ''}
    ${mem ? list('New members', members, x => box(x, `<b><a href="#/member/${encodeURIComponent(x.number)}">${esc(x.name)}</a></b> <span class="mu">${esc(x.number)}</span>`, `<div>${[x.mobile, x.email, x.company].filter(Boolean).map(esc).join(' · ')}</div><div class="mu">${x.joined ? `Joins from ${D(x.joined)}. ` : ''}${x.proposed_by ? `Proposed by ${esc(x.proposed_by)}. ` : ''}${x.seconded_by ? `Seconded by ${esc(x.seconded_by)}. ` : ''}${x.fee ? `Joining fee ${BD(x.fee)} before VAT.` : ''}</div>`)) : ''}
    ${vou ? list('Payment vouchers', vouchers, x => box(x, `<b>${BD(x.amount)}</b> to <b>${esc(x.name)}</b> <span class="mu">${esc(x.number)}</span>`, `<div>${esc(x.about)}${x.cancelled ? ' <span class="tag er">Cancelled</span>' : ''} <a target="_blank" rel="noopener" href="${esc(x.link)}">See the voucher</a></div>${x.lines.length ? `<div class="mu">${x.lines.slice(0, 5).map(l => `${esc(l.about)}${l.bill ? `, bill ${esc(l.bill)}` : ''}, ${esc(l.amount)}`).join('<br>')}${x.lines.length > 5 ? `<br>and ${x.lines.length - 5} more` : ''}</div>` : ''}`)) : ''}
    ${wai ? `<section class="card lib"><h2>Waive offs <span class="cnt">${waivers.length}</span></h2><p class="mu">${waivers.filter(w => w.can).length ? `<b>${waivers.filter(w => w.can).length} for you to decide.</b> ` : ''}<a href="#/waivers/${status === 'refused' ? 'rejected' : status}">Open the waive offs</a></p></section>` : ''}`);
  document.querySelectorAll('[data-a]').forEach(el => decideButtons(el, el.dataset.a, () => { counted(); return approvalsView(status); }, payments.some(p => String(p.id) === el.dataset.a)));
  document.querySelectorAll('[data-pic]').forEach(b => { const out = b.nextElementSibling; b.onclick = () => press(b, out, async () => { const r = await api(`/member-requests/${b.dataset.pic}/pictures`), one = (src, t) => `<figure style="margin:0"><img class="shot" style="max-width:180px" alt="${t}" src="${src}"><figcaption class="mu">${t}</figcaption></figure>`; out.innerHTML = `<div style="display:flex;gap:14px;flex-wrap:wrap">${r.old ? one(r.old, 'Photo now') : ''}${one(r.new, 'New photo')}</div>`; b.hidden = true; }); });
  document.querySelectorAll('[data-shot]').forEach(b => { const out = b.nextElementSibling; b.onclick = () => press(b, out, async () => { const r = await api(`/online-pay/claims/${b.dataset.shot}/picture`); out.innerHTML = `<img class="shot" alt="Screenshot of the payment" src="${r.image}">`; b.hidden = true; }); });
}

/* On the page of a member who is not approved yet. */
export async function memberApproval(number, status, el) {
  const row = (await api('/approvals?kind=member&status=' + status).catch(() => [])).find(x => x.number === number);
  if (!el.isConnected) return;
  if (row?.can) return decideButtons(el, row.id, route);
  if (status === 'refused' && can('members.edit')) {
    el.innerHTML = `${row?.note ? `<p>Reason: <b>${esc(row.note)}</b></p>` : ''}<p class="mu">Correct the details, then send it again.</p>${await approverField('member', 'agn')}<button class="p" style="margin-top:12px">Send again for approval</button><div class="ax"></div>`;
    el.querySelector('button').onclick = async () => { try { await post(`/members/${encodeURIComponent(number)}/ask-again`, {approver: el.querySelector('#agn')?.value || null}); route(); } catch (e) { showError(el.querySelector('.ax'), e); } };
  } else if (row) el.innerHTML = `<p class="mu">Entered by ${esc(row.by)} on ${D(row.on)}.${row.asked ? ` Approval from ${esc(row.asked)}.` : ''}</p>`;
}
