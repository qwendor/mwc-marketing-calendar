#!/usr/bin/env python3
"""Refresh data/report.js from the Postiz public API. Standard library only.

Reads POSTIZ_API_KEY from the environment (a repository secret). The key is never printed.
The number history lives inside data/report.js itself, so nothing outside this repo is needed:
each run pulls the last 30 days and merges them in (newer pulls win, because Google fills in
late days). Any gap shorter than 30 days repairs itself on the next good run.

Usage: refresh_report.py [--if-stale]     --if-stale: do nothing when today's report is already in.
Exit codes: 0 report written (or already current), 1 nothing written, 3 written, but one of the
smaller channels (TikTok, LinkedIn, post counts) could not be read.
"""
import datetime, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

BASE = os.environ.get('POSTIZ_API_BASE', 'https://api.postiz.com/public/v1')
KEY = os.environ.get('POSTIZ_API_KEY', '').strip()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'report.js')
PRE = 'window.MWC_REPORT='
WAIT = float(os.environ.get('RETRY_WAIT', '20'))
CENTERS = ['Richmond (Glen Allen)', 'Newport News', 'Virginia Beach']
GOOGLE = {'Phone Calls': 'calls', 'Website Clicks': 'web', 'Direction Requests': 'dirs',
          'Mobile Map Views': 'mapm', 'Desktop Map Views': 'mapd'}
POST_NAMES = {'tiktok': 'TikTok', 'x': 'X', 'linkedin-page': 'LinkedIn (MWC page)', 'gmb': 'Google Business'}


class Problem(Exception):
    pass


def get(path, **query):
    url = BASE + path + ('?' + urllib.parse.urlencode(query) if query else '')
    why = ''
    for attempt in range(3):
        if attempt:
            time.sleep(WAIT * attempt)
        try:
            req = urllib.request.Request(url, headers={'Authorization': KEY, 'Accept': 'application/json',
                                                       'User-Agent': 'daily-report/1.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Problem('Postiz refused the API key (HTTP %d). Update the POSTIZ_API_KEY secret.' % e.code)
            why = 'HTTP %d' % e.code
        except (urllib.error.URLError, OSError, ValueError) as e:
            why = type(e).__name__
    raise Problem('Postiz did not answer for %s (%s)' % (path.split('/')[1], why))


def platform(identifier):
    return 'tiktok' if identifier.startswith('tiktok') else identifier


def find(channels, name, *identifiers, text=''):
    hits = [c for c in channels if c.get('identifier') in identifiers and text in c.get('name', '')
            and not c.get('disabled')]
    if not hits:
        raise Problem('%s is not connected in Postiz' % name)
    if len(hits) > 1:
        raise Problem('%s matches more than one channel in Postiz' % name)
    return hits[0]


def metrics(channel, name, *need):
    d = get('/analytics/' + channel['id'], date='30')
    if isinstance(d, dict):
        d = d.get('output', d)
        d = d.get('analytics', []) if isinstance(d, dict) else d
    m = {x['label']: x for x in d if isinstance(x, dict) and 'label' in x}
    missing = [n for n in need if not (m.get(n) or {}).get('data')]
    if missing:
        raise Problem('%s came back without %s. It may need reconnecting in Postiz.' % (name, ', '.join(missing)))
    return m


def days(metric):
    return {p['date'][:10]: float(p['total']) for p in metric.get('data', [])}


def total(metric):
    v = metric.get('total')
    return float(metric['data'][-1]['total'] if v is None else v)


def content_mix(metric):
    for b in (metric or {}).get('breakdowns') or []:
        if b.get('label') == 'Content type':
            return {v['label']: float(v['total']) for v in b['values']}
    return None


def post_counts(today):
    first, n, seen = today.replace(day=1), {v: 0 for v in POST_NAMES.values()}, set()
    page = 0
    while True:
        d = get('/posts', startDate=first.isoformat() + 'T00:00:00.000Z',
                endDate=today.isoformat() + 'T23:59:59.000Z', page=page)
        for p in d['posts']:
            name = POST_NAMES.get(platform((p.get('integration') or {}).get('providerIdentifier', '')))
            key = (p['id'], p.get('publishDate'))
            if p.get('state') == 'PUBLISHED' and name and key not in seen:
                seen.add(key)
                n[name] += 1
        page += 1
        if not d.get('hasMore') or page > 9:
            break
    return {'month': today.strftime('%Y-%m'), 'through': today.isoformat(), 'published': n}


def main():
    today = datetime.datetime.now(ZoneInfo('America/New_York')).date()
    raw = open(OUT, encoding='utf-8').read().strip()
    if not raw.startswith(PRE):
        raise Problem('data/report.js does not look like a report')
    old = json.loads(raw[len(PRE):].rstrip(';'))
    if '--if-stale' in sys.argv and old.get('updated') == today.isoformat():
        print('Already updated today, nothing to do.')
        return 0
    if not KEY:
        raise Problem('The POSTIZ_API_KEY secret is not set yet. Add it under Settings, Secrets and variables, Actions.')
    hist = old['history']

    def merge(key, metric):
        if metric:
            hist.setdefault(key, {}).update(days(metric))

    # Instagram and the three Google profiles drive most of the page. If one fails, write nothing.
    channels = get('/integrations')
    ig = metrics(find(channels, 'Instagram', 'instagram-standalone', 'instagram'), 'Instagram', 'Reach', 'Follower Count')
    merge('ig.reach', ig['Reach'])
    merge('ig.followers', ig['Follower Count'])
    for c in CENTERS:
        g = metrics(find(channels, 'Google ' + c, 'gmb', text=c.split(' (')[0]), 'Google ' + c, *GOOGLE)
        for label, short in GOOGLE.items():
            merge('gbp.%s.%s' % (c, short), g[label])

    warn, tiktok, posts = [], old.get('tiktok') or {}, old.get('posts')
    try:
        t = metrics(find(channels, 'TikTok', 'tiktok-business', 'tiktok'), 'TikTok', 'Views')
        tiktok = {k: total(v) for k, v in t.items() if v.get('data')}
    except Problem as e:
        warn.append(str(e))
    try:
        li = metrics(find(channels, 'LinkedIn page', 'linkedin-page'), 'LinkedIn page', 'Page Views', 'Clicks')
        merge('li.pageviews', li['Page Views'])
        merge('li.clicks', li['Clicks'])
    except Problem as e:
        warn.append(str(e))
    try:
        posts = post_counts(today)
    except Problem as e:
        warn.append(str(e))

    report = {'updated': today.isoformat(), 'history': {k: dict(sorted(v.items())) for k, v in sorted(hist.items())},
              'centers': CENTERS, 'igReachMix': content_mix(ig['Reach']) or old.get('igReachMix'),
              'igViewsMix': content_mix(ig.get('Views')) or old.get('igViewsMix'), 'tiktok': tiktok, 'posts': posts}
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(PRE + json.dumps(report, separators=(',', ':')) + ';\n')
    print('Report updated for', today.isoformat())
    for w in warn:
        print('::warning::' + w + ' The old number stays on the page.')
    return 3 if warn else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Problem as e:
        print('::error::' + str(e) + ' The last good report stays on the site.')
        sys.exit(1)
