// Cache public app pages and static files. API requests always go to the network.
const CACHE = 'stock-insight-v3'
const PUBLIC_PAGES = new Map([['/', '/'], ['/index.html', '/'], ['/calendar', '/calendar'], ['/calendar/', '/calendar']])
const PUBLIC_FILES = new Set([
  '/apple-touch-icon.png', '/favicon.png', '/favicon.svg', '/icon-192.png',
  '/icon-512.png', '/icons.svg', '/manifest.webmanifest',
])

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(key => key.startsWith('stock-insight-') && key !== CACHE).map(key => caches.delete(key))))
    .then(() => self.clients.claim()))
})

self.addEventListener('fetch', event => {
  const request = event.request
  const url = new URL(request.url)
  if (url.origin !== self.location.origin || request.method !== 'GET') return

  const navigation = request.mode === 'navigate'
  const page = PUBLIC_PAGES.get(url.pathname)
  if (navigation ? !page : !url.pathname.startsWith('/assets/') && !PUBLIC_FILES.has(url.pathname)) return

  const key = navigation ? new URL(page, url.origin).href : request
  const network = fetch(request)

  event.waitUntil(network.then(async result => {
    const cacheControl = result.headers.get('Cache-Control') ?? ''
    if (!result.ok || /(?:^|,)\s*(?:no-store|private)\b/i.test(cacheControl)) return
    if (navigation && !result.headers.get('Content-Type')?.includes('text/html')) return
    const copy = result.clone()
    const cache = await caches.open(CACHE)
    await cache.put(key, copy)
  }).catch(() => {}))
  event.respondWith(network.catch(async () => {
    const cache = await caches.open(CACHE).catch(() => null)
    const saved = await cache?.match(key).catch(() => null)
    return saved || new Response('오프라인입니다. 연결 후 다시 시도해 주세요.', {
      status: 503,
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex' },
    })
  }))
})
