/* BKS Elite: Wi-Fi Access. Uses the small helpers of me.js. */
let wifiTimer;
const wTime = t => new Date(t).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', hour12: true});
const wBar = (x, unit) => (x.limit == null ? `<div class="row"><span>${unit === 'MB' ? 'Data' : 'Time'} today</span><b>${x.used} ${unit}, no limit</b></div>` : `<div class="wb"><div class="row" style="border:0;padding-bottom:4px"><span>${unit === 'MB' ? 'Data' : 'Time'} left today</span><b>${x.left} of ${x.limit} ${unit}</b></div><div class="wbar" role="img" aria-label="${x.used} of ${x.limit} ${unit} used"><i style="width:${Math.min(100, x.used / x.limit * 100)}%"></i></div></div>`);
PAGE.wifi = () => '<button data-t="more" style="min-height:40px;padding:6px 14px;margin-bottom:8px">Back</button><h1>Wi-Fi Access</h1><div id="wf">Loading...</div>';

async function wifiPage() {
  clearTimeout(wifiTimer);
  let w;
  try { w = await call('/member-app/wifi', null, token); } catch (e) { if (e.status === 401) { put(null); login(e.message); } else if ($('wf')) $('wf').innerHTML = `<div class="res no">${esc(e.message)}</div>`; return; }
  if (!$('wf')) return;
  if (!w.started) { $('wf').innerHTML = '<section class="box">The member Wi-Fi is not started yet.</section>'; return; }
  $('wf').innerHTML = `${w.test ? '<div class="res no" style="padding:12px">Test only. There is no real Wi-Fi yet.</div>' : ''}<div class="total ${w.allowed ? '' : 'late'}"><b style="font-size:22px">${w.allowed ? 'You can use the BKS Wi-Fi' : 'Wi-Fi is not available for you now'}</b>${w.allowed ? '' : esc(w.reason) + '.'}</div>
    ${w.allowed ? '<div id="wc"><button class="p w" id="wn">Make a code</button></div>' : ''}<div id="wx" role="alert"></div>
    <h2>Today</h2><section class="box">${wBar(w.minutes, 'min')}${wBar(w.mb, 'MB')}</section>
    <h2>My devices (${w.devices.length} of ${w.max_devices})</h2><section class="box">${w.devices.map(d => `<div class="row" style="flex-wrap:wrap"><span><b>${esc(d.name)}</b> <span class="tag">${d.connected ? 'Connected' : 'Not connected'}</span><br><span class="mu">${d.connected ? `Until ${wTime(d.until)}` : `Last used ${wTime(d.last_seen)}`} · ends ${esc(d.mac_end)}</span></span><span>${d.connected ? `<button class="ws" data-wd="${d.id}">Disconnect</button> ` : ''}<button class="ws" data-wr="${d.id}">Remove</button></span></div>`).join('') || 'No device yet'}</section>
    <h2>How to connect</h2><section class="box pre">${esc(w.text)}</section>
    <h2>Login history</h2><section class="box">${w.history.map(h => `<div class="row"><span>${esc(h.text)}<br><span class="mu">${h.device ? esc(h.device) + ' · ' : ''}${wTime(h.at)}</span></span><span class="${h.ok ? 'mu' : 'late'}">${h.ok ? '' : 'Refused'}</span></div>`).join('') || 'Nothing yet'}</section>`;
  const say = e => { $('wx').innerHTML = `<div class="res no" style="padding:14px">${esc(e.message)}</div>`; };
  const act = (b, path) => { b.disabled = true; call(path, {}, token).then(wifiPage).catch(e => { b.disabled = false; say(e); }); };
  document.querySelectorAll('[data-wd]').forEach(b => { b.onclick = () => act(b, `/member-app/wifi/devices/${b.dataset.wd}/disconnect`); });
  document.querySelectorAll('[data-wr]').forEach(b => { b.onclick = () => { b.textContent = 'Press again'; b.onclick = () => act(b, `/member-app/wifi/devices/${b.dataset.wr}/remove`); }; });
  if ($('wn')) $('wn').onclick = make;
  async function make() {
    try {
      const c = await call('/member-app/wifi/code', {}, token);
      $('wx').innerHTML = '';
      $('wc').innerHTML = `<div class="pcard own"><div class="mu">Write or paste this code on the Wi-Fi sign-in page</div><div class="num" style="margin:8px 0">${esc(c.code)}</div><button id="wcp">Copy code</button><img class="qr" src="${c.qr}" alt="Wi-Fi QR"><div class="bar_"><i></i></div><div class="mu" style="margin-top:8px">Works once, for 5 minutes. Do not share it.</div></div><button class="w" id="wn2">Make a new code</button>`;
      $('wc').querySelector('.bar_ i').animate([{width: '100%'}, {width: '0%'}], {duration: c.seconds * 1000, fill: 'forwards'});
      $('wcp').onclick = () => copyText($('wcp'), c.code);  // me-pay.js
      $('wn2').onclick = make;
      clearTimeout(wifiTimer);
      wifiTimer = setTimeout(() => { if ($('wc')) { $('wc').innerHTML = '<p class="mu" style="text-align:center">The code is over.</p><button class="p w" id="wn">Make a code</button>'; $('wn').onclick = make; } }, c.seconds * 1000);
    } catch (e) { say(e); }
  }
}
