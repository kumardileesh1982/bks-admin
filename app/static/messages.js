/* Messages: due reminders, what was sent, problems from the app, and the settings. Also the send buttons after a payment. */
import { api, bd, can, esc, shell } from './app.js';
import { $, D, field, post, press, put, steps, sure, table, tabs, val, words } from './ui.js';

const phone = () => /Android|iPhone|iPad/i.test(navigator.userAgent);
/* On a computer WhatsApp Web opens; on a phone the WhatsApp app opens. */
const waLink = url => (phone() ? url : url.replace(/^https:\/\/wa\.me\/(\d+)\?text=/, 'https://web.whatsapp.com/send?phone=$1&text='));
const NAME = {email: 'Email', whatsapp: 'WhatsApp', sms: 'SMS'};

/* Buttons for one message. path: where to send, to: the known email and mobile. */
async function channelButtons(el, path, to) {
  const on = await api('/messages/channels').catch(() => null);
  if (!on || !el.isConnected) return;
  const list = Object.keys(NAME).filter(c => on[c]);
  if (!list.length) { el.innerHTML = '<p class="mu">Email, WhatsApp and SMS are switched off or not set up.</p>'; return; }
  el.innerHTML = `${list.map(c => `<div class="tabs" style="margin-top:10px"><input data-to="${c}" type="${c === 'email' ? 'email' : 'tel'}" aria-label="${NAME[c]} address" placeholder="${c === 'email' ? 'Email address' : 'Mobile with country code'}" value="${esc((c === 'email' ? to.email : to.mobile) || '')}" style="flex:1;min-width:170px"><button class="btn s" data-ch="${c}" style="min-width:150px">${c === 'whatsapp' ? 'Open WhatsApp' : 'Send ' + NAME[c]}</button></div>`).join('')}<div class="cx"></div>`;
  el.querySelectorAll('[data-ch]').forEach(b => { b.onclick = () => {
    const c = b.dataset.ch, w = c === 'whatsapp' ? window.open('', '_blank') : null;  // opened by the press itself, so the browser allows it
    press(b, el.querySelector('.cx'), async () => {
      try {
        const r = await post(path, {channel: c, to: el.querySelector(`[data-to="${c}"]`).value.trim() || null});
        if (r.open) { if (w) w.location = waLink(r.open); else location.href = waLink(r.open); }
        el.querySelector('.cx').innerHTML = `<div class="msg ok">${r.open ? 'WhatsApp is open with the text ready. Press send there.' : `${c === 'email' ? 'Email is on its way to' : 'Sent to'} ${esc(r.sent)}`}</div>`;
      } catch (e) { if (w) w.close(); throw e; }
    });
  }; });
}
export async function sendBox(el, no, to = {}) {
  el.innerHTML = `<h2 style="margin-top:20px">Send the receipt</h2>${to.emailed ? `<div class="msg ok">Emailed to ${esc(to.emailed)} by itself.</div>` : ''}<div class="bt"></div>`;
  await channelButtons(el.querySelector('.bt'), `/receipts/${encodeURIComponent(no)}/send`, to);
}
export async function remindBox(number, box) {
  const m = await api('/members/' + encodeURIComponent(number));
  if (!Number(m.total_due) || m.status !== 'active') return;
  box.insertAdjacentHTML('beforeend', `<section class="card" style="margin-top:12px"><h2>Send a due reminder</h2><div class="mu">${bd(m.total_due)} is due now.</div><div id="rmb"></div></section>`);
  await channelButtons(box.querySelector('#rmb'), `/members/${encodeURIComponent(number)}/remind`, m);
}

export async function messagesView(tab) {
  const list = [...(can('messages.send') ? [['reminders', 'Reminders'], ['sent', 'Messages']] : []), ...(can('problems.answer') ? [['problems', 'Problems from members']] : []), ...(can('users.manage') ? [['settings', 'All messages: on, off and text']] : [])];
  if (!list.some(x => x[0] === tab)) tab = list[0][0];
  shell(`<div class="lib"><h1>Messages and reminders</h1>${tabs('messages', list, tab)}<div id="v">Loading...</div></div>`);
  await ({reminders, sent, problems, settings})[tab]();
}

