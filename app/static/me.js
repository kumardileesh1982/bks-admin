const box = document.getElementById('m');
const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
const day = d => d.split('-').reverse().join('/');
const get = () => { try { return localStorage.getItem('me'); } catch (e) { return null; } };
const put = v => { try { v ? localStorage.setItem('me', v) : localStorage.removeItem('me'); } catch (e) { /* private mode */ } };
async function call(path, body, token) {
  const res = await fetch(path, {method: body ? 'POST' : 'GET', headers: {'Content-Type': 'application/json', ...(token && {Authorization: 'Bearer ' + token})}, body: body && JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong');
  return data;
}
function login(message = '') {
  box.innerHTML = `<section><input id="e" type="email" placeholder="Registered email" aria-label="Email"><button id="s">Send code</button>
    <input id="c" inputmode="numeric" placeholder="6-digit code" aria-label="Code"><button id="v">Sign in</button><p id="x">${esc(message)}</p></section>`;
  const val = id => document.getElementById(id).value.trim();
  const say = t => { document.getElementById('x').textContent = t; };
  document.getElementById('s').onclick = async () => { try { say((await call('/member-app/request', {email: val('e')})).message); } catch (e) { say(e.message); } };
  document.getElementById('v').onclick = async () => {
    try { const r = await call('/member-app/verify', {email: val('e'), code: val('c')}); put(r.token); show(r.token); } catch (e) { say(e.message); }
  };
}
async function show(token) {
  let r;
  try { r = await call('/member-app/me', null, token); } catch (e) { put(null); login(e.message); return; }
  box.innerHTML = `<section><b>${esc(r.name)}</b><div>Membership No ${esc(r.member_number)}</div><h2>Due now: BD ${r.total_due}</h2></section>
    <a class="btn" href="${esc(r.cards)}">My cards</a>
    <section>${r.subscriptions.map(x => `<p><b>${esc(x.name)}</b><br>Paid up to ${day(x.paid_up_to)} · Due BD ${x.due}</p>`).join('')}</section>
    <section><h3>Receipts</h3>${r.receipts.map(x => `<p><a href="${esc(x.url)}">${esc(x.no)}</a> · ${day(x.date)} · BD ${x.amount}</p>`).join('') || 'No receipts yet'}</section>
    <button id="o">Sign out</button>`;
  document.getElementById('o').onclick = () => { put(null); login(); };
}
if (get()) show(get()); else login();
