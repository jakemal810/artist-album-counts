#!/usr/bin/env python3
"""Turns MusicBrainz's weekly export into small files: each artist's studio albums, by their number on Apple Music.

    python3 build.py OUT                     downloads the newest export and streams through it
    python3 build.py OUT --from FOLDER       uses artist.tar.xz and release-group.tar.xz from a folder

A studio album is a release group that is a plain album, with a release date, and not only bootlegs, promos or cancelled ones.
"""
import collections, hashlib, json, os, re, subprocess, sys, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request

DATA = 'https://data.metabrainz.org/pub/musicbrainz/data/json-dumps/'
API = 'https://musicbrainz.org/ws/2/release-group'
AGENT = {'User-Agent': 'artist-album-counts/1.0'}
FILES = 8192  # an artist is in a/<number % FILES>.json
MANY = 150    # with more albums than this, an artist has a file to themselves: b/<number>.json
LINK = re.compile(r'apple\.com/(?:.*?/)?artist/(?:[^/]+/)?(?:id)?(\d+)')
UNOFFICIAL = {'Bootleg', 'Promotion', 'Cancelled'}


def fetch(url, tries=8):
    for n in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=60).read()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if n == tries - 1: raise
            time.sleep(5 * (n + 1))


def lines(name, folder, stamp):
    """Every record in one file of the export, as bytes. The whole file has to match its checksum by the end."""
    sums = open(f'{folder}/SHA256SUMS', 'rb').read() if folder else fetch(f'{DATA}{stamp}/SHA256SUMS')
    want = next(l.split()[0] for l in sums.decode().splitlines() if l.endswith(f'*{name}.tar.xz'))
    source = ['cat', f'{folder}/{name}.tar.xz'] if folder else ['curl', '-sSfL', '--retry', '5', f'{DATA}{stamp}/{name}.tar.xz']
    get = subprocess.Popen(source, stdout=subprocess.PIPE)
    unpack = subprocess.Popen(['xz', '-dc', '-T0'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    tar = subprocess.Popen(['tar', '-xOf', '-', f'mbdump/{name}'], stdin=unpack.stdout, stdout=subprocess.PIPE)
    unpack.stdout.close()
    seen = hashlib.sha256()

    def pump():
        while chunk := get.stdout.read(1 << 20):
            seen.update(chunk)
            try: unpack.stdin.write(chunk)
            except BrokenPipeError: pass
        try: unpack.stdin.close()
        except BrokenPipeError: pass
    t = threading.Thread(target=pump); t.start()
    yield from tar.stdout
    t.join()
    if get.wait() or seen.hexdigest() != want: raise SystemExit(f'{name}: the download is incomplete or damaged')
    if unpack.wait() or tar.wait(): raise SystemExit(f'{name}: could not be unpacked')


def unofficial():
    """Release groups that only exist as bootlegs, promos or cancelled ones. The export doesn't say, so this asks the search."""
    base = 'primarytype:album AND -secondarytype:* AND (status:bootleg OR status:promotion OR status:cancelled) AND -status:official'

    def ask(q, offset):
        url = f'{API}?query={urllib.parse.quote(q)}&limit=100&offset={offset}&fmt=json'
        for _ in range(300):
            time.sleep(1.1)  # MusicBrainz allows one request a second
            try: return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=30))
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504): raise
            except (urllib.error.URLError, TimeoutError, ConnectionError): pass
        raise SystemExit('MusicBrainz stayed busy')
    out, year = set(), time.gmtime().tm_year
    spans = [('1000', '1969')] + [(str(y), str(y)) for y in range(1970, year + 1)]
    while spans:
        lo, hi = spans.pop(0)
        q = f'{base} AND firstreleasedate:' + (lo if lo == hi else f'[{lo} TO {hi}]')
        d = ask(q, 0); found = d['release-groups']
        if d['count'] > 500 and len(lo) == 4 and lo == hi:  # the search stops at 500 results
            spans = [(f'{lo}-{m:02}', f'{lo}-{m:02}-31') for m in range(1, 13)] + spans
        while len(found) < min(d['count'], 500):
            more = ask(q, len(found))['release-groups']
            if not more: break
            found += more
        out |= {g['id'] for g in found if g.get('releases') and all(r.get('status') in UNOFFICIAL for r in g['releases'])}
    return out


