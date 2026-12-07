// Service worker PWA domofonu: push o dzwonku z akcjami (Furtka / Kurier / Talk) + prosty cache powloki aplikacji.
const SHELL = 'furtka-shell-3';
const FILES = ['/app/', '/app/app.js', '/app/style.css', '/app/icon-192.png'];

self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(FILES)).catch(() => {})); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {   // tylko powloka /app/; API (/poc, /ISAPI) zawsze z sieci
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !u.pathname.startsWith('/app/') || u.pathname.endsWith('config.json')) return;
  e.respondWith(fetch(e.request).then(r => { if (r.ok) { const c = r.clone(); caches.open(SHELL).then(x => x.put(e.request, c)); } return r; }).catch(() => caches.match(e.request)));
});

const ACTIONS = [{action: 'furtka', title: '🚪 Furtka'}, {action: 'kurier', title: '📦 Kurier'}, {action: 'talk', title: '🎙️ Talk'}];

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (x) { d = {body: e.data && e.data.text()}; }
  if (d.close) {   // koniec dzwonienia: zamknij powiadomienie (Chrome wymaga pokazania czegos po pushu - robi to krotko i cicho)
    e.waitUntil((async () => {
      (await self.registration.getNotifications({tag: d.close})).forEach(n => n.close());
      await self.registration.showNotification('Dzwonek zakończony', {tag: 'result', icon: '/app/icon-192.png', badge: '/app/icon-192.png', silent: true});
      setTimeout(async () => (await self.registration.getNotifications({tag: 'result'})).forEach(n => n.close()), 2500);
    })());
    return;
  }
  const ring = (d.tag || 'ring') === 'ring';
  e.waitUntil(self.registration.showNotification(d.title || 'Domofon', {
    body: d.body || '', tag: d.tag || 'ring', renotify: true, requireInteraction: ring,
    icon: '/app/icon-192.png', badge: '/app/icon-192.png', timestamp: (d.ts || Date.now() / 1000) * 1000,
    vibrate: ring ? [300, 150, 300, 150, 600] : undefined, data: d, actions: ring ? ACTIONS : [],
  }));
});

async function result(text) {
  await self.registration.showNotification(text, {tag: 'result', icon: '/app/icon-192.png', badge: '/app/icon-192.png', silent: true});
  setTimeout(async () => (await self.registration.getNotifications({tag: 'result'})).forEach(n => n.close()), 4000);
}

async function openApp(q) {
  const url = '/app/' + (q || '');
  for (const c of await self.clients.matchAll({type: 'window', includeUncontrolled: true})) {
    if (new URL(c.url).pathname.startsWith('/app/')) { await c.focus(); c.postMessage({type: 'ring', q}); return c.navigate ? c.navigate(url).catch(() => {}) : null; }
  }
  return self.clients.openWindow(url);
}

self.addEventListener('notificationclick', e => {
  const d = e.notification.data || {}, a = e.action;
  e.notification.close();
  if (a === 'furtka' || a === 'kurier') {
    e.waitUntil((async () => {
      try {
        const r = await fetch('/poc/intercom/act', {method: 'POST', credentials: 'same-origin', headers: {'X-UI': '1'}, body: JSON.stringify({cam: d.cam, act: a})});
        if (r.status === 401) { await result('Zaloguj się w aplikacji'); return openApp(); }
        await result(r.ok ? (a === 'furtka' ? '🚪 Furtka otwarta' : '📦 Komunikat dla kuriera odtwarzany') : '⚠️ Błąd: ' + r.status);
      } catch (x) { await result('⚠️ Brak połączenia z NVR'); }
    })());
  } else {
    e.waitUntil(openApp('?cam=' + (d.cam || '') + (a === 'talk' ? '&talk=1' : '')));
  }
});
