"""スキル本体から、メンバー配布用ZIPと .skill を作り直す: python3 tools/build_dist.py"""
import re,shutil,tempfile,zipfile
from pathlib import Path
W=Path(__file__).resolve().parent.parent; S=W/'skills'/'uai-materials-member'; D=W/'dist'
D.mkdir(exist_ok=True); tmp=tempfile.TemporaryDirectory(); T=Path(tmp.name); root=T/'U-AI教材づくり'; root.mkdir()
body=(S/'SKILL.md').read_text(encoding='utf-8').split('---\n',2)[2].strip()
def rep(a,b):
    global body
    assert a in body,a; body=body.replace(a,b)
rep('[references/writing.md](references/writing.md)','付録1'); rep('[references/output-format.md](references/output-format.md)','付録2')
body=body.replace('[references/sources.md](references/sources.md)','付録3').replace('[references/fields.md](references/fields.md)','付録4').replace('[references/media.md](references/media.md)','付録5').replace('[references/active.md](references/active.md)','付録6').replace('[references/measure.md](references/measure.md)','付録7').replace('sources.md','付録3').replace('output-format.md','付録2')
rep('このSKILL.mdと同じフォルダにある `scripts/lesson_kit.py`','配布ZIPの `.agents/skills/uai-materials-member/scripts/lesson_kit.py`')
rep('使えない環境では','このファイルだけを受け取った場合や、使えない環境では')
def app(n,f): 
    t=(S/'references'/f).read_text(encoding='utf-8').strip(); t=re.sub(r'^(#+) ',r'#\1 ',t,flags=re.M)
    return t.replace('## ',f'## 付録{n}　',1)
txt='\n\n---\n\n'.join([body]+[app(n,f) for n,f in enumerate(('writing.md','output-format.md','sources.md','fields.md','media.md','active.md','measure.md'),1)])+'\n'
for n,f in enumerate(('writing.md','output-format.md','sources.md','fields.md','media.md','active.md','measure.md'),1): txt=txt.replace('references/'+f,f'付録{n}').replace(f,f'付録{n}')
assert 'references/' not in txt
(root/'00_AIに渡す.txt').write_text(txt,encoding='utf-8'); shutil.copy(W/'tools'/'はじめにお読みください.txt',root/'はじめにお読みください.txt')
for h in ('.agents','.claude'): shutil.copytree(S,root/h/'skills'/S.name,ignore=shutil.ignore_patterns('__pycache__'))
z=D/'U-AI教材づくり.zip'
with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as o:
    for f in sorted(root.rglob('*')):
        if f.is_file(): o.write(f,f.relative_to(T).as_posix())
with zipfile.ZipFile(D/'uai-materials-member.skill','w',zipfile.ZIP_DEFLATED) as o:
    for f in sorted(S.rglob('*')):
        if f.is_file() and '__pycache__' not in f.parts: o.write(f,f.relative_to(S.parent).as_posix())
print(z); print(D/'uai-materials-member.skill')
