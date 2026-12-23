/* For providers: is this a valid BKS member, and which offer applies. No personal details are shown. */
const key = location.hash.slice(1), box = document.getElementById('c');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const $ = id => document.getElementById(id);
async function ask(path, body) {
  const res = await fetch('/public/provider' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key, ...body})});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong. Please try again.');
  return data;
}
let stop = () => {};
function start(p) {
  box.innerHTML = `<h1>Check a member</h1><p>Ask the member to open the privilege card on their phone.</p><button class="p w" id="cam" hidden>Scan the QR with the camera</button><video id="vid" hidden playsinline muted></video>
    <form id="f"><label for="n">6-digit number under the QR</label><input id="n" class="num" inputmode="numeric" autocomplete="off" maxlength="7"><button class="w" style="margin-top:12px" id="go">Check number</button></form><div id="r" aria-live="assertive"></div>
    <h2>Your offers</h2>${p.offers.map(o => `<div class="box"><span class="tag">${esc(o.kind)}</span><p><b>${esc(o.title)}</b></p><p class="mu">${o.terms ? esc(o.terms) + '<br>' : ''}${esc(o.limits)}<br>${o.claim === 'show' ? 'Look at the card only. No check is needed.' : `Used ${o.used} times this month`}</p></div>`).join('') || '<p class="mu">You have no offers running now.</p>'}`;
  const out = $('r');
  const check = async code => {
    stop();
    out.innerHTML = '<p class="mu">Checking...</p>';
    try {
      const x = await ask('/check', {code});
      $('n').value = '';
      if (!x.valid) { out.innerHTML = `<div class="res no"><b>Not valid</b>${esc(x.message)}</div>`; return; }
      out.innerHTML = `<div class="res yes"><b>Valid member</b></div>${x.offers.map(o => `<div class="box"><span class="tag">${esc(o.kind)}</span><h1>${esc(o.title)}</h1><p class="mu">${o.terms ? esc(o.terms) + '<br>' : ''}${esc(o.note)}</p>${o.can_use ? `<button class="p w" data-o="${o.id}">Confirm offer used</button>` : ''}</div>`).join('') || '<p>No offer applies to this member.</p>'}`;
      out.querySelectorAll('[data-o]').forEach(b => { b.onclick = async () => {
        b.disabled = true;
        try { const u = await ask('/use', {code, offer_id: Number(b.dataset.o)}); b.outerHTML = `<div class="res yes" style="margin:0">Saved: ${esc(u.title)}</div>`; } catch (e) { b.outerHTML = `<div class="res no" style="margin:0">${esc(e.message)}</div>`; }
      }; });
    } catch (e) { out.innerHTML = `<div class="res no">${esc(e.message)}</div>`; }
    out.scrollIntoView({behavior: 'smooth', block: 'start'});
  };
  $('f').onsubmit = e => { e.preventDefault(); const v = $('n').value.replace(/\D/g, ''); if (v.length === 6) check(v); else out.innerHTML = '<div class="res no">Type all 6 digits.</div>'; };
  if (!('BarcodeDetector' in window) || !navigator.mediaDevices) return;
  $('cam').hidden = false;
  $('cam').onclick = async () => {
    const vid = $('vid');
    try { vid.srcObject = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}}); } catch (e) { out.innerHTML = '<div class="res no">The camera could not be opened. Type the number.</div>'; return; }
    let on = true;
    stop = () => { on = false; vid.srcObject?.getTracks().forEach(t => t.stop()); vid.hidden = true; $('cam').hidden = false; stop = () => {}; };
    vid.hidden = false; $('cam').hidden = true; await vid.play();
    const reader = new BarcodeDetector({formats: ['qr_code']});
    const loop = async () => {
      if (!on) return;
      const found = (await reader.detect(vid).catch(() => []))[0]?.rawValue;
      if (found?.startsWith('BKSP:')) { check(found); return; }
      if (found) out.innerHTML = '<div class="res no">This is not the privilege card. Ask the member to open Privilege card.</div>';
      setTimeout(loop, 250);
    };
    loop();
  };
}
ask('', {}).then(p => { $('who').textContent = p.name; start(p); }).catch(e => { box.innerHTML = `<div class="res no">${esc(e.message)}</div>`; });
