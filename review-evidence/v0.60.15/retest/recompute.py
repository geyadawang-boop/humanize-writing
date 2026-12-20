import json,re
from pathlib import Path
root=Path(__file__).resolve().parent
mapping=json.loads((root/'retest-mapping.json').read_text(encoding='utf-8'))
rows=[];preferences=[]
for r in (1,2):
 text=(root/f'retest-reviews/reader{r}.md').read_text(encoding='utf-8')
 for q,code,a,b,c,note in re.findall(r'(?m)^(Q[123]|V[123]|L[123]) (R\d-[QVL][123]-\d) (\d)／(\d)／(\d)：(.+)$',text):
  rows.append(dict(reviewer=r,question=q,code=code,source=mapping[str(r)][q][code],scores=[int(a),int(b),int(c)],note=note))
 for q,line in re.findall(r'(?m)^([QVL][123])首选：(.+)$',text):
  codes=re.findall(r'R\d-[QVL][123]-\d',line.split('；')[0].split('，')[0])
  preferences.append(dict(reviewer=r,question=q,sources=[mapping[str(r)][q][c] for c in codes],tie=len(codes)>1,original=line))
assert len(rows)==24 and len(preferences)==12
summary={s:dict(total=sum(sum(x['scores']) for x in rows if x['source']==s),dimensions=36) for s in 'xy'}
print(json.dumps(dict(scores=rows,preferences=preferences,totals=summary),ensure_ascii=False,indent=2))