/* ---------- due reminders ---------- */
let months = 1;
async function reminders() {
  const r = await api('/messages?months=' + months), S = r.settings, paused = !!S.msg_pause;
  if (!$('v')) return;
  $('v').innerHTML = `${steps('How it works', ['Choose who should get a reminder, then press <b>Start reminders</b>.', `The system sends at most <b>${r.limit} emails a day</b>. The rest go by themselves on the following days.`, 'If a member pays before the turn comes, the reminder is not sent.', 'WhatsApp reminders are sent one by one from the member\'s page. They are never sent in bulk, so the BKS number stays safe.'])}
    ${r.email_ready ? '' : '<div class="msg wa">Email is not set up yet. The admin must add SMTP_USER and SMTP_PASSWORD in Render. Nothing can be emailed until then.</div>'}
    ${r.error ? `<div class="msg er">The last sending stopped: ${esc(r.error)}. It tries again every 15 minutes.</div>` : ''}
    <div class="two"><section class="card"><h2>Email reminders</h2>
      ${field('mm', 'Remind members who owe at least', `<select id="mm">${[1, 2, 3, 6, 12].map(n => `<option value="${n}" ${n === months ? 'selected' : ''}>${n} month${n > 1 ? 's' : ''}</option>`).join('')}</select>`)}
      <div style="margin-top:14px"><div class="row"><span>Ready to remind</span><b style="font-size:24px">${r.ready}</b></div>
      <div class="row"><span>Already reminded in the last ${S.msg_gap} days</span><b>${r.recent}</b></div><div class="row"><span>No correct email address</span><b>${r.no_email_count}</b></div></div>
      <div id="me"></div><div class="lbar" style="margin:16px 0 0"><button class="p" id="mg" ${r.ready && r.email_ready && S.msg_due_on ? '' : 'disabled'}>Start reminders</button></div></section>
    <section class="card"><h2>Sending</h2><div class="row"><span>Emails sent today</span><b>${r.sent_today} of ${r.limit}</b></div><div class="row"><span>Reminders waiting</span><b>${r.waiting}</b></div>
      ${paused ? '<div class="msg wa">Paused. Nothing is sent until you press Continue.</div>' : ''}
      ${r.waiting ? `<div class="lbar" style="margin:16px 0 0"><button id="mp">${paused ? 'Continue' : 'Pause'}</button><button class="x" id="ms">Stop and clear the waiting list</button></div>` : ''}
      ${r.plan.length ? `<h2 style="margin-top:20px">Plan${r.ready ? ', with the ones ready now' : ''}</h2>${r.plan.slice(0, 8).map((p, i) => `<div class="row"><span>Day ${i + 1}, ${D(p.day)}</span><b>${p.count}</b></div>`).join('')}${r.plan.length > 8 ? `<p class="mu">and ${r.plan.length - 8} more days</p>` : ''}` : ''}
      <p class="mu">${S.msg_auto ? `Automatic: starts by itself on day ${S.msg_auto_day} of every month.` : 'Automatic reminders are off. The admin can switch them on on the last tab.'}</p></section></div>
    <section class="card"><h2>Profile update reminders</h2><p class="mu">An email to members whose details are not complete, with the list of what is missing.</p><div class="row"><span>Members to ask</span><b style="font-size:24px">${r.profile}</b></div><div class="row"><span>Waiting to be sent</span><b>${r.profile_waiting}</b></div><div id="pe_"></div><button class="p" id="pg_" ${r.profile && r.email_ready && S.msg_profile_on ? '' : 'disabled'}>Send profile reminders</button></section>
    ${r.no_email.length ? `<section class="card"><h2>Members with dues and no email</h2><p class="mu">Open the member to send by WhatsApp, or to add the email.${r.no_email_count > r.no_email.length ? ` Showing ${r.no_email.length} of ${r.no_email_count}.` : ''}</p>${table(['Member', 'Mobile', 'Due', ''], r.no_email.map(x => [`<b>${esc(x.name)}</b><div class="mu">${esc(x.number)}</div>`, esc(x.mobile || '-'), bd(x.due), `<a class="btn s" href="#/member/${encodeURIComponent(x.number)}">Open</a>`]))}</section>` : ''}`;
  $('mm').onchange = e => { months = Number(e.target.value); reminders(); };
  sure($('mg'), `Press again to email ${r.ready} members`, () => press($('mg'), 'me', async () => { await post('/messages/reminders', {months}); await reminders(); }));
  sure($('pg_'), `Press again to email ${r.profile} members`, () => press($('pg_'), 'pe_', async () => { await post('/messages/profile'); await reminders(); }));
  if ($('mp')) $('mp').onclick = () => press($('mp'), 'me', async () => { await post('/messages/reminders/' + (paused ? 'continue' : 'pause')); await reminders(); });
  if ($('ms')) sure($('ms'), 'Press again to stop', () => press($('ms'), 'me', async () => { await post('/messages/reminders/stop'); await reminders(); }));
}

