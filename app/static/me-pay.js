/* BKS Elite: pay with BenefitPay and send the screenshot. BenefitPay gives no way to fill in its form from outside, so each value has a Copy button. */
const APP_LINK = apple ? 'https://apps.apple.com/bh/app/benefitpay/id1249328388' : 'https://play.google.com/store/apps/details?id=mobi.foo.benefit';
const phone = apple || /Android/.test(navigator.userAgent);
const begun = {  // what the member is paying now, kept while the BenefitPay app is open
  get: () => { try { const x = JSON.parse(localStorage.getItem('paying')); return x && x.who === R.member_number && Date.now() - x.at < 3 * 864e5 ? x : null; } catch (e) { return null; } },
  set: x => { try { x ? localStorage.setItem('paying', JSON.stringify({...x, who: R.member_number, at: Date.now()})) : localStorage.removeItem('paying'); } catch (e) { /* private mode */ } },
};
const coverText = c => c.map(x => `${esc(x.name)}<br><span class="mu">${day(x.from)} to ${day(x.to)}, ${x.months} month${x.months > 1 ? 's' : ''}</span>`).join('<br>');
const CLAIM = {pending: ['Waiting for the office', 'wait'], approved: ['Approved', 'in'], refused: ['Not approved', 'out']};
const claimBox = c => `<div class="row" style="display:block"><div class="row" style="border:0;padding:0 0 4px"><b>BD ${c.amount}</b><span class="tag ${CLAIM[c.status][1]}">${CLAIM[c.status][0]}</span></div>${coverText(c.covers)}<div class="mu">Sent on ${day(c.day)}</div>${c.receipt ? `<a href="${esc(c.receipt.url)}">Receipt ${esc(c.receipt.no)}</a>` : ''}${c.note ? `<p><b>Office:</b> ${esc(c.note)}</p>` : ''}${c.status === 'pending' ? (c.late ? '<p class="late">Not approved in one day. Please contact the BKS office: <a href="tel:+97317251878">17 251 878</a></p>' : '<p class="mu">The office checks the bank account. If it is not approved in one day, please contact the office.</p>') + `<button class="ws" data-back="${c.id}">Take it back</button>` : ''}</div>`;

/* On the dues page: the button, the reminder and the payments that were sent. */
function payPart() {
  const wait = R.claims.some(c => c.status === 'pending'), now = begun.get();
  if (!R.pay && !R.claims.length) return '';
  return `${R.pay && !wait ? (now ? `<section class="box hint"><b>Did you pay BD ${esc(now.amount)} with BenefitPay?</b><p>Please send the screenshot, so the office can approve it.</p><button class="p w" data-t="pay">Send the screenshot</button><button class="w" id="nopay" style="margin-top:8px">I did not pay</button></section>` : '<button class="p w" data-t="pay">Pay with BenefitPay</button>') : ''}${R.claims.length ? `<h2>Payments sent from the app</h2><section class="box">${R.claims.slice(0, wait ? 5 : 3).map(claimBox).join('')}</section><div id="cx" role="alert"></div>` : ''}`;
}
function wirePayPart() {
  if ($('nopay')) $('nopay').onclick = () => { begun.set(null); open('dues'); };
  document.querySelectorAll('[data-back]').forEach(b => { b.onclick = () => { b.textContent = 'Press again to take it back'; b.onclick = async () => { b.disabled = true; try { await call(`/member-app/pay/claims/${b.dataset.back}/withdraw`, {}, token); await load('dues'); } catch (e) { $('cx').innerHTML = `<div class="res no">${esc(e.message)}</div>`; } }; }; });
}

