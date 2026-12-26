/* The colour of the office pages and of the BKS Elite app. Each person chooses on the own phone or computer.
   name: main colour, lighter main colour, pale background, text on the main colour, thin line on the main colour */
const THEMES = {green: ['Green', '#143F3B', '#1E7A6D', '#E4F0ED', '#D7E8E5', '#7FB5AE'], blue: ['Blue', '#17407E', '#2C6BC9', '#E3ECF9', '#D6E4F8', '#86ABDF'], purple: ['Purple', '#4A2A7F', '#7B4FC0', '#EDE7F8', '#E6DCF7', '#AC93D8'],
  maroon: ['Maroon', '#6E1B31', '#A83A55', '#F8E6EA', '#F6D9E0', '#D394A4'], brown: ['Brown', '#5E3A12', '#96642A', '#F6ECDF', '#F3E3CE', '#C9A57A'], grey: ['Dark grey', '#29333C', '#52626F', '#E8ECEF', '#DCE3E8', '#93A3B0']};
const themeKey = location.pathname.endsWith('me.html') ? 'theme-app' : 'theme-office';
function themeNow() { try { const t = localStorage.getItem(themeKey); return THEMES[t] ? t : 'green'; } catch (e) { return 'green'; } }
function setTheme(t, save = true) {
  const [, brand, two, soft, on, edge] = THEMES[t], root = document.documentElement.style;
  for (const [k, v] of Object.entries({brand, brand2: two, soft, on, edge})) root.setProperty('--' + k, v);
  if (t !== 'green') root.setProperty('--hero', `linear-gradient(110deg,${brand},${two})`); else root.removeProperty('--hero');
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', brand);
  if (save) try { localStorage.setItem(themeKey, t); } catch (e) { /* private mode: until the page is closed */ }
}
const themeButtons = () => `<div class="themes" role="radiogroup" aria-label="Colour">${Object.entries(THEMES).map(([k, x]) => `<button type="button" role="radio" data-theme="${k}" aria-checked="${k === themeNow()}"><i style="background:linear-gradient(135deg,${x[1]} 55%,${x[2]} 55%)"></i>${x[0]}</button>`).join('')}</div>`;
function wireThemes(box) { const all = box.querySelectorAll('[data-theme]'); all.forEach(b => { b.onclick = () => { setTheme(b.dataset.theme); all.forEach(x => x.setAttribute('aria-checked', x === b)); }; }); }
setTheme(themeNow(), false);
