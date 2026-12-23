"""Refresh public, user-visible statistical/schedule data at a conservative rate.
Uses only the provider's published web pages (robots permits them); stops on errors.
No authenticated or undocumented endpoints, no API key, no user data.
"""
import datetime as dt, html, json, pathlib, re, subprocess, time
from html.parser import HTMLParser
from urllib.parse import urlencode
from urllib.robotparser import RobotFileParser
BASE="https://apexlegendsstatus.com"
ROOT=pathlib.Path(__file__).resolve().parent
UTC=dt.timezone.utc
def now(): return dt.datetime.now(UTC)
def get(path):
    # A single normal public-page request, no retries or bypass.
    return subprocess.check_output(["curl","--fail","--silent","--show-error","--location","--max-time","25",BASE+path],text=True)
def save(name,obj):
    p=ROOT/name; tmp=p.with_suffix(".tmp"); tmp.write_text(json.dumps(obj,ensure_ascii=False,separators=(",",":"))+"\n");tmp.replace(p)
def parse_schedule(page):
    rows=[]
    for match in re.finditer(r'<h3\b[^>]*>([^<]+)</h3>\s*<p\b[^>]*>\s*From\s*<span\b[^>]*data-tz="(\d+)"[^>]*>[^<]+</span>\s*to\s*<span\b[^>]*data-tz="(\d+)"[^>]*>',page):
        name=html.unescape(match[1]).strip(); start,end=map(int,match.groups()[1:])
        if not re.fullmatch(r"[\w'’. -]{2,64}",name) or not 900<=end-start<=86400: raise ValueError("Unexpected schedule entry")
        rows.append(dict(map=name,start=start,end=end))
    if len(rows)<2 or any(a["end"]!=b["start"] for a,b in zip(rows,rows[1:])) or not rows[0]["start"]<=now().timestamp()<rows[0]["end"]: raise ValueError("Schedule missing, stale or non-contiguous")
    return dict(source="Apex Legends Status public ranked map schedule",fetchedAt=now().isoformat(),slots=rows)
class Table(HTMLParser):
    def __init__(self):
        super().__init__();self.rows=[];self.depth=0;self.done=False;self.row=None;self.cell=None
    def handle_starttag(self,tag,attrs):
        if self.done:return
        if tag=="table":self.depth+=1
        if self.depth==1:
            if tag=="tr":self.row=[]
            if tag in ("th","td") and self.row is not None:self.cell=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if self.done:return
        if self.depth==1:
            if tag in ("td","th") and self.cell is not None and self.row is not None:self.row.append(" ".join("".join(self.cell).split()));self.cell=None
            if tag=="tr" and self.row is not None:self.rows.append(self.row);self.row=None
        if tag=="table":
            self.depth-=1
            if self.depth==0:self.done=True
def parse_rank(page):
    plain=re.sub(r"<[^>]+>"," ",page)
    head=re.search(r"Legends, Season\s+(\d+)\s+Split\s+(\d+)\s+Updated\s+(\d+\s+\w+\s+\d{4},\s+\d{2}:\d{2}\s+UTC),\s+([\d,]+)\s+ranked games",plain)
    if not head:raise ValueError("Rank heading missing")
    season,split,stamp,games=head.groups();stamp=dt.datetime.strptime(stamp,"%d %b %Y, %H:%M UTC").replace(tzinfo=UTC)
    t=Table();t.feed(page);rows=[]
    if len(t.rows)<20:raise ValueError("Rank table missing")
    # Select the published columns by name. Fail closed if the schema changes.
    hdr=t.rows[0]
    if ["Legend","Pick rate","RP impact","RP per game","RP gain","Win rate","Kills"] != [re.sub(r"\s*[▼▲]$","",v) for v in hdr[:7]]:raise ValueError("Rank table headers changed: "+str(hdr))
    maps=[x.removeprefix("Picks, ").strip() for x in hdr[7:10]]
    if maps!=["E-District","Storm Point","World's Edge"]:raise ValueError("Map columns changed: "+str(maps))
    def pct(s):
        if s.lower()=="n/a":return None
        if not re.fullmatch(r"\d+(?:\.\d+)?%",s):raise ValueError("Invalid percentage")
        x=float(s[:-1])
        if not 0<=x<=100:raise ValueError("Percentage out of range")
        return x
    for r in t.rows[1:]:
        if len(r)!=11 or not re.fullmatch(r"[\w'’ .-]{2,40}",r[0]):raise ValueError("Invalid legend")
        row=[r[0],pct(r[1]),pct(r[5]),float(r[3]),pct(r[7]),pct(r[8]),pct(r[9])]
        if any(x is None for x in (row[1],row[3],row[4],row[5],row[6])):raise ValueError("Missing primary pick data")
        rows.append(row)
    if len({r[0] for r in rows})!=len(rows):raise ValueError("Duplicate legend")
    return (season,int(split),stamp.isoformat(),dict(games=int(games.replace(",","")),rows=rows))
def main():
    # Fetch only public schedules, no key required. No requests if robots disallows.
    robots=RobotFileParser();robots.parse(get("/robots.txt").splitlines())
    if not robots.can_fetch("*",BASE+"/current-map/battle_royale/ranked"):raise RuntimeError("Public schedule disallowed")
    save("map-rotation.json",parse_schedule(get("/current-map/battle_royale/ranked")))
    cached=json.loads((ROOT/"ranked-meta.json").read_text())
    last=dt.datetime.fromisoformat(cached["date"].replace("Z","+00:00"))
    if last.date()>=now().date():return
    if not robots.can_fetch("*",BASE+"/meta"):return
    groups={}
    for rank in ["all","gold","platinum","diamond","master"]:
        time.sleep(1)
        path="/meta"+("?" + urlencode({"rank":rank}) if rank!="all" else "")
        season,split,stamp,group=parse_rank(get(path))
        if groups and (season,split,stamp)!=header:raise ValueError("Mixed ranked data versions")
        header=(season,split,stamp);groups[rank]=group
    if dt.datetime.fromisoformat(stamp)<last:raise ValueError("Stale ranked data")
    save("ranked-meta.json",dict(date=stamp,season=season,split=split,ranked=groups))
if __name__=="__main__":main()