/* ---------- log ---------- */
const STATE = {queued: ['Waiting', 'wa'], sent: ['Sent', 'ok'], failed: ['Failed', 'er'], skipped: ['Not needed', 'wa'], stopped: ['Stopped', 'er']};
const KIND = {due: 'Due reminder', due_one: 'Due reminder', profile: 'Profile reminder', receipt: 'Receipt', welcome: 'Welcome', code: 'Login code', library: 'Library receipt', test: 'Test'};
async function sent() {
  $('v').innerHTML = `<section class="card"><div class="fil">${field('ls', 'Status', `<select id="ls"><option value="">All</option>${Object.entries(STATE).map(([k, v]) => `<option value="${k}">${v[0]}</option>`).join('')}</select>`)}</div><div id="ll"></div></section>`;
  const load = async () => {
    const rows = await api('/messages/log?status=' + $('ls').value);
    if ($('ll')) $('ll').innerHTML = table(['Date', 'Message', 'To', 'By', 'Status'], rows.map(x => [D(x.sent || x.created), `${KIND[x.kind] || esc(x.kind)}<div class="mu">${NAME[x.channel]}</div>`, `${x.name ? `<b>${esc(x.name)}</b> ` : ''}<div class="mu" style="overflow-wrap:anywhere">${esc(x.to)}</div>`, esc(x.by), `<span class="tag ${STATE[x.status][1]}">${x.channel === 'whatsapp' ? 'Opened' : STATE[x.status][0]}</span>${x.note ? `<div class="mu">${esc(x.note)}</div>` : ''}`]), 'No messages yet.') + (rows.length === 200 ? '<p class="mu">Showing the last 200.</p>' : '');
  };
  $('ls').onchange = load;
  await load();
}

/* ---------- problems ---------- */
async function problems(done = false) {
  const rows = await api('/problems?done=' + done);
  $('v').innerHTML = `<div class="lbar"><button class="${done ? '' : 'p'}" id="p0">Waiting</button><button class="${done ? 'p' : ''}" id="p1">Answered</button></div>${rows.map(p => `<section class="card"><h2>${can('members.view') ? `<a href="#/member/${encodeURIComponent(p.number)}">${esc(p.name)}</a>` : esc(p.name)} <span class="mu">${esc(p.number)} · ${D(p.day)}${p.mobile ? ' · ' + esc(p.mobile) : ''}</span></h2><p style="white-space:pre-line">${esc(p.text)}</p>
      ${p.shown ? `<p class="mu">The app was showing: ${Object.entries(p.shown).map(([k, v]) => `${esc(words(k))} ${bd(v)}`).join(', ')}</p>` : ''}${p.answer ? `<div class="msg ok">${esc(p.answer)} <span class="mu">(${esc(p.answered_by)})</span></div>` : `<div class="lbar" style="margin:0"><input data-a="${p.id}" aria-label="Answer" placeholder="Answer, shown to the member in the app" style="flex:1;min-width:220px"><button class="p" data-ok="${p.id}">Send answer</button></div><div id="pe${p.id}"></div>`}</section>`).join('') || '<section class="card"><p class="mu">Nothing here.</p></section>'}`;
  $('p0').onclick = () => problems(false); $('p1').onclick = () => problems(true);
  document.querySelectorAll('[data-ok]').forEach(b => { b.onclick = () => press(b, 'pe' + b.dataset.ok, async () => { await post('/problems/' + b.dataset.ok, {answer: document.querySelector(`[data-a="${b.dataset.ok}"]`).value.trim()}); await problems(false); }); });
}

/* ---------- settings ---------- */
const HELP = {due: '[name], [number], [details], [amount], [paid up to]', receipt: '[name], [number], [amount], [receipt], [link]', welcome: '[name], [number], [link]', issue: '[name], [number], [receipt], [date], [books]', return: '[name], [number], [receipt], [date], [books], [left]', code: '[name], [code]', profile: '[name], [number], [missing]'};
/* Each message: when it goes, its switch, and its other settings. */
const PAGE = [['due', 'msg_due_on', 'Members with dues. Started by hand on the first tab, or by itself every month.', ['msg_auto', 'msg_auto_day', 'msg_auto_months', 'msg_gap']], ['receipt', 'msg_receipt_auto', 'Right after a payment, when the payer has an email.', []], ['issue', 'msg_issue_on', 'When books are issued, if "Email receipt" is ticked at the library desk.', []], ['return', 'msg_return_on', 'When books are returned, if "Email receipt" is ticked at the library desk.', []],
  ['code', 'msg_code_on', 'When a member signs in to the app. If this is off, members can sign in only with a code from the office.', []], ['profile', 'msg_profile_on', 'Members whose details are not complete. Started by hand on the first tab, or by itself every month.', ['msg_profile_auto', 'msg_profile_day', 'msg_profile_gap']], ['welcome', 'msg_welcome_auto', 'When a new member is added.', []]];
