/* The registration form of one event, opened with its private link. */
(async () => {
  const box = document.getElementById('p'), $ = id => document.getElementById(id), q = new URLSearchParams(location.hash.slice(1));
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const path = `/public/register/${encodeURIComponent(q.get('e'))}?t=${encodeURIComponent(q.get('t'))}`, show = d => new Date(d + 'T12:00:00Z').toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
  const res = await fetch(path).catch(() => null);
  if (!res?.ok) { box.innerHTML = '<div class="res no"><b>Not found</b>Please ask BKS for the correct link.</div>'; return; }
  const e = await res.json(), F = e.form, two = e.end_day !== e.day, need = ' <span style="color:#9A1F1F">*</span>';
  const ap = t => { if (!t) return ''; const [h, m] = t.split(':'); return `${h % 12 || 12}:${m} ${h >= 12 ? 'PM' : 'AM'}`; };
  const head = `${e.brochure ? `<img class="poster" src="${esc(e.brochure)}" alt="">` : ''}<h1>${esc(e.name)}</h1><p>${show(e.day)}, starts at ${ap(e.starts)}${two ? `<br>to ${show(e.end_day)}, ` : ', ends at '}${ap(e.ends)}<br>${esc(e.venue)}</p>${e.note ? `<p class="mu">${esc(e.note)}</p>` : ''}`;
  if (!e.open) { box.innerHTML = `<section class="box">${head}</section><div class="res no"><b>Registration is closed</b></div>`; return; }
  const input = (f, i) => `<label for="q${i}">${esc(f.label)}${f.required ? need : ''}</label>${f.type === 'choice' || f.type === 'yesno' ? `<select id="q${i}" ${f.required ? 'required' : ''}><option value="">Choose</option>${(f.type === 'yesno' ? ['Yes', 'No'] : f.choices).map(c => `<option>${esc(c)}</option>`).join('')}</select>` : `<input id="q${i}" type="${f.type}" ${f.type === 'number' ? 'step="any"' : ''} ${f.required ? 'required' : ''} maxlength="500">`}`;
  box.innerHTML = `<section class="box">${head}</section><form class="box" id="f">
    ${e.members_only ? '<p><b>This event is for BKS members.</b></p>' : F.ask_member ? '<label for="mb">Are you a BKS member?</label><select id="mb"><option value="">No</option><option value="1">Yes</option></select>' : ''}
    <div id="mw"><label for="no">Member number${need}</label><input id="no" inputmode="numeric" maxlength="20"></div><div id="nw"><label for="nm">Full name${need}</label><input id="nm" maxlength="200" autocomplete="name"></div>
    <label for="mo">Mobile number with country code${need}</label><input id="mo" type="tel" autocomplete="tel" required placeholder="973 3900 0000"><p class="mu" id="mh">Members: the mobile number registered at BKS.</p>
    ${F.ask_persons ? `<label for="pe">Number of persons, with you</label><input id="pe" type="number" min="1" max="${F.max_persons}" value="1" required>` : ''}${F.fields.map(input).join('')}
    <button class="p w" style="margin-top:18px">Register</button><p id="x" role="alert" style="color:#9A1F1F"></p></form>`;
  const member = () => e.members_only || $('mb')?.value === '1';
  const sync = () => { const m = member(); $('mw').hidden = !m; $('mh').hidden = !m; $('nw').hidden = m; $('no').required = m; $('nm').required = !m; };
  if ($('mb')) $('mb').onchange = sync;
  sync();
  $('f').onsubmit = async ev => {
    ev.preventDefault();
    const b = ev.target.querySelector('button'), m = member();
    b.disabled = true; $('x').textContent = '';
    try {
      const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: m ? 'Member' : $('nm').value.trim(), member_number: m ? $('no').value.trim() : null, mobile: $('mo').value.trim(), persons: Number($('pe')?.value || 1), answers: Object.fromEntries(F.fields.map((f, i) => [f.label, $('q' + i).value.trim()]).filter(x => x[1]))})}), d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Please check your answers');
      box.innerHTML = `<section class="box">${head}</section><div class="res yes"><b>Registered</b>BKS will send you the entry pass after approval.</div>`;
      scrollTo(0, 0);
    } catch (x) { $('x').textContent = x instanceof TypeError ? 'No internet connection. Please try again.' : x.message; b.disabled = false; }
  };
})();
