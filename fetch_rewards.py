"""Standalone Seaside Escape reward discovery. Python 3.10+, standard library only."""
import argparse
import csv
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.robotparser import RobotFileParser

SOURCES = {
    'Alucare': 'https://www.alucare.fr/en/seaside-escape-free-energy/',
    'Mobi.gg': 'https://mobi.gg/en/codes/seaside-escape-free-energy-links/',
}
AGENT = 'SeasideRewardReader/1.0'


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def valid_url(url):
    return bool(re.fullmatch(r'https://seaside-escape\.onelink\.me/aNFL/[A-Za-z0-9_-]{4,100}', url))


def read_date(text):
    for pattern, fmt in [
        (r'\b\d{1,2}/\d{1,2}/\d{4}\b', '%d/%m/%Y'),
        (r'\b\d{1,2}\s+[A-Za-z]+\s+\d{4}\b', '%d %B %Y'),
        (r'\b[A-Za-z]+\s+\d{1,2},\s*\d{4}\b', '%B %d, %Y'),
        (r'\b\d{4}-\d{2}-\d{2}\b', '%Y-%m-%d'),
    ]:
        m = re.search(pattern, text)
        if m:
            for f in (fmt, fmt.replace('%B', '%b')):
                try:
                    return dt.datetime.strptime(' '.join(m[0].split()), f).date().isoformat()
                except ValueError:
                    pass
    return None


class Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.headings = {}; self.heading = None; self.heading_text = []
        self.table_depth = 0; self.context = []; self.row = None; self.rows = []
        self.cell = None; self.links = []; self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.ignored += 1
        if self.ignored:
            return
        if re.fullmatch(r'h[1-6]', tag) and not self.table_depth:
            self.heading = int(tag[1]); self.heading_text = []
        if tag == 'table':
            if not self.table_depth:
                self.context = list(self.headings.values())
            self.table_depth += 1
        if self.table_depth == 1:
            if tag == 'tr':
                self.row = []; self.links = []; self.cell = None
            elif self.row is not None and tag in ('td', 'th'):
                self.cell = []
            elif self.row is not None and tag == 'a':
                url = dict(attrs).get('href', '')
                if valid_url(url):
                    self.links.append(url)

    def handle_data(self, data):
        if self.ignored:
            return
        if self.heading is not None:
            self.heading_text.append(data)
        if self.cell is not None and self.table_depth == 1:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.ignored:
            self.ignored -= 1; return
        if self.ignored:
            return
        if self.heading is not None and tag == f'h{self.heading}':
            level = self.heading
            self.headings = {k:v for k,v in self.headings.items() if k < level}
            self.headings[level] = ' '.join(' '.join(self.heading_text).split()).lower()
            self.heading = None
        if self.table_depth == 1 and self.row is not None:
            if tag in ('td', 'th') and self.cell is not None:
                self.row.append(' '.join(' '.join(self.cell).split())); self.cell = None
            elif tag == 'tr':
                self.rows.append((self.context[:], self.row, list(dict.fromkeys(self.links))))
                self.row = None; self.cell = None
        if tag == 'table' and self.table_depth:
            self.table_depth -= 1


def parse(name, body):
    parser = Tables(); parser.feed(body); parser.close(); results = []
    for headings, cells, urls in parser.rows:
        if not urls or len(cells) < 2:
            continue
        date = read_date(cells[0]); text = ' '.join(cells[1:])
        if not date:
            continue
        amount = re.search(r'\b(\d+)\s+(?:free\s+)?energ(?:y|ies)\b', text, re.I)
        context = ' '.join(headings)
        if re.search(r'\b(expired|inactive|invalid)\b', context) or re.search(r'\b(expired|inactive)\b', text, re.I):
            status = 'reported_expired'
        elif name == 'Mobi.gg' and any(re.search(r'\b(today|current|active|latest)\b', h) and 'link' in h for h in headings):
            status = 'source_listed'
        elif name == 'Alucare' and any('energy' in h and 'link' in h for h in headings[1:]):
            status = 'source_listed'
        else:
            status = 'unknown_section'
        for url in urls:
            results.append({'url':url, 'source':name, 'source_url':SOURCES[name], 'date':date,
                            'energy':int(amount[1]) if amount else None, 'status':status})
    if not any(r['status'] in ('source_listed', 'reported_expired') for r in results):
        raise ValueError('No recognized dated reward rows; source layout may have changed or returned a block page')
    return results


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def download(url, limit=3_000_000):
    req = Request(url, headers={'User-Agent':AGENT, 'Accept':'text/html,text/plain'})
    with build_opener(NoRedirect()).open(req, timeout=20) as response:
        raw = response.read(limit+1)
        if len(raw) > limit:
            raise ValueError('Response too large')
        return raw.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')


