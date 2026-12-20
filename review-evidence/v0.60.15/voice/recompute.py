import json,re
from pathlib import Path
root=Path(__file__).resolve().parent
mapping=json.loads((root/'voice-mapping.json').read_text(encoding='utf-8'))
rows=[];preferences=[]
for r in (1,2):
 text=(root/f'voice-reviews/reader{r}.md').read_text(encoding='utf-8')
 for q,code,a,b,c,note in re.findall(r'(?m)^(Q[134]|V[134]|L[134]) (R\d-[QVL][134]-\d) (\d)／(\d)／(\d)：(.+)$',text):
  rows.append(dict(reviewer=r,question=q,code=code,source=mapping[str(r)][q][code],scores=[int(a),int(b),int(c)],note=note))
 for q,line in re.findall(r'(?m)^([QVL][134])首选：(.+)$',text):
  codes=re.findall(r'R\d-[QVL][134]-\d',line.split('；')[0].split('，')[0])
  preferences.append(dict(reviewer=r,question=q,sources=[mapping[str(r)][q][c] for c in codes],tie=len(codes)>1,original=line))
assert len(rows)==12 and len(preferences)==6
summary={s:dict(total=sum(sum(x['scores']) for x in rows if x['source']==s),dimensions=18) for s in 'uv'}
print(json.dumps(dict(scores=rows,preferences=preferences,totals=summary),ensure_ascii=False,indent=2))