async function settings() {
  const r = await api('/messages/settings'), S = Object.fromEntries(r.settings.map(x => [x.key, x])), X = Object.fromEntries(r.texts.map(x => [x.key, x]));
  const input = k => (S[k].high === 1 ? `<label class="opt" style="border:0"><input type="checkbox" data-s="${k}" ${S[k].value ? 'checked' : ''}>${esc(S[k].label)}</label>` : field('s_' + k, esc(S[k].label), `<input id="s_${k}" data-s="${k}" type="number" min="${S[k].low}" max="${S[k].high}" value="${S[k].value}">`));
  const group = keys => `${keys.filter(k => S[k].high === 1).map(input).join('')}<div class="fil" style="margin:8px 0 0">${keys.filter(k => S[k].high !== 1).map(input).join('')}</div>`;
  $('v').innerHTML = `<section class="card"><h2>Channels</h2>${group(['msg_email_on', 'msg_whatsapp_on', 'msg_sms_on', 'msg_email_limit', 'msg_whatsapp_limit'])}
      <p class="mu">Email uses the BKS mail account set in Render. SMS works after you choose a provider and add its address as SMS_URL in Render.</p><div id="se_ch"></div><button class="p" data-save="ch">Save channels</button></section>
    <p class="mu">Every message is below. Switch it on or off, and press Edit text to change the words. Words in square brackets are filled in for each member.</p>
    ${PAGE.map(([k, on, when, more]) => `<section class="card" data-t="${k}"><div class="lbar" style="margin:0"><div style="flex:1;min-width:220px"><h2 style="margin:0">${esc(X[k].label)}</h2><p class="mu" style="margin:4px 0 0">${when}</p></div><label style="font-weight:600"><input type="checkbox" data-s="${on}" ${S[on].value ? 'checked' : ''}>On</label></div>${more.length ? `<div style="margin-top:10px">${group(more)}<button data-save="${k}" style="margin-top:12px">Save</button></div>` : ''}<div id="se_${k}"></div>
      <details style="margin-top:12px"><summary class="lnk">Edit text</summary><div style="margin-top:12px">${field('sj_' + k, 'Subject', `<input id="sj_${k}" value="${esc(X[k].subject)}">`)}<div style="margin-top:12px">${field('tx_' + k, `Text. You can use: ${HELP[k]}`, `<textarea id="tx_${k}" rows="9" maxlength="2500">${esc(X[k].body)}</textarea>`)}</div>
      <div class="lbar" style="margin:14px 0 0"><button class="p sv">Save text</button><input type="email" id="to_${k}" aria-label="Email for the test" placeholder="Your email, for a test" style="flex:1;max-width:280px"><button class="ts">Send a test</button></div><div id="te_${k}"></div></div></details></section>`).join('')}`;
  const read = box => Object.fromEntries([...box.querySelectorAll('[data-s]')].map(i => [i.dataset.s, i.type === 'checkbox' ? Number(i.checked) : Math.round(Number(i.value))]));
  const store = async (box, k) => { await put('/messages/settings', read(box)); $('se_' + k).innerHTML = '<div class="msg ok" style="margin:10px 0 0">Saved.</div>'; };
  document.querySelectorAll('[data-save]').forEach(b => { b.onclick = () => press(b, 'se_' + b.dataset.save, () => store(b.closest('section'), b.dataset.save)); });
  document.querySelectorAll('[data-t]').forEach(box => {
    const k = box.dataset.t, out = 'te_' + k, save = () => put('/messages/texts/' + k, {subject: val('sj_' + k), body: val('tx_' + k)}), on = box.querySelector('[data-s]');
    on.onchange = () => press(on, 'se_' + k, () => store(box, k));  // the switch works at once
    box.querySelector('.sv').onclick = e => press(e.target, out, async () => { await save(); $(out).innerHTML = '<div class="msg ok">Saved.</div>'; });
    box.querySelector('.ts').onclick = e => press(e.target, out, async () => { await save(); await post('/messages/test', {key: k, to: val('to_' + k)}); $(out).innerHTML = '<div class="msg ok">Saved, and a test with sample details is on its way.</div>'; });
  });
}