def artists(rows):
    """Who each Apple number is. Several artists on one page settle nothing, unless they share a name and MusicBrainz links them to each other:
    Alice Cooper the band and Alice Cooper the singer are one artist at Apple. Then all of them are returned."""
    who, name, knows = collections.defaultdict(set), {}, collections.defaultdict(set)
    for row in rows:
        if b'apple.com' not in row: continue
        a = json.loads(row)
        for r in a.get('relations') or []:
            if r.get('ended'): continue
            m = LINK.search((r.get('url') or {}).get('resource') or '')
            if m: who[int(m[1])].add(a['id']); name[a['id']] = a['name']
            other = r.get('artist')
            if other: knows[a['id']].add(other if isinstance(other, str) else other['id'])
    out, left = {}, 0
    for n, ids in who.items():
        one = next(iter(ids))
        if len(ids) == 1 or all(name[i] == name[one] and (i == one or i in knows[one] or one in knows[i]) for i in ids): out[n] = sorted(ids)
        else: left += 1
    return out, name, left


def key(name):
    """A name's letters and digits, without accents or capitals."""
    return ''.join(c for c in unicodedata.normalize('NFKD', name).lower() if c.isalnum())


def place(name):
    """The file a name is in: FNV-1a, as it's the same few lines in any language."""
    h = 2166136261
    for b in name.encode(): h = (h ^ b) * 16777619 & 0xffffffff
    return h % FILES


def albums(rows, skip):
    out, name = collections.defaultdict(list), {}
    for row in rows:
        if b'"Album"' not in row: continue
        g = json.loads(row)
        if g.get('primary-type') != 'Album' or g.get('secondary-types') or not g.get('first-release-date') or g['id'] in skip: continue
        by = [(c['artist']['id'], c['artist']['name']) for c in g.get('artist-credit') or []]
        for i, n in dict(by).items(): out[i].append((g['id'], g['title'], g['first-release-date'], g.get('disambiguation') or '', by)); name[i] = n
    return out, name


def write(folder, people, name, made, called, skip, stamp):
    number = {}
    for n, ids in people.items():
        for i in ids: number[i] = min(n, number.get(i, n))
    size = 0

    def rows(ids):
        found = {x[0]: x for i in ids for x in made.get(i, [])}
        for g, title, date, note, by in sorted(found.values(), key=lambda x: (x[2], x[1], x[0])):
            row, alone = [g, title, date], len(by) == 1 and by[0][0] == ids[0]
            if note or not alone: row.append(note)
            if not alone: row.append([[ids[0], name.get(ids[0], b), number.get(a, 0)] if a in ids else [a, b, number.get(a, 0)] for a, b in by])
            yield row

    def save(path, what):
        nonlocal size
        body = json.dumps(what, ensure_ascii=False, separators=(',', ':')).encode(); size += len(body)
        with open(f'{folder}/{path}.json', 'wb') as f: f.write(body)
    for d in 'abn': os.makedirs(f'{folder}/{d}', exist_ok=True)
    files, own = collections.defaultdict(dict), 0
    for n, ids in people.items():
        ids = sorted(ids, key=lambda i: (-len(made.get(i, [])), i))
        x = {'id': ids[0], 'name': name[ids[0]], 'albums': list(rows(ids))}
        if len(x['albums']) > MANY: save(f'b/{n}', x); del x['albums']; own += 1
        files[n % FILES][str(n)] = x
    for k in range(FILES): save(f'a/{k}', files.get(k, {}))
    # Artists Apple's numbers don't lead to, by name.
    names, unlinked = collections.defaultdict(lambda: collections.defaultdict(list)), 0
    for i, list_ in made.items():
        k = key(called[i])
        if i in number or not k or len(list_) > MANY: continue
        names[place(k)][k].append({'id': i, 'name': called[i], 'albums': list(rows([i]))}); unlinked += 1
    for k in range(FILES): save(f'n/{k}', names.get(k, {}))
    with open(f'{folder}/unofficial.json', 'w') as f: json.dump(sorted(skip), f)
    status = {'export': stamp, 'artists': len(people), 'with albums': sum(any(made.get(i) for i in ids) for ids in people.values()), 'by name': unlinked, 'with a file of their own': own,
              'albums': len({x[0] for v in made.values() for x in v}), 'megabytes': round(size / 1e6)}
    with open(f'{folder}/status.json', 'w') as f: json.dump(status, f, indent=1)
    return status


def main():
    out = sys.argv[1]; folder = sys.argv[sys.argv.index('--from') + 1] if '--from' in sys.argv else None
    stamp = open(f'{folder}/LATEST').read().strip() if folder else fetch(DATA + 'LATEST').decode().strip()
    known = sys.argv[sys.argv.index('--unofficial') + 1] if '--unofficial' in sys.argv else None
    skip = set(json.load(open(known))) if known else unofficial()
    print(len(skip), 'albums that never came out officially', flush=True)
    people, name, shared = artists(lines('artist', folder, stamp))
    print(len(people), 'artists on Apple Music;', shared, 'numbers shared by several left out', flush=True)
    made, called = albums(lines('release-group', folder, stamp), skip)
    print(write(out, people, name, made, called, skip, stamp))


if __name__ == '__main__': main()
