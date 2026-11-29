from playwright.sync_api import sync_playwright, expect
from urllib.request import urlopen
from urllib.error import HTTPError
from pathlib import Path
import json
import sys

BASE = sys.argv[1].rstrip('/') if len(sys.argv) > 1 else 'http://localhost:8000'
results=[]
with sync_playwright() as p:
 b=p.chromium.launch(headless=True)
 c=b.new_context(viewport={'width':1440,'height':1000})
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(BASE,wait_until='domcontentloaded')
 expect(page.locator('.watchlist-row')).to_have_count(7)
 assert page.locator('link[rel="canonical"]').get_attribute('href')=='https://stock-insight-web.pages.dev/'
 assert page.locator('meta[name="description"]').get_attribute('content')
 assert page.locator('.app-nav').evaluate('e=>getComputedStyle(e).width')=='212px'
 page.get_by_role('button',name='삼성전자 분석 열기').click()
 page.get_by_role('navigation').get_by_role('button',name='차트',exact=True).click()
 expect(page.locator('.research-body canvas').first).to_be_visible(timeout=60000)
 page.locator('.skip-link').focus();page.keyboard.press('Enter')
 expect(page.locator('h1')).to_have_text('차트')
 assert page.evaluate("document.activeElement.id === 'main-content'")
 assert not errors,errors
 results.append({'check':'production bundle, SEO metadata, actual chart canvas and skip-link','passed':True})
 # Visit both public pages again under the active service worker before going offline.
 page.wait_for_function("() => navigator.serviceWorker.controller !== null",timeout=15000)
 page.goto(BASE+'/',wait_until='domcontentloaded')
 page.goto(BASE+'/calendar',wait_until='domcontentloaded')
 page.wait_for_function("""async () => {
   const cache = await caches.open('stock-insight-v3')
   const bundle = document.querySelector('script[type="module"][src]').src
   return await cache.match('/') && await cache.match('/calendar') && await cache.match(bundle)
 }""")
 page.goto(BASE+'/docs',wait_until='domcontentloaded')
 assert page.evaluate("async () => !(await caches.match('/docs'))")
 names=page.evaluate('caches.keys()')
 assert names == ['stock-insight-v3'], names
 c.set_offline(True)
 page.goto(BASE+'/calendar/',wait_until='domcontentloaded')
 expect(page.locator('link[rel="canonical"]')).to_have_attribute('href','https://stock-insight-web.pages.dev/calendar')
 page.goto(BASE+'/',wait_until='domcontentloaded')
 expect(page.locator('link[rel="canonical"]')).to_have_attribute('href','https://stock-insight-web.pages.dev/')
 assert page.evaluate("() => fetch('/api/health').then(() => false, () => true)")
 results.append({'check':'offline routes isolated and API stays on the network','passed':True,'caches':names})
 b.close()
try:
 urlopen(BASE+'/api/kakao-token-status',timeout=10)
except HTTPError as e:
 assert e.code==401
 assert e.headers.get('Cache-Control')=='no-store'
 assert e.headers.get('Referrer-Policy')=='no-referrer'
 assert e.headers.get('X-Robots-Tag')=='noindex, nofollow'
 results.append({'check':'admin diagnostics blocked and not cached','passed':True})
else:
 raise AssertionError('admin diagnostics accepted an unauthenticated request')
for r in results: print('PASS',r['check'])
Path('artifacts/renewal/production-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
