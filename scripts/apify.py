#!/usr/bin/env python3
"""Minimal Apify CLI over the REST API (stdlib only).

  apify.py me                         account, plan, usage vs limits
  apify.py search "<query>" [-n 10]   store actors sorted by popularity (users in last 30 days, price)
  apify.py info <user~actor>          title, pricing per event (FREE tier), input schema
  apify.py run <user~actor> '<json>'|@input.json [--memory 256] [--async] [--out items.json]
      sync by default (run-sync-get-dataset-items, up to ~5 min); --async starts the run,
      polls until it finishes, then downloads the dataset items.

Token: $APIFY_TOKEN, else ~/.config/apify/token (never print it).
"""
import json, os, sys, time, argparse, urllib.request, urllib.parse

API = 'https://api.apify.com/v2'

def tokens():
    if os.environ.get('APIFY_TOKEN'): return [os.environ['APIFY_TOKEN'].strip()]
    try: return open(os.path.expanduser('~/.config/apify/token')).read().split()[:1]
    except OSError: return []

TOKENS, CUR = tokens(), 0
if not TOKENS: sys.exit('no token: set APIFY_TOKEN or put it into ~/.config/apify/token')

def call(path, data=None, method=None, timeout=360):
    global CUR
    while True:
        req = urllib.request.Request(API + path, method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={'Authorization': f'Bearer {TOKENS[CUR]}', 'Content-Type': 'application/json'})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode(), strict=False)
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:500]
            # concurrent-runs-limit is a 402 too, but not an empty balance: don't rotate on it
            if e.code in (401, 402) and 'concurrent' not in body and CUR + 1 < len(TOKENS):
                CUR += 1; print(f'HTTP {e.code} on token #{CUR}, switching to token #{CUR + 1}', file=sys.stderr); continue
            sys.exit(f'HTTP {e.code}: {body}')

def free_price(pi):
    ev = (pi or {}).get('pricingPerEvent', {}).get('actorChargeEvents', {})
    out = {}
    for k, v in ev.items():
        t = v.get('eventTieredPricingUsd') or {}
        out[k] = (t.get('FREE') or {}).get('tieredEventPriceUsd', v.get('eventPriceUsd'))
    return out or (pi or {}).get('pricingModel')

def cmd_me(a):
    global CUR
    for CUR in range(len(TOKENS)):
        print(f'-- token #{CUR + 1}'); one_me()

def one_me():
    u = call('/users/me')['data']; l = call('/users/me/limits')['data']
    print('user:', u.get('username'), '| plan:', u.get('plan', {}).get('id'))
    lim, cur = l['limits'], l['current']
    print(f"usage: ${cur['monthlyUsageUsd']:.3f} of ${lim['maxMonthlyUsageUsd']} | cycle ends {l['monthlyUsageCycle']['endAt'][:10]}")
    print('max concurrent runs:', lim['maxConcurrentActorJobs'], '| max memory GB:', lim['maxActorMemoryGbytes'])

def cmd_search(a):
    q = urllib.parse.quote(a.query)
    for x in call(f'/store?limit={a.n}&sortBy=popularity&search={q}')['data']['items']:
        print(f"{x['username']}~{x['name']} | users30d {x.get('stats', {}).get('totalUsers30Days')} | {x.get('title')}")

def cmd_info(a):
    x = call(f'/acts/{a.actor}')['data']
    print(x.get('title'), '| runs', (x.get('stats') or {}).get('totalRuns'), '| users30d', (x.get('stats') or {}).get('totalUsers30Days'))
    print('price (FREE tier, USD per event):', free_price((x.get('pricingInfos') or [None])[-1]))
    bid = (x.get('taggedBuilds') or {}).get('latest', {}).get('buildId')
    if bid:
        b = call(f'/actor-builds/{bid}')['data']
        s = b.get('inputSchema') or (b.get('actorDefinition') or {}).get('input') or {}
        if isinstance(s, str): s = json.loads(s)
        print('required:', s.get('required'))
        for k, v in s.get('properties', {}).items():
            print(f"  {k} ({v.get('type')}) default={v.get('default')!r}: {(v.get('description') or '')[:140]}")

def cmd_run(a):
    inp = json.load(open(a.input[1:])) if a.input.startswith('@') else json.loads(a.input)
    if not a.async_:
        items = call(f'/acts/{a.actor}/run-sync-get-dataset-items?memory={a.memory}', inp)
    else:
        run = call(f'/acts/{a.actor}/runs?memory={a.memory}', inp)['data']
        while run['status'] in ('READY', 'RUNNING'):
            time.sleep(5); run = call(f"/actor-runs/{run['id']}")['data']
        print('status:', run['status'], '| usage $', run.get('usageTotalUsd'), file=sys.stderr)
        items = call(f"/datasets/{run['defaultDatasetId']}/items?clean=true")
    s = json.dumps(items, ensure_ascii=False, indent=1)
    if a.out: open(a.out, 'w').write(s); print(f'{len(items)} items -> {a.out}', file=sys.stderr)
    else: print(s)

p = argparse.ArgumentParser(); sp = p.add_subparsers(dest='cmd', required=True)
sp.add_parser('me').set_defaults(f=cmd_me)
s = sp.add_parser('search'); s.add_argument('query'); s.add_argument('-n', type=int, default=10); s.set_defaults(f=cmd_search)
s = sp.add_parser('info'); s.add_argument('actor'); s.set_defaults(f=cmd_info)
s = sp.add_parser('run'); s.add_argument('actor'); s.add_argument('input'); s.add_argument('--memory', type=int, default=256)
s.add_argument('--async', dest='async_', action='store_true'); s.add_argument('--out'); s.set_defaults(f=cmd_run)
a = p.parse_args(); a.f(a)
