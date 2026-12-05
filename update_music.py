import json,re
from pathlib import Path
root=Path(__file__).resolve().parent
songs=json.loads((root/'music.json').read_text(encoding='utf-8'))
seen=set()
for i,row in enumerate(songs,1):
    if not isinstance(row,list) or len(row)!=6 or not all(isinstance(x,str) and x.strip() for x in row[:3]) or not re.fullmatch(r'[A-Za-z0-9_-]{11}',row[2]):raise ValueError(f'Invalid music row {i}')
    if row[2] in seen:raise ValueError(f'Duplicate video: row {i}')
    seen.add(row[2])
    for tags,allowed in zip(row[3:],[{'morning','noon','afternoon','evening','late','dawn'},{'bright','encourage','calm','comfort'},{'clear','cloud','rain','snow'}]):
        if not isinstance(tags,list) or not tags or not set(tags)<=allowed:raise ValueError(f'Invalid tags: row {i}')
(root/'music.js').write_text('const videos='+json.dumps(songs,ensure_ascii=False,separators=(',',':'))+';\n',encoding='utf-8')
print(f'{len(songs)} tracks loaded; ID format checked, playback not verified.')