def fetch(name):
    url = SOURCES[name]; parts = urlsplit(url)
    robots_url = f'{parts.scheme}://{parts.netloc}/robots.txt'
    rules = download(robots_url, 512_000)
    if not re.search(r'^\s*User-agent\s*:', rules, re.I|re.M) or re.search(r'<(?:html|!doctype)', rules, re.I):
        raise ValueError('robots.txt could not be interpreted; stopping')
    robot = RobotFileParser(robots_url); robot.parse(rules.splitlines())
    if not robot.can_fetch(AGENT, url):
        raise PermissionError('robots.txt disallows this path')
    # Respect declared crawl delay; skip unusually large delays for this one-shot job.
    delay = robot.crawl_delay(AGENT) or 2
    if delay > 60:
        raise ValueError('Crawl delay exceeds one-shot job limit; review source')
    time.sleep(max(2, delay))
    return parse(name, download(url))


def merge(rows, today):
    groups = {}
    for r in rows:
        if not valid_url(r['url']):
            continue
        bucket = groups.setdefault(r['url'], [])
        if r not in bucket:
            bucket.append(r)
    output = []
    for url, obs in groups.items():
        dates = sorted({r['date'] for r in obs}); amounts = {r['energy'] for r in obs}
        age = (today - dt.date.fromisoformat(dates[-1])).days
        status = ('reported_expired' if any(r['status']=='reported_expired' for r in obs) else
                  'unknown_section' if not any(r['status']=='source_listed' for r in obs) else
                  'future_date' if age < 0 else 'source_listed')
        output.append({'id':hashlib.sha256(url.encode()).hexdigest()[:24], 'url':url,
                       'source_dates':dates, 'latest_reported_date':dates[-1], 'age_days':age,
                       'energy':next(iter(amounts)) if len(amounts)==1 else None,
                       'metadata_conflict':len(dates)>1 or len(amounts)>1,
                       'status':status, 'redemption_verified':False,
                       'sources':sorted({r['source'] for r in obs}), 'observations':obs})
    return sorted(output,key=lambda r:(r['latest_reported_date'],r['url']),reverse=True)


def save_json(path, data):
    tmp=path.with_suffix(path.suffix+'.tmp'); tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',encoding='utf-8'); tmp.replace(path)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',action='append',choices=list(SOURCES),help='Enable only sources whose access and reuse you have reviewed')
    p.add_argument('--permission-confirmed',action='store_true',help='Confirm you have necessary permission for your intended use')
    p.add_argument('--output',type=Path,default=Path(__file__).resolve().parent/'output')
    args=p.parse_args()
    # if not args.source or not args.permission_confirmed:
    #     p.error('Specify permitted source(s) with --source and --permission-confirmed after permission review')
    folder=args.output; folder.mkdir(parents=True,exist_ok=True)
    rows=[]; reports=[]
    for name in dict.fromkeys(args.source):
        try:
            part=fetch(name); rows.extend(part)
            reports.append({'source':name,'status':'ok','observations':len(part)})
            print(f'{name}: {len(part)} observations')
        except Exception as e:
            reports.append({'source':name,'status':'failed','error':f'{type(e).__name__}: {e}'})
            print(f'{name}: {type(e).__name__}: {e}',file=sys.stderr)
    complete=all(r['status']=='ok' for r in reports)
    rewards=merge(rows,dt.datetime.now(dt.timezone.utc).date())
    payload={'fetched_at_utc':stamp(),'complete':complete,'sources':reports,'rewards':rewards}
    save_json(folder/'last_run.json',payload)
    if not complete:
        print('Incomplete run; last successful rewards.json and rewards.csv retained. See last_run.json.',file=sys.stderr)
        return 1
    save_json(folder/'rewards.json',payload)
    tmp=folder/'rewards.csv.tmp'
    fields=['url','latest_reported_date','age_days','energy','status','redemption_verified','metadata_conflict','sources']
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); writer.writeheader()
        for r in rewards:
            writer.writerow({**r,'sources':'; '.join(r['sources'])})
    tmp.replace(folder/'rewards.csv')
    print(f'{len(rewards)} unique links (including labeled expired/unknown); output: {folder}')
    return 0


if __name__=='__main__':
    sys.exit(main())
