/* The second screen. The desk window writes the receipt; this window shows it. Both must be in the same browser. */
const box = document.getElementById('s'), full = document.getElementById('fs');
let was = null;
function draw() {
  let text = '';
  try { text = localStorage.getItem('bks-library-screen') || ''; } catch (e) { /* storage is off */ }
  if (text === was) return;
  was = text;
  box.innerHTML = text || '<h2>Bahrain Keraleeya Samajam</h2><p>Welcome to the library</p>';
}
full.onclick = () => document.documentElement.requestFullscreen?.().catch(() => {});
document.onfullscreenchange = () => { full.hidden = !!document.fullscreenElement; };
addEventListener('storage', draw);
setInterval(draw, 700);
draw();