PAGE.pay = () => '<button data-t="dues" class="back">Back</button><h1>Pay with BenefitPay</h1><div id="py">Loading...</div>';
async function payPage() {
  let P;
  const fail = e => { if (e.status === 401) { put(null); login(e.message); } else if ($('py')) $('py').innerHTML = `<div class="res no">${esc(e.message)}</div>`; };
  try { P = await call('/member-app/pay', null, token); } catch (e) { return fail(e); }
  if (!$('py')) return;
  if (P.claims.some(c => c.status === 'pending')) { await load('dues'); return; }
  const now = begun.get();

  function first() {  // 1: what to pay
    const due = P.subscriptions.some(x => Number(x.due) > 0);
    let months = due ? 0 : 1, turn_ = 0, shown = null;
    $('py').innerHTML = `<p class="stp">Step 1 of 3</p><h2 style="margin-top:0">What do you want to pay?</h2><section class="box">${P.subscriptions.map(x => `<label class="tick"><input type="checkbox" data-code="${esc(x.code)}" ${!due || Number(x.due) > 0 ? 'checked' : ''}><span style="flex:1">${esc(x.name)}<br><span class="mu">${Number(x.due) > 0 ? `BD ${x.due} due now` : 'Nothing is due now'}</span></span></label>`).join('')}</section>
      <h2>For how long?</h2><div class="opts" role="radiogroup" aria-label="Months">${[...(due ? [[0, 'All that is due']] : []), [1, '1 month'], [3, '3 months'], [6, '6 months'], [12, '1 year']].map(([n, t]) => `<button role="radio" data-mo="${n}" aria-checked="${n === months}">${t}</button>`).join('')}</div>
      <div class="total" id="pa" role="status"></div><button class="p w" id="p1" disabled>Continue</button>`;
    const count = async () => {
      const mine = ++turn_, codes = [...document.querySelectorAll('[data-code]:checked')].map(x => x.dataset.code);
      $('p1').disabled = true; shown = null;
      if (!codes.length) { $('pa').textContent = 'Choose what you want to pay.'; return; }
      $('pa').textContent = 'Working out...';
      try {
        const r = await call('/member-app/pay/amount', {months, codes}, token);
        if (mine !== turn_ || !$('pa')) return;
        const some = Number(r.amount) > 0;
        $('pa').innerHTML = some ? `To pay<b>BD ${r.amount}</b>${coverText(r.covers)}` : 'Nothing is due for this choice.';
        shown = {...r, months, codes}; $('p1').disabled = !some;
      } catch (e) { if (mine === turn_ && $('pa')) $('pa').textContent = e.message; }
    };
    document.querySelectorAll('[data-code]').forEach(x => { x.onchange = count; });
    document.querySelectorAll('[data-mo]').forEach(b => { b.onclick = () => { months = Number(b.dataset.mo); document.querySelectorAll('[data-mo]').forEach(x => x.setAttribute('aria-checked', x === b)); count(); }; });
    $('p1').onclick = () => { if (shown) second(shown); };
    count();
  }
  const line = (label, value, copy) => `<div class="row cp"><span><span class="mu">${label}</span><br><b>${esc(value)}</b></span><button class="ws" data-copy="${esc(copy ?? value)}">Copy</button></div>`;
  const details = x => `<section class="box">${line('Amount (BD)', x.amount)}${line('IBAN', P.iban.replace(/(.{4})/g, '$1 ').trim(), P.iban)}${line('Name of the account', P.name)}${line('Note or remarks', P.note)}</section>`;
  const wireCopy = () => document.querySelectorAll('[data-copy]').forEach(b => { b.onclick = () => copyText(b, b.dataset.copy); });

  function second(x) {  // 2: the details, then BenefitPay
    $('py').innerHTML = `<p class="stp">Step 2 of 3</p><h2 style="margin-top:0">Pay in the BenefitPay app</h2><p>In BenefitPay choose <b>Fawri+</b>, then paste these. Please do not change the amount or the note.</p>${details(x)}<button class="p w" id="p2">Open BenefitPay</button><button class="w" id="p0" style="margin-top:8px">Change the months</button>
      <dialog id="pd"><h2 style="margin-top:0">Do you want to open BenefitPay?</h2><p>After paying, <b>save the screenshot, come back here and upload it</b>.</p><p>The office checks it and makes the receipt. If it is not approved in one day, please contact the office.</p><a class="btn p w" id="py1" ${phone ? `href="${APP_LINK}" target="_blank" rel="noopener"` : 'role="button" tabindex="0"'}>Yes, open BenefitPay</a><button class="w" id="py0" style="margin-top:8px">No</button></dialog>`;
    scrollTo(0, 0); wireCopy();
    $('p0').onclick = first;
    $('p2').onclick = () => $('pd').showModal();
    $('py0').onclick = () => $('pd').close();
    $('py1').onclick = () => { begun.set(x); setTimeout(() => { if ($('pd')) { $('pd').close(); third(x); } }, 300); };
  }
  function third(x) {  // 3: the screenshot
    let image = null;
    $('py').innerHTML = `<p class="stp">Step 3 of 3</p><h2 style="margin-top:0">Send the screenshot</h2><p>${phone ? `If a store page opened, press <b>Open</b> there. You can also open BenefitPay from your phone screen. <a href="${APP_LINK}" target="_blank" rel="noopener">Open it again</a>` : 'BenefitPay is on your phone. Open it there and pay.'}</p>${details(x)}
      <section class="box"><b>Paid BD ${esc(x.amount)}? Upload the screenshot</b><label class="pick" for="pi"><span id="pt_">Choose the screenshot</span><input id="pi" type="file" accept="image/*"></label><img id="pv" alt="Your screenshot" hidden><label for="pr">BenefitPay reference number (if you have it)</label><input id="pr" maxlength="60" autocomplete="off"><button class="p w" id="p3" style="margin-top:14px" disabled>Send to the office</button><div id="px" role="alert"></div></section><button class="w" id="pn">I did not pay. Start again</button>`;
    scrollTo(0, 0); wireCopy();
    $('pn').onclick = () => { begun.set(null); first(); };
    $('pi').onchange = async () => {
      $('px').innerHTML = '';
      try { image = await shrink($('pi').files[0]); $('pv').src = 'data:image/jpeg;base64,' + image; $('pv').hidden = false; $('pt_').textContent = 'Choose another screenshot'; $('p3').disabled = false; }
      catch (e) { image = null; $('p3').disabled = true; $('px').innerHTML = `<div class="res no">${esc(e.message)}</div>`; }
    };
    $('p3').onclick = async () => {
      $('p3').disabled = true; $('p3').textContent = 'Sending...';
      try { await call('/member-app/pay/claims', {months: x.months, codes: x.codes, amount: x.amount, reference: $('pr').value.trim(), image}, token); begun.set(null); await load('dues'); }
      catch (e) { if ($('p3')) { $('p3').disabled = false; $('p3').textContent = 'Send to the office'; $('px').innerHTML = `<div class="res no">${esc(e.message)}</div>`; } }
    };
  }
  if (now) third(now); else first();
}
async function shrink(file, max = 1500) {
  if (!file) throw new Error('Choose the picture first');
  const pic = await createImageBitmap(file).catch(() => { throw new Error('This file is not a picture'); });
  const scale = Math.min(1, max / Math.max(pic.width, pic.height)), c = Object.assign(document.createElement('canvas'), {width: Math.round(pic.width * scale), height: Math.round(pic.height * scale)}), pen = c.getContext('2d');
  pen.fillStyle = '#fff'; pen.fillRect(0, 0, c.width, c.height); pen.drawImage(pic, 0, 0, c.width, c.height);
  return c.toDataURL('image/jpeg', 0.72).split(',')[1];
}
async function copyText(button, text) {
  let ok = true;
  try { await navigator.clipboard.writeText(text); }
  catch (e) { const i = Object.assign(document.createElement('textarea'), {value: text}); i.style.cssText = 'position:fixed;opacity:0'; document.body.append(i); i.select(); ok = document.execCommand('copy'); i.remove(); }
  const was = button.dataset.was ||= button.textContent;
  button.textContent = ok ? 'Copied' : 'Not copied';
  setTimeout(() => { button.textContent = was; }, 2500);
}
