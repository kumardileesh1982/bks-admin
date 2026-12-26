/* Lets the BKS Elite app open without internet. Only the empty app is kept: never dues, cards or other member details. */
const NAME = 'bks-elite-6', FILES = ['me.html', 'me.js', 'me-wifi.js', 'me-books.js', 'me-pay.js', 'me-details.js', 'theme.js', 'public.css', 'me-app.css', 'logo.png', 'icon-192.png', 'app.webmanifest'].map(f => new URL(f, location).pathname);
self.addEventListener('install', e => { e.waitUntil(caches.open(NAME).then(c => c.addAll(FILES)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== NAME).map(x => caches.delete(x)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const path = new URL(e.request.url).pathname;
  if (e.request.method !== 'GET' || !FILES.includes(path)) return;
  e.respondWith(fetch(e.request).then(res => { if (res.ok) { const copy = res.clone(); caches.open(NAME).then(c => c.put(path, copy)); } return res; }).catch(() => caches.match(path)));
});
