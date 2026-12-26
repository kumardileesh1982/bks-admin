/* The page that opens when a device joins the BKS Members Wi-Fi. The Wi-Fi hardware adds the address of the device (id). */
const box = document.getElementById('m'), $ = id => document.getElementById(id), H = new URLSearchParams(location.hash.slice(1));
const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
const keep = (k, v) => { try { if (v) sessionStorage.setItem(k, v); return sessionStorage.getItem(k) || ''; } catch (e) { return v || ''; } };
const mac = keep('bks-wifi-id', H.get('id')), ap = keep('bks-wifi-ap', H.get('ap')), given = H.get('c') || '';
history.replaceState(null, '', location.pathname);  // the code does not stay in the address
const UA = navigator.userAgent, device = /iPhone/.test(UA) ? 'iPhone' : /iPad/.test(UA) ? 'iPad' : /Android/.test(UA) ? (/Mobile/.test(UA) ? 'Android phone' : 'Android tablet') : /Windows/.test(UA) ? 'Windows computer' : /Mac OS/.test(UA) ? 'Mac' : 'Device';
async function call(path, body, token) {
  let res;
  try { res = await fetch(path, {method: body ? 'POST' : 'GET', headers: {'Content-Type': 'application/json', ...(token && {Authorization: 'Bearer ' + token})}, body: body && JSON.stringify(body)}); }
  catch (e) { throw new Error('No answer. Please try again.'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong. Please try again.');
  return data;
}
const connect = (more, token) => call('/wifi/portal/connect', {mac, place: ap || null, device: $('dv')?.value.trim() || device, ...more}, token).then(done);
function done(r) {
  const until = new Date(r.until * 1000).toLocaleTimeString('en-GB', {timeZone: 'Asia/Bahrain', hour: 'numeric', minute: '2-digit', hour12: true});
  box.innerHTML = `<div class="res yes" role="status"><b>Connected</b>${r.test ? 'Test only. This gives no real internet.' : 'You can use the internet now.'}</div><section class="box"><div class="row"><span>Time left today</span><b>${r.minutes == null ? 'No limit' : `${Math.floor(r.minutes / 60)} h ${r.minutes % 60} min`}</b></div><div class="row"><span>Data left today</span><b>${r.mb == null ? 'No limit' : `${r.mb} MB`}</b></div><div class="row"><span>Works until</span><b>${esc(until)}</b></div></section><p class="mu">You can close this page. See your use in BKS Elite, Wi-Fi Access.</p>`;
}
const run = (form, work) => { form.onsubmit = async e => { e.preventDefault(); const b = form.querySelector('button'); b.disabled = true; $('x').innerHTML = ''; try { await work(); } catch (x) { if ($('x')) $('x').innerHTML = `<div class="res no" style="padding:14px">${esc(x.message)}</div>`; } b.disabled = false; }; };

async function start() {
  const p = await call('/wifi/portal?mac=' + encodeURIComponent(mac));
  if (!p.started) { box.innerHTML = '<section class="box"><h1>BKS Members Wi-Fi</h1><p>The member Wi-Fi is not started yet.</p></section>'; return; }
  if (!mac) { box.innerHTML = `<section class="box"><h1>Join the Wi-Fi first</h1>${given ? `<p>Your code</p><div class="num">${esc(given.slice(0, 4))}-${esc(given.slice(4, 8))}</div>` : ''}<p class="pre" style="white-space:pre-line">${esc(p.text)}</p></section>`; return; }
  box.innerHTML = `<h1>Welcome</h1><p class="mu">Free internet for BKS members. Use the code from BKS Elite.</p><div id="x" role="alert"></div>${p.known ? '<button class="p w" id="kn" style="margin-bottom:8px">Connect this device again</button>' : ''}
    <section class="box"><form id="f1"><label for="c" style="margin-top:0">Code from BKS Elite (More, Wi-Fi Access)</label><input id="c" autocomplete="one-time-code" autocapitalize="characters" spellcheck="false" maxlength="12" placeholder="ABCD-2345" value="${esc(given)}" required style="font-size:26px;text-align:center;letter-spacing:.1em"><label for="dv">Name of this device</label><input id="dv" maxlength="60" value="${esc(device)}"><button class="p w" style="margin-top:14px">Connect</button></form></section>
    <details class="box"><summary style="cursor:pointer;font-weight:600">No BKS Elite here? Sign in with your email</summary><form id="f2"><label for="e">Email registered at BKS</label><input id="e" type="email" autocomplete="email" required><button class="w" style="margin-top:12px">Send code by email</button></form><form id="f3" hidden><label for="k">6-digit code from the email, or from the BKS office</label><input id="k" inputmode="numeric" maxlength="6" required><button class="p w" style="margin-top:12px">Sign in and connect</button></form><p id="s" class="mu" role="status"></p><button type="button" class="w" id="hv">I have a code</button></details>
    <p class="mu">By connecting you agree to use the internet lawfully. BKS keeps the time, the amount of data and the device, not the pages you open.</p>`;
  run($('f1'), () => connect({code: $('c').value}));
  const second = () => { $('f3').hidden = false; $('hv').hidden = true; $('k').focus(); };
  $('hv').onclick = () => { if ($('e').reportValidity()) second(); };
  run($('f2'), async () => { $('s').textContent = (await call('/member-app/request', {email: $('e').value.trim()})).message; second(); });
  let token = '';  // a second try, after a device was removed, does not need a new code
  run($('f3'), async () => { token = token || (await call('/member-app/verify', {email: $('e').value.trim(), code: $('k').value.trim()})).token; await connect({}, token); });
  if ($('kn')) $('kn').onclick = async () => { $('kn').disabled = true; try { await connect({known: true}); } catch (x) { $('x').innerHTML = `<div class="res no" style="padding:14px">${esc(x.message)}</div>`; $('kn').disabled = false; } };
}
start().catch(e => { box.innerHTML = `<section class="box"><b>${esc(e.message)}</b><button class="p w" id="again" style="margin-top:12px">Try again</button></section>`; $('again').onclick = () => location.reload(); });
