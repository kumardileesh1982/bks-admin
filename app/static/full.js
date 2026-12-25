/* The Full screen button. An iPhone has no full screen for web pages, in Safari or in Chrome: there the page is put on the Home Screen once, and opens without the browser bars. */
(() => {
  const b = document.getElementById('fs'), root = document.documentElement, phone = /iPhone|iPod/.test(navigator.userAgent);
  const ask = root.requestFullscreen || root.webkitRequestFullscreen;
  const paint = () => { b.hidden = !!(document.fullscreenElement || document.webkitFullscreenElement); };
  if (navigator.standalone || matchMedia('(display-mode: standalone)').matches) { b.hidden = true; return; }
  const help = () => {
    let h = document.getElementById('fsh');
    if (!h) {
      h = Object.assign(document.createElement('div'), {id: 'fsh'});
      h.innerHTML = `<div><b>Full screen on ${phone ? 'an iPhone' : 'this device'}</b><ol><li>Press the <b>Share</b> button of the browser.</li><li>Choose <b>Add to Home Screen</b>, then <b>Add</b>.</li><li>Open the new icon. The browser bars are gone.</li></ol><button>Close</button></div>`;
      document.body.append(h);
      h.querySelector('button').onclick = () => { h.hidden = true; };
    }
    h.hidden = false;
  };
  b.addEventListener('click', async () => {
    if (!ask || phone) { help(); return; }
    try { await ask.call(root); } catch (e) { help(); }
  });
  document.addEventListener('fullscreenchange', paint);
  document.addEventListener('webkitfullscreenchange', paint);
})();
