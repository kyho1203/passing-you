"""Bulk import reviewed annual content and music. Does not invent titles or video IDs.
CSV import: python update_catalog.py --retro retro_import.csv --music music_import.csv
Playlist import (optional): python update_catalog.py --playlist PLAYLIST_ID --slots morning,noon --moods bright,encourage --weather clear,cloud
Set YOUTUBE_API_KEY in the environment only if you have authorized access to the API.
"""
import argparse, csv, json, os, re, sys
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
ROOT=Path(__file__).resolve().parent
CATS={'음악':'music','드라마':'culture','영화':'culture','게임':'game','유행 및 문화':'culture'}
SLOTS={'morning','noon','afternoon','evening','late','dawn'}
MOODS={'bright','encourage','calm','comfort'}
WEATHER={'clear','cloud','rain','snow'}
ID=re.compile(r'^[A-Za-z0-9_-]{11}$')
def readjson(name):return json.loads((ROOT/name).read_text(encoding='utf-8'))
def write(name,value):
    p=ROOT/name; tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(value,encoding='utf-8');tmp.replace(p)
def tags(value,valid):
    result=list(dict.fromkeys(v.strip() for v in value.split(',') if v.strip()))
    if not result or not set(result)<=valid:raise ValueError(f'Invalid tags: {value}')
    return result
def https(value):
    p=urlparse(value)
    if p.scheme!='https' or not p.hostname or p.username or p.password:raise ValueError('HTTPS source URL required')
    return value
def musicrow(artist,title,vid,slots,moods,weather):
    artist,title,vid=artist.strip(),title.strip(),vid.strip()
    if not artist or not title or not ID.fullmatch(vid):raise ValueError('Missing artist/title or invalid video ID')
    return [artist,title,vid,tags(slots,SLOTS),tags(moods,MOODS),tags(weather,WEATHER)]
def csvrows(path):
    with open(path,encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def yt(method,params):
    key=os.environ.get('YOUTUBE_API_KEY','')
    if not key:raise ValueError('YOUTUBE_API_KEY is not configured. Use reviewed CSV import instead.')
    url='https://www.googleapis.com/youtube/v3/'+method+'?'+urlencode({**params,'key':key})
    # Do not print request URLs: API keys are secrets.
    try:
        with urlopen(Request(url,headers={'User-Agent':'PassingYou/12'}),timeout=15) as r:return json.load(r)
    except Exception as e:raise RuntimeError('YouTube API request failed: '+type(e).__name__) from None
def playlist_candidates(pid):
    """Create review rows; never publish automatically. Owner/channel title isn't necessarily artist."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{10,100}',pid):raise ValueError('Invalid playlist ID')
    token='';seen=set()
    for _ in range(100):
        q={'part':'snippet,contentDetails','playlistId':pid,'maxResults':50}
        if token:q['pageToken']=token
        j=yt('playlistItems',q)
        for v in j.get('items',[]):
            vid=v.get('contentDetails',{}).get('videoId','');s=v.get('snippet',{});title=s.get('title','')
            if ID.fullmatch(vid) and vid not in seen and title not in ('Private video','Deleted video',''):
                seen.add(vid);yield (s.get('videoOwnerChannelTitle',''),title,vid)
        token=j.get('nextPageToken','')
        if not token:break
def verify_video_ids(ids):
    result={}
    ids=list(dict.fromkeys(ids))
    for start in range(0,len(ids),50):
        j=yt('videos',{'part':'snippet,status,contentDetails','id':','.join(ids[start:start+50])})
        for v in j.get('items',[]):
            status=v.get('status',{});snippet=v.get('snippet',{})
            if status.get('privacyStatus')=='public':result[v['id']]={'title':snippet.get('title',''),'channel':snippet.get('channelTitle',''),'regionRestriction':v.get('contentDetails',{}).get('regionRestriction',{})}
    return result
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--retro');ap.add_argument('--music');ap.add_argument('--playlist');ap.add_argument('--slots',default='morning,noon,afternoon');ap.add_argument('--moods',default='bright');ap.add_argument('--weather',default='clear,cloud');ap.add_argument('--verify',action='store_true');a=ap.parse_args()
    music=readjson('music.json');retro=readjson('retro.json');data=retro['data'];art=retro['art'];videos=retro['videos']
    if a.playlist:
        rows=list(playlist_candidates(a.playlist));path=ROOT/'playlist_review.csv'
        with path.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f);w.writerow(['artist','title','video_id','slots','moods','weather']);w.writerows([list(r)+[a.slots,a.moods,a.weather] for r in rows])
        print(f'{len(rows)} candidates saved to playlist_review.csv; review artist/title/links/tags before importing.');return
    seen={r[2] for r in music};added_music=0;added_retro=0
    if a.music:
        for row in csvrows(a.music):
            v=musicrow(*(row[k] for k in ['artist','title','video_id','slots','moods','weather']))
            if v[2] not in seen:music.append(v);seen.add(v[2]);added_music+=1
    if a.retro:
        for row in csvrows(a.retro):
            year=int(row['year']);cat=row['category'].strip();name=row['title'].strip();desc=row['description'].strip();source=row['source'].strip();url=https(row['source_url'].strip())
            if not 2010<=year<=2100 or cat not in CATS or not all((name,desc,source)):raise ValueError(f'Invalid retrospective entry: {name}')
            image=row.get('image','').strip();vid=row.get('video_id','').strip()
            if image:
                if not re.fullmatch(r'[A-Za-z0-9_-]+',image) or not (ROOT/'assets'/f'{image}.jpg').is_file():raise ValueError(f'Missing local JPG: {image}')
                art[name]=image
            if vid:
                if cat!='음악' or not ID.fullmatch(vid):raise ValueError(f'Invalid music link: {name}')
                videos[name]='https://www.youtube.com/watch?v='+vid
            pool=data.setdefault(str(year),[])
            existing=next((r for r in pool if r[0]==cat and r[1].casefold()==name.casefold()),None)
            record=[cat,name,desc,url,CATS[cat],source]
            if existing:pool[pool.index(existing)]=record
            else:pool.append(record);added_retro+=1
    if a.verify:
        report=verify_video_ids([r[2] for r in music]+[v.split('v=')[-1] for v in videos.values() if 'v=' in v]);write('video_check.json',json.dumps(report,ensure_ascii=False,indent=2));print(f'{len(report)} public video records found. Verify title/channel/region manually; not a playback guarantee.')
    write('music.json',json.dumps(music,ensure_ascii=False,indent=2));write('music.js','const videos='+json.dumps(music,ensure_ascii=False,separators=(',',':'))+';\n')
    write('retro.json',json.dumps(retro,ensure_ascii=False,indent=2));write('retro.js','const retroData='+json.dumps(data,ensure_ascii=False,separators=(',',':'))+';\nconst retroArt='+json.dumps(art,ensure_ascii=False,separators=(',',':'))+';\nconst retroVideos='+json.dumps(videos,ensure_ascii=False,separators=(',',':'))+';\n')
    report={'music':len(music),'music_target':1500,'retro_target_per_year_category':150,'years':{y:{c:sum(r[0]==c for r in rows) for c in CATS} for y,rows in sorted(data.items())},'retro_items':sum(map(len,data.values())),'retro_named_images':len(art),'retro_direct_videos':len(videos)}
    write('catalog_report.json',json.dumps(report,ensure_ascii=False,indent=2));print(f'Added music {added_music}; retro {added_retro}. Current music {len(music)}; retro {report["retro_items"]}. See catalog_report.json.')
if __name__=='__main__':
    try:main()
    except Exception as e:print(str(e),file=sys.stderr);sys.exit(1)
