const CACHE_NAME = 'flatfood-v4';
const APP_SHELL = [
  '/',
  '/static/css/style.css?v=4',
  '/static/js/app.js?v=4',
  '/static/vendor/chart.umd.min.js',
  '/static/icons/icon.svg',
  '/static/manifest.webmanifest'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // API calls are network-only
  if (url.pathname.startsWith('/api/') || url.pathname === '/healthz') {
    return;
  }

  // Static shell: network-first so new deployments take effect immediately
  event.respondWith(
    fetch(event.request)
      .then((resp) => {
        if (resp && resp.status === 200) {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
        }
        return resp;
      })
      .catch(() => caches.match(event.request))
  );
});
