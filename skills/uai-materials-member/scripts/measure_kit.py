#!/usr/bin/env python3
"""測定データから、教材の効果を確かめる道具一式を作る。

  python3 measure_kit.py check 測定.json --lesson 教材の親フォルダ
  python3 measure_kit.py build 測定.json --lesson 教材の親フォルダ [--no-pdf]

親フォルダの materials/ に作るもの
  効果テスト.html            受講前・直後・後日の3回使うテスト（通信なし）
  講師用/集計と採点.html      結果の取りこみ、名前を隠した採点、レポート（通信なし）
  講師用/紙のテスト.pdf       端末を使えない人のための問題と答え
  講師用/測定データ.json
終了コード: 0=成功 / 1=エラーあり / 2=使い方の誤り
"""
import argparse
import hashlib
import json
import random
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import active_kit as ak  # noqa: E402
import lesson_kit as kit  # noqa: E402

E = kit.esc_br
FORMS = "ABC"
KANA = "アイウエ"
TOP = {"color", "pass", "share", "delay", "goals", "items", "task", "use"}


# ---------- 検品 ----------

def check(d, lesson, rep):
    c = ak.Check(d, lesson, None, rep)
    ids = c.ids
    if set(d) - TOP:
        rep.error(f"使えない項目があります（{'、'.join(sorted(set(d) - TOP))}）")
    if d.get("color", "teal") not in ak.COLORS:
        rep.error(f"color は {'・'.join(ak.COLORS)} のいずれかにしてください")
    for key in ("pass", "share"):
        if type(d.get(key)) is not int or not 1 <= d[key] <= 100:
            rep.error(f"{key} は1〜100の数字（％）にしてください")
    c.text(d.get("delay"), "delay（3回目の時期）", 10)
    c.texts(d.get("goals"), "goals", 1, 4, 50)
    c.text(d.get("use"), "use（後日に聞く、使ったかの質問）", 80)
    goals = len(d["goals"]) if isinstance(d.get("goals"), list) else 0
    known = {kit.squash(s) for s in kit.lesson_strings(lesson)}
    per_goal, longest, choices, seen = {}, 0, 0, set()
    for at, it in c.dicts(d.get("items"), "items", 4, 12, ("goal", "section", "skill", "forms")):
        if type(it["goal"]) is not int or not 1 <= it["goal"] <= goals:
            rep.error(f"{at}: goal は1〜{goals}の番号にしてください")
        per_goal[it["goal"] if type(it["goal"]) is int else 0] = per_goal.get(it["goal"] if type(it["goal"]) is int else 0, 0) + 1
        if it["section"] not in ids:
            rep.error(f"{at}: section「{it['section']}」は教材にありません")
        c.text(it["skill"], f"{at} の skill", 40)
        kinds = set()
        for fat, f in c.dicts(it["forms"], f"{at} の forms", 3, 3, ("q", "why"), ("correct", "wrong", "answers", "unit")):
            c.text(f["q"], f"{fat} の q", 220)
            c.text(f["why"], f"{fat} の why", 160)
            if kit.is_text(f["q"]):
                key = kit.squash(f["q"] + str(f.get("correct", "")))
                if key in seen:
                    rep.error(f"{fat}: 同じ問題があります")
                seen.add(key)
                if any(kit.squash(f["q"]) in k for k in known):
                    rep.warn(f"{fat}: 教材と同じ問題です。覚えた答えで正解できるので、場面を変えてください")
            if "answers" in f:
                kinds.add("fill")
                if "correct" in f or "wrong" in f:
                    rep.error(f"{fat}: answers と correct は、どちらか一つにしてください")
                c.texts(f["answers"], f"{fat} の answers", 1, 8, 30)
            elif "correct" in f and "wrong" in f:
                kinds.add("choose")
                c.text(f["correct"], f"{fat} の correct", 80)
                c.texts(f["wrong"], f"{fat} の wrong", 2, 3, 80)
                if kit.is_text(f["correct"]) and isinstance(f["wrong"], list) and all(kit.is_text(w) for w in f["wrong"]):
                    if len({kit.squash(x) for x in [f["correct"], *f["wrong"]]}) != 1 + len(f["wrong"]):
                        rep.error(f"{fat}: 同じ選択肢があります")
                    choices += 1
                    longest += all(len(f["correct"]) > len(w) for w in f["wrong"])
            else:
                rep.error(f"{fat}: correct と wrong（選ぶ問題）か、answers（書く問題）が必要です")
        if len(kinds) > 1:
            rep.error(f"{at}: 3つの forms は、同じ答え方にそろえてください")
    if choices and longest / choices > 0.4:
        rep.warn(f"選択肢{choices}問のうち{longest}問で、正解がいちばん長い文です。長さで当てられないようにしてください")
    for n in range(1, goals + 1):
        if n not in per_goal:
            rep.error(f"ゴール{n}を測る問題がありません")
        elif per_goal[n] < 2:
            rep.warn(f"ゴール{n}の問題が1問だけです。2問以上あると、結果が安定します")
    if "task" in d:
        for at, t in c.dicts([d["task"]], "task", 1, 1, ("title", "minutes", "forms", "rubric")):
            c.text(t["title"], "task の title", 30)
            if type(t["minutes"]) is not int or not 1 <= t["minutes"] <= 60:
                rep.error("task の minutes は1〜60にしてください")
            for fat, f in c.dicts(t["forms"], "task の forms", 3, 3, ("prompt", "sample")):
                c.text(f["prompt"], f"{fat} の prompt", 400)
                c.text(f["sample"], f"{fat} の sample", 700)
            for rat, r in c.dicts(t["rubric"], "task の rubric", 3, 8, ("item", "levels")):
                c.text(r["item"], f"{rat} の item", 50)
                c.texts(r["levels"], f"{rat} の levels", 3, 3, 60)
    else:
        rep.warn("task（実際にやってみる課題）がありません。選ぶ問題だけでは、実際にできるかは分かりません。要確認")
    flat = json.dumps(d, ensure_ascii=False)
    for word in (kit.PENDING, kit.FILL_IN):
        if word in flat:
            rep.error(f"「{word}」は入れません。言いかえてください")


def compiled(d, lesson, base):
    """選択肢を混ぜ、正解の位置を散らした、画面と紙で共通の形にする。"""
    test = hashlib.sha256((base.name + json.dumps(d, ensure_ascii=False, sort_keys=True)).encode()).hexdigest()[:10]
    items, turn = [], 0
    for i, it in enumerate(d["items"]):
        forms = []
        for k, f in enumerate(it["forms"]):
            x = {"q": f["q"], "why": f["why"]}
            if "answers" in f:
                x.update(answers=f["answers"], unit=f.get("unit", ""))
            else:
                rest = list(f["wrong"])
                random.Random(f"{test}{i}{k}").shuffle(rest)
                pos = (turn * 3 + k * 2 + i) % (len(rest) + 1)
                turn += 1
                x.update(options=rest[:pos] + [f["correct"]] + rest[pos:], ok=pos)
            forms.append(x)
        items.append({"goal": it["goal"], "skill": it["skill"], "forms": forms})
    return {"test": test, "course": lesson["phase_title"], "title": lesson["title"], "no": lesson["lesson_no"],
            "goals": d["goals"], "items": items, "task": d.get("task"), "use": d["use"],
            "times": ["受講前", "直後", d["delay"]], "pass": d["pass"], "share": d["share"]}


def embed(value):
    text = json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")
    return f'<script type="application/json" id="data">{text}</script>'


# ---------- 画面の共通部品 ----------

SCREEN = """
body{background:#f3f6f7}header{background:var(--c);color:#fff;padding:26px 20px}.in{max-width:820px;margin:0 auto}
h1{font-size:1.5rem;line-height:1.4}main{padding:24px 16px 56px}
.card{background:#fff;border-radius:14px;box-shadow:0 4px 18px #1f2a3317;padding:24px;margin-bottom:18px}
h2{font-size:1.25rem;line-height:1.5;margin-bottom:8px}h3{font-size:1.05rem;margin:16px 0 6px}
.small{font-size:.9rem;color:#4d5b65}.q{font-weight:700;white-space:pre-line}.pre{white-space:pre-wrap;background:#f6f8f9;border-radius:10px;padding:14px}
button,select{font:inherit;min-height:46px;border-radius:10px;border:2px solid #b9c5cb;background:#fff;color:inherit;padding:6px 16px}
button{cursor:pointer}button:hover{border-color:var(--c)}:focus-visible{outline:3px solid #d97706;outline-offset:2px}
.main{background:var(--c);border-color:var(--c);color:#fff;font-weight:700}[aria-pressed=true]{background:var(--c);border-color:var(--c);color:#fff;font-weight:700}
input[type=text],input[type=number],textarea{font:inherit;border:2px solid #b9c5cb;border-radius:10px;padding:10px 12px;background:#fff;color:inherit;max-width:100%}
textarea{width:100%;min-height:200px}.row{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px;align-items:center}
label.opt{display:flex;gap:12px;align-items:flex-start;border:2px solid #d8dfe3;border-radius:10px;padding:10px 14px;margin:8px 0;cursor:pointer}
label.opt:has(input:checked){border-color:var(--c);background:var(--t)}label.opt input{width:20px;height:20px;margin-top:4px;flex:none;accent-color:var(--c)}
fieldset{border:0;padding:0;margin:0}legend{padding:0}.scale{display:flex;gap:8px;flex-wrap:wrap}.scale button{min-width:52px}
.msg{border-left:6px solid var(--c);background:var(--t);border-radius:0 10px 10px 0;padding:12px 16px;margin:12px 0}.bad{border-color:#b3392c;background:#fcefed}.good{border-color:#1f7a4a;background:#e9f6ee}
[hidden]{display:none!important}@media(max-width:520px){.card{padding:20px 16px}}
"""

HELP = r"""
function el(t,c,x){var e=document.createElement(t);if(c){e.className=c;}if(x!==undefined&&x!==null){e.textContent=x;}return e;}
function btn(x,c,f){var b=el('button',c,x);b.type='button';b.onclick=f;return b;}
function norm(s){return String(s).normalize('NFKC').replace(/[\s,、。]/g,'').toLowerCase();}
function right(f,a){if(a===null||a===undefined){return 0;}if(f.options){return a===f.ok?1:0;}var u=norm(f.unit||''),v=norm(a);if(u&&v.endsWith(u)){v=v.slice(0,-u.length);}
  return f.answers.some(function(x){return norm(x)===v;})?1:0;}
function formOf(id,w){return ((id-1)%3+w)%3;}
function save(name,text,type){var a=el('a');a.href=URL.createObjectURL(new Blob([text],{type:type}));a.download=name;document.body.append(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(a.href);},9000);}
var D=JSON.parse(document.getElementById('data').textContent),app=document.getElementById('app');
"""

TEST_JS = HELP + r"""
(function(){
var S=null,dirty=false;window.addEventListener('beforeunload',function(e){if(dirty){e.preventDefault();e.returnValue='';}});
function show(cards){app.textContent='';cards.forEach(function(c){app.append(c);});window.scrollTo({top:0,behavior:'instant'});var h=app.querySelector('h2');if(h){h.tabIndex=-1;h.focus({preventScroll:true});}}
function card(t){var c=el('section','card');if(t){c.append(el('h2','',t));}return c;}
function start(){var c=card('はじめに');c.append(el('p','','いまの力を知るためのテストです。成績や評価には使いません。分からない問題は、「まだ分からない」を選んでください。当てずっぽうで答えるより、教材を良くする役に立ちます。'));
  var l=el('label','','受講番号（名前は書きません）');l.htmlFor='id';var h=el('h3');h.append(l);c.append(h);var i=el('input');i.type='number';i.id='id';i.min=1;i.max=999;i.inputMode='numeric';c.append(i);
  c.append(el('h3','','いつのテストですか'));var r=el('div','row'),w=null;D.times.forEach(function(t,k){var b=btn(t,'',function(){w=k;r.querySelectorAll('button').forEach(function(x){x.setAttribute('aria-pressed',x===b);});});b.setAttribute('aria-pressed',false);r.append(b);});c.append(r);
  var m=el('p','msg bad');m.hidden=true;m.setAttribute('role','alert');c.append(m);c.addEventListener('input',function(){m.hidden=true;});r.addEventListener('click',function(){m.hidden=true;});var a=el('div','row');a.append(btn('始める','main',function(){var n=Number(i.value);
    if(!Number.isInteger(n)||n<1||n>999){m.textContent='受講番号を、1〜999の数字で入れてください。';m.hidden=false;return;}if(w===null){m.textContent='いつのテストかを選んでください。';m.hidden=false;return;}
    S={v:1,test:D.test,id:n,when:w,form:formOf(n,w),answers:D.items.map(function(){return null;}),conf:D.goals.map(function(){return null;}),task:'',use:null,useNote:'',clear:null,note:''};dirty=true;items();}));c.append(a);show([c]);}
function items(){var cs=D.items.map(function(it,i){var f=it.forms[S.form],c=el('section','card'),fs=el('fieldset'),g=el('legend','q','問'+(i+1)+'　'+f.q);fs.append(g);
    if(f.options){f.options.concat(['まだ分からない']).forEach(function(o,k){var l=el('label','opt'),r=el('input');r.type='radio';r.name='q'+i;r.onchange=function(){S.answers[i]=k<f.options.length?k:'x';c.classList.remove('miss');};l.append(r,el('span','',o));fs.append(l);});}
    else{var t=el('input');t.type='text';t.autocomplete='off';t.setAttribute('aria-label','問'+(i+1)+'の答え');t.oninput=function(){S.answers[i]=t.value.trim()||null;if(t.value){d.checked=false;}};var row=el('div','row');row.append(t,el('span','',f.unit));fs.append(row);
      var l2=el('label','opt'),d=el('input');d.type='checkbox';d.onchange=function(){if(d.checked){t.value='';S.answers[i]='x';}else{S.answers[i]=null;}};l2.append(d,el('span','','まだ分からない'));fs.append(l2);}
    c.append(fs);return c;});
  var top=card(D.times[S.when]+'のテスト');top.append(el('p','','全部で'+D.items.length+'問です。教材やメモは見ずに答えてください。'));
  var end=el('section','card'),m=el('p','msg bad');m.hidden=true;m.setAttribute('role','alert');end.append(m,btn('次へ進む','main',function(){var miss=S.answers.map(function(a,i){return a===null?i:-1;}).filter(function(i){return i>=0;});
    if(miss.length){m.textContent='まだ答えていない問題があります：'+miss.map(function(i){return '問'+(i+1);}).join('、')+'。分からないときは「まだ分からない」を選んでください。';m.hidden=false;cs[miss[0]].scrollIntoView({block:'center'});return;}
    if(D.task){task();}else{conf();}}));show([top].concat(cs,[end]));}
function task(){var c=card(D.task.title);c.append(el('p','small','目安は'+D.task.minutes+'分です。教材は見ずに、いまの力で書いてください。'));c.append(el('p','q',D.task.forms[S.form].prompt));var t=el('textarea');t.setAttribute('aria-label','課題の答え');t.style.marginTop='12px';t.oninput=function(){S.task=t.value;};c.append(t);
  c.append(el('p','small','本当の名前や、社外に出せない情報は書かないでください。'));var r=el('div','row'),ask=false,m=el('p','msg');m.hidden=true;c.append(m);r.append(btn('次へ進む','main',function(){if(!S.task.trim()&&!ask){ask=true;m.textContent='まだ何も書いていません。書けないときは、もう一度「次へ進む」を押してください。';m.hidden=false;return;}conf();}));c.append(r);show([c]);}
function scale(q,lab,set){var d=el('div');d.append(el('h3','',q));var s=el('div','scale');lab.forEach(function(x,k){var b=btn(x,'',function(){set(k+1);s.querySelectorAll('button').forEach(function(y){y.setAttribute('aria-pressed',y===b);});});b.setAttribute('aria-pressed',false);s.append(b);});d.append(s);return d;}
function conf(){var c=card('いまの自信');c.append(el('p','small','1＝まったく自信がない、5＝とても自信がある'));D.goals.forEach(function(g,i){c.append(scale(g,['1','2','3','4','5'],function(v){S.conf[i]=v;}));});
  if(S.when===1){c.append(scale('教材は分かりやすかったですか',['1','2','3','4','5'],function(v){S.clear=v;}));}
  if(S.when===2){c.append(scale(D.use,['使った','使う場面がなかった','場面はあったが使えなかった'],function(v){S.use=v;}));}
  if(S.when>0){var l=el('label','',S.when===1?'分かりにくかった所、良かった所（任意）':'どんな場面で使いましたか。使えなかった理由は何ですか（任意）');l.htmlFor='nt';var h=el('h3');h.append(l);c.append(h);var t=el('textarea');t.id='nt';t.style.minHeight='90px';t.oninput=function(){S.note=t.value;};c.append(t);}
  var m=el('p','msg bad');m.hidden=true;m.setAttribute('role','alert');c.append(m);var r=el('div','row');r.append(btn('終える','main',function(){if(S.conf.indexOf(null)>=0||(S.when===1&&!S.clear)||(S.when===2&&!S.use)){m.textContent='まだ選んでいない質問があります。';m.hidden=false;return;}done();}));c.append(r);show([c]);}
function done(){S.at=new Date().toISOString().slice(0,10);var c=card('おつかれさまでした。結果を送りましょう'),id=('00'+S.id).slice(-3),text=JSON.stringify(S);
  c.append(el('p','','結果は、まだどこにも送られていません。下のどちらかで保存し、講師に渡してください。'));var r=el('div','row'),m=el('p','msg');m.hidden=true;m.setAttribute('role','status');
  r.append(btn('結果のファイルを保存する','main',function(){save('結果_'+id+'_'+D.times[S.when]+'.json',text,'application/json');dirty=false;m.textContent='保存しました。「ダウンロード」の中のファイルを、講師に渡してください。';m.hidden=false;}));
  r.append(btn('結果をコピーする','',function(){var ok=function(){dirty=false;m.textContent='コピーしました。メールやチャットに貼り付けて、講師に送ってください。';m.hidden=false;};var ng=function(){box.hidden=false;box.focus();box.select();m.textContent='自動でコピーできませんでした。下の文字を全部選んでコピーしてください。';m.hidden=false;};
    if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(ok,ng);}else{ng();}}));c.append(r,m);var box=el('textarea');box.value=text;box.readOnly=true;box.hidden=true;box.setAttribute('aria-label','結果の文字');c.append(box);
  var out=[c];if(S.when===0){c.append(el('p','small','答え合わせは、受講したあとのテストで行います。'));}
  else{var n=0,a=card('答え合わせ');D.items.forEach(function(it,i){var f=it.forms[S.form],k=right(f,S.answers[i]);n+=k;var x=el('div','msg '+(k?'good':'bad'));x.append(el('strong','',(k?'○ ':'× ')+'問'+(i+1)+'　'+it.skill));x.append(el('div','small','正解：'+(f.options?f.options[f.ok]:f.answers[0]+f.unit)));x.append(el('div','small',f.why));a.append(x);});
    a.insertBefore(el('p','q',D.items.length+'問のうち、'+n+'問が正解でした。'),a.children[1]);if(D.task){var s=el('div');s.append(el('h3','','課題の答えの例'),el('div','pre',D.task.forms[S.form].sample));a.append(s);}out.push(a);}show(out);}
start();
})();
"""

BOARD_CSS = """
.in{max-width:1000px}nav{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:18px}table{border-collapse:collapse;width:100%;font-size:.94rem}
th,td{border-bottom:1px solid #d8dfe3;padding:8px 10px;text-align:left;vertical-align:top}th{color:#4d5b65;font-weight:700;white-space:nowrap}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.scroll{overflow-x:auto}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:14px 0}.tile{border:1px solid #d8dfe3;border-radius:12px;padding:14px 16px}.tile b{display:block;font-size:1.7rem;line-height:1.3}.tile span{color:#4d5b65;font-size:.9rem}
.multi{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:18px}svg{display:block;width:100%;height:auto;overflow:visible}svg text{font-size:13px;fill:#4d5b65;paint-order:stroke;stroke:#fff;stroke-width:4px;stroke-linejoin:round}svg .v{fill:#1f2a33;font-weight:700}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px}@media(max-width:760px){.two{grid-template-columns:1fr}}
.verdict{font-size:1.15rem;font-weight:700}
@page{size:A4;margin:12mm}@media print{body{background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}header{padding:8mm 0;background:#fff;color:#1f2a33;border-bottom:3px solid var(--c)}nav,.noprint,header p{display:none!important}.tiles{grid-template-columns:repeat(4,1fr);gap:8px}.tile{padding:10px 12px}.tile b{font-size:1.3rem}td,th{padding:5px 8px}main{padding:4mm 0}.card{box-shadow:none;border:0;padding:0;margin-bottom:6mm;break-inside:avoid}.long{break-inside:auto}tr{break-inside:avoid}}
"""

BOARD_JS = HELP + r"""
(function(){
var R=[],tab=0,NS='http://www.w3.org/2000/svg',T=D.times,dirty=false,RB=D.task?D.task.rubric:[];
window.addEventListener('beforeunload',function(e){if(dirty){e.preventDefault();e.returnValue='';}});
function pct(x){return Math.round(x*100);}function mean(a){return a.reduce(function(s,x){return s+x;},0)/a.length;}
function num(id){return ('00'+id).slice(-3);}function mark(r,i){return right(D.items[i].forms[r.form],r.answers[i]);}
function test(r){return mean(D.items.map(function(_,i){return mark(r,i);}));}
function graded(r){return Array.isArray(r.score)&&r.score.length===RB.length&&r.score.every(function(x){return x===0||x===1||x===2;});}
function work(r){return graded(r)?r.score.reduce(function(a,b){return a+b;},0)/(RB.length*2):null;}
function find(id,w){return R.find(function(r){return r.id===id&&r.when===w;});}
function ids(){return Array.from(new Set(R.map(function(r){return r.id;}))).sort(function(a,b){return a-b;});}
function valid(r){if(!r||typeof r!=='object'||r.test!==D.test){return '別の教材か、作り直す前のテストの結果です';}
  if(!Number.isInteger(r.id)||r.id<1||r.id>999||[0,1,2].indexOf(r.when)<0||r.form!==formOf(r.id,r.when)||!Array.isArray(r.answers)||r.answers.length!==D.items.length||!Array.isArray(r.conf)){return '結果の形が正しくありません';}return '';}
function clean(r){var t=function(x){return typeof x==='string'?x.slice(0,5000):'';},c=function(x,m){return Number.isInteger(x)&&x>=1&&x<=m?x:null;};
  var o={v:1,test:r.test,id:r.id,when:r.when,form:r.form,answers:r.answers.map(function(a){return Number.isInteger(a)?a:typeof a==='string'?a.slice(0,60):null;}),conf:D.goals.map(function(_,i){return c(r.conf[i],5);}),task:t(r.task),use:c(r.use,3),clear:c(r.clear,5),note:t(r.note),at:t(r.at).slice(0,10)};if(graded(r)){o.score=r.score.slice();}return o;}
function add(list){var ok=0,re=0,ng=[];list.forEach(function(r){var e=valid(r);if(e){ng.push(e);return;}r=clean(r);var k=R.findIndex(function(x){return x.id===r.id&&x.when===r.when;});if(k>=0){if(!r.score&&R[k].score&&R[k].task===r.task){r.score=R[k].score;}R[k]=r;re++;}else{R.push(r);ok++;}});if(ok+re){dirty=true;}
  return ok+'件を取りこみました'+(re?'（ほかに'+re+'件は、同じ人・同じ時期の結果を新しいものに入れかえました）':'')+(ng.length?'。取りこめなかったもの '+ng.length+'件：'+Array.from(new Set(ng)).join('、'):'')+'。';}
function parse(s){s=s.trim();try{var j=JSON.parse(s);return Array.isArray(j)?j:Array.isArray(j.results)?j.results:[j];}catch(e){}
  var out=[],depth=0,st=-1,q=false,esc=false;for(var i=0;i<s.length;i++){var ch=s[i];if(q){if(esc){esc=false;}else if(ch==='\\'){esc=true;}else if(ch==='"'){q=false;}continue;}if(ch==='"'&&depth){q=true;}else if(ch==='{'){if(!depth){st=i;}depth++;}else if(ch==='}'&&depth){depth--;if(!depth){try{out.push(JSON.parse(s.slice(st,i+1)));}catch(e){out.push(null);}}}}return out.length?out:[null];}
function card(t,c){var x=el('section','card '+(c||''));x.append(el('h2','',t));return x;}
function table(h,rows,nums){var w=el('div','scroll'),t=el('table'),r=el('tr');h.forEach(function(x,i){r.append(el('th',nums&&nums[i]?'n':'',x));});var th=el('thead');th.append(r);t.append(th);var b=el('tbody');rows.forEach(function(y){var tr=el('tr');y.forEach(function(x,i){tr.append(el('td',nums&&nums[i]?'n':'',x===null||x===undefined?'—':String(x)));});b.append(tr);});t.append(b);w.append(t);return w;}
function draw(){app.textContent='';var n=el('nav');['1　結果を入れる','2　課題を採点する','3　レポート'].forEach(function(x,i){if(i===1&&!D.task){return;}var b=btn(x,'',function(){tab=i;draw();});b.setAttribute('aria-pressed',tab===i);n.append(b);});app.append(n);[input,grade,report][tab]();}
function input(){var c=card('結果を取りこむ'),m=el('p','msg');m.hidden=true;m.setAttribute('role','status');function say(x){draw();var y=app.querySelector('.msg');y.textContent=x;y.hidden=false;}
  c.append(el('p','','受講者から届いた「結果_…json」を、まとめて選んでください。前に保存した集計データも、ここから開けます。'));var l=el('label','','ファイルを選ぶ　'),f=el('input');f.type='file';f.multiple=true;f.accept='.json,.txt,application/json';f.onchange=function(){Promise.all(Array.from(f.files).map(function(x){return x.text();})).then(function(a){say(add([].concat.apply([],a.map(parse))));});};l.append(f);var r=el('div','row');r.append(l);c.append(r);
  c.append(el('h3','','コピーした結果を貼り付ける'));var t=el('textarea');t.style.minHeight='90px';t.setAttribute('aria-label','貼り付ける所');c.append(t);var r2=el('div','row');r2.append(btn('貼り付けた結果を取りこむ','main',function(){if(t.value.trim()){say(add(parse(t.value)));}}));c.append(r2,m);app.append(c);
  var s=card('届いている結果（'+R.length+'件）');s.append(table(['受講番号'].concat(T),ids().map(function(i){return [num(i)].concat(T.map(function(_,w){return find(i,w)?'届いた':'まだ';}));})));
  var r3=el('div','row');r3.append(btn('集計データを保存する','main',function(){save('集計データ.json',JSON.stringify({test:D.test,results:R}),'application/json');dirty=false;}));r3.append(btn('表計算用のCSVを保存する','',csv));s.append(r3,el('p','small','ページを閉じると、入れた結果は消えます。終える前に、集計データを保存してください。'));app.append(s);paper();}
function paper(){var c=card('紙で受けた人の結果を入れる'),b=el('div');c.append(el('p','small','受講番号と時期を選ぶと、その人が受けた問題の種類が出ます。'));var i=el('input');i.type='number';i.min=1;i.max=999;i.setAttribute('aria-label','受講番号');i.placeholder='受講番号';var s=el('select');s.setAttribute('aria-label','時期');T.forEach(function(t,k){var o=el('option','',t);o.value=k;s.append(o);});var r=el('div','row');r.append(i,s,btn('入力を始める','',function(){var id=Number(i.value),w=Number(s.value);b.textContent='';if(!Number.isInteger(id)||id<1||id>999){b.append(el('p','msg bad','受講番号を、1〜999の数字で入れてください。'));return;}
    var fm=formOf(id,w),A=D.items.map(function(){return 'x';}),C=D.goals.map(function(){return null;}),Z=RB.map(function(){return null;});b.append(el('h3','','問題'+'ABC'[fm]));D.items.forEach(function(it,k){var f=it.forms[fm],x=el('div','row'),n;x.append(el('span','','問'+(k+1)));if(f.options){n=el('select');f.options.concat(['分からない・空欄']).forEach(function(_,j){var o=el('option','',j<f.options.length?'アイウエ'[j]:'分からない・空欄');o.value=j<f.options.length?j:'x';n.append(o);});n.value='x';n.onchange=function(){A[k]=n.value==='x'?'x':Number(n.value);};}else{n=el('input');n.type='text';n.oninput=function(){A[k]=n.value.trim()||'x';};}n.setAttribute('aria-label','問'+(k+1));x.append(n);b.append(x);});
    D.goals.forEach(function(g,k){b.append(pick('自信：'+g,['1','2','3','4','5'],function(v){C[k]=v+1;}));});RB.forEach(function(q,k){b.append(pick('課題：'+q.item,q.levels,function(v){Z[k]=v;}));});
    var U=null,L=null,nt=el('textarea');if(w===1){b.append(pick('教材の分かりやすさ',['1','2','3','4','5'],function(v){L=v+1;}));}if(w===2){b.append(pick(D.use,['使った','使う場面がなかった','場面はあったが使えなかった'],function(v){U=v+1;}));}if(w){nt.style.minHeight='70px';nt.setAttribute('aria-label','受講者の声');b.append(el('h3','','受講者の声（任意）'),nt);}
    b.append(btn('この人の結果を加える','main',function(){var x={v:1,test:D.test,id:id,when:w,form:fm,answers:A,conf:C,task:RB.length?'（紙で採点）':'',use:U,clear:L,note:nt.value};if(RB.length&&Z.indexOf(null)<0){x.score=Z;}var y=add([x]);draw();var z=app.querySelector('.msg');z.textContent=y;z.hidden=false;}));}));c.append(r,b);app.append(c);}
function pick(q,lab,set,now){var d=el('div');d.append(el('h3','',q));var s=el('div','row');lab.forEach(function(x,k){var b=btn(x,'',function(){set(k);s.querySelectorAll('button').forEach(function(y){y.setAttribute('aria-pressed',y===b);});});b.setAttribute('aria-pressed',now===k);s.append(b);});d.append(s);return d;}
function key(r){var h=7;(r.id+'/'+r.when+D.test).split('').forEach(function(c){h=(h*31+c.charCodeAt(0))%99991;});return h;}
function grade(){var q=R.filter(function(r){return !graded(r);}).sort(function(a,b){return key(a)-key(b);}),c=card('課題を採点する');if(!q.length){c.append(el('p','',R.length?'すべて採点しました。レポートを見てください。':'先に、結果を取りこんでください。'));if(R.length){c.append(btn('採点を見直す','',function(){if(confirm2){R.forEach(function(r){if(r.task!=='（紙で採点）'){delete r.score;}});dirty=true;draw();}else{confirm2=true;this.textContent='もう一度押すと、画面で採点した分を最初からやり直します';}}));}app.append(c);return;}
  var r=q[0],z=RB.map(function(){return null;});c.append(el('p','small','残り'+q.length+'件。だれの、いつの回答かは隠しています。順番も混ぜてあるので、見たとおりに採点してください。'));c.append(el('h3','','課題'),el('p','pre',D.task.forms[r.form].prompt),el('h3','','回答'));c.append(el('p','pre',r.task.trim()||'（何も書かれていません）'));
  if(!r.task.trim()){z=RB.map(function(){return 0;});}RB.forEach(function(k,i){c.append(pick(k.item,k.levels,function(v){z[i]=v;},z[i]));});var m=el('p','msg bad');m.hidden=true;var s=el('div','pre');s.hidden=true;s.textContent=D.task.forms[r.form].sample;var a=el('div','row');a.append(btn('採点を決めて次へ','main',function(){if(z.indexOf(null)>=0){m.textContent='まだ選んでいない項目があります。';m.hidden=false;return;}r.score=z;dirty=true;draw();window.scrollTo({top:0,behavior:'instant'});}),btn('答えの例を見る','',function(){s.hidden=!s.hidden;}));c.append(m,a,s);app.append(c);}
var confirm2=false;
function svg(t,a,x){var e=document.createElementNS(NS,t);for(var k in a){e.setAttribute(k,a[k]);}if(x!==undefined){e.textContent=x;}return e;}
function lines(sets,labels,h,line){var W=360,L=44,B=26,TP=26,n=labels.length,X=function(i){return n===1?W/2:L+26+(W-L-60)*i/(n-1);},Y=function(v){return TP+(h-TP-B)*(1-v);},s=svg('svg',{viewBox:'0 0 '+W+' '+h,role:'img'});
  [0,.5,1].forEach(function(v){s.append(svg('line',{x1:L,x2:W,y1:Y(v),y2:Y(v),stroke:'#e3e8ea'}),svg('text',{x:L-8,y:Y(v)+4,'text-anchor':'end'},pct(v)));});if(line){s.append(svg('line',{x1:L,x2:W,y1:Y(line),y2:Y(line),stroke:'#6b7780','stroke-dasharray':'5 4'}),svg('text',{x:L+2,y:Y(line)-5,'font-size':11},'合格ライン '+pct(line)));}
  labels.forEach(function(t,i){s.append(svg('text',{x:X(i),y:h-6,'text-anchor':'middle'},t));});
  sets.forEach(function(q){var p=q.v.map(function(v,i){return X(i)+','+Y(v);}),g=svg('g',{});g.append(svg('title',{},q.name+'：'+q.v.map(function(v,i){return labels[i]+' '+pct(v)+'％';}).join(' → ')));g.append(svg('polyline',{points:p.join(' '),fill:'none',stroke:q.main?'var(--c)':'#a9b6bc','stroke-width':q.main?3:1.5,'stroke-linejoin':'round'}),svg('polyline',{points:p.join(' '),fill:'none',stroke:'transparent','stroke-width':14}));q.v.forEach(function(v,i){g.append(svg('circle',{cx:X(i),cy:Y(v),r:q.main?5:3.5,fill:q.main?'var(--c)':'#a9b6bc',stroke:'#fff','stroke-width':2}));if(q.main){g.append(svg('text',{x:X(i),y:Y(v)-11,'text-anchor':'middle','class':'v'},pct(v)));}});s.append(g);});return s;}
function report(){if(!R.length){var e=card('レポート');e.append(el('p','','先に、結果を取りこんでください。'));app.append(e);return;}
  var all=ids(),has=[0,1,2].filter(function(w){return R.some(function(r){return r.when===w;});}),three=all.filter(function(i){return find(i,0)&&find(i,1)&&find(i,2);}),pair=all.filter(function(i){return find(i,0)&&find(i,1);}),use=three.length?three:pair,ws=three.length?[0,1,2]:[0,1],lab=ws.map(function(w){return T[w];}),last=ws[ws.length-1];
  var c=card('効果測定レポート');c.append(el('p','small',D.course+'　第'+('0'+D.no).slice(-2)+'単元　'+D.title));
  if(!use.length){c.append(el('p','msg','「受講前」と「直後」の両方がそろった人が、まだいません。そろうと、伸びを表示します。'));app.append(c);people(all);return;}
  var pending=RB.length&&use.some(function(i){return ws.some(function(w){return !graded(find(i,w));});}),line=D.pass/100;
  function col(fn){return ws.map(function(w){return mean(use.map(function(i){return fn(find(i,w));}));});}function reach(fn,w){return use.filter(function(i){return fn(find(i,w))>=line-1e-9;}).length;}
  var t=col(test),k=RB.length&&!pending?col(work):null,judge=k?work:test,name=k?'課題':'テスト',N=use.length,got=reach(judge,last),need=Math.ceil(N*D.share/100-1e-9),up=use.filter(function(i){return judge(find(i,last))>judge(find(i,0))+1e-9;}).length;
  if(pending){c.append(el('p','msg bad','課題の採点が残っています。採点を終えると、課題の結果で判定します。'));}
  else{var v=el('p','msg verdict '+(last<2?'':got>=need?'good':'bad'));v.textContent=(last<2?'途中経過（'+T[2]+'のテストのあとに判定します）':got>=need?'○ 目標に届きました':'△ 目標まで、あと'+(need-got)+'人です')+'：'+T[last]+'の'+name+'で、合格ライン（'+D.pass+'％）以上は'+N+'人中'+got+'人（目標は'+need+'人）。';c.append(v);}
  var tiles=el('div','tiles');function tile(a,b,n){var x=el('div','tile');x.append(el('span','',a),el('b','',b),el('span','',n));tiles.append(x);}
  if(k){tile('課題の平均',pct(k[0])+' → '+pct(k[k.length-1])+'％',T[0]+' → '+T[last]);}tile('テストの平均',pct(t[0])+' → '+pct(t[t.length-1])+'％',T[0]+' → '+T[last]);tile(name+'で伸びた人',up+' / '+N+'人',T[0]+'とくらべて');if(last===2){var df=pct((k||t)[2])-pct((k||t)[1]);tile(T[1]+'からの変化',(df>0?'＋':df<0?'−':'')+Math.abs(df)+'ポイント',name+'、'+T[1]+' → '+T[2]);}c.append(tiles);
  c.append(el('p','small','くらべたのは、'+lab.join('・')+'が全部そろった'+N+'人です（結果が届いた人は'+all.length+'人）。'));app.append(c);
  var g=card('一人ずつの変化'),two=el('div','two');function plot(title,fn,m){var d=el('div');d.append(el('h3','',title+'（％）'));d.append(lines(use.map(function(i){return {name:'受講番号'+num(i),v:ws.map(function(w){return fn(find(i,w));})};}).concat([{name:'平均',v:m,main:true}]),lab,240,line));two.append(d);}if(k){plot('課題',work,k);}plot('テスト',test,t);g.append(two,el('p','small','太い線が平均、細い線が一人ずつです。'));app.append(g);
  var q=card('ゴールごとの正解率（テスト、％）'),mu=el('div','multi');D.goals.forEach(function(x,j){var d=el('div');d.append(el('h3','',(j+1)+'　'+x));d.append(lines([{name:x,main:true,v:ws.map(function(w){return mean(use.map(function(i){return mean(D.items.map(function(it,n){return it.goal===j+1?mark(find(i,w),n):null;}).filter(function(y){return y!==null;}));}));})}],lab,170));mu.append(d);});q.append(mu);app.append(q);
  function rate(fn){return ws.map(function(w){return mean(use.map(function(i){return fn(find(i,w));}));});}function hint(v){return v[0]>=.8?'受講前から分かっている。省くか、難しくする':v[1]<=.5?'受講後も半分以下。教え方か問題を見直す':v.length>2&&v[1]-v[2]>=.25?'時間がたつと落ちる。復習を足す':v[1]<=v[0]?'伸びていない。教え方か問題を見直す':'';}
  var rows=D.items.map(function(it,i){var v=rate(function(r){return mark(r,i);});return ['問'+(i+1)+'　'+it.skill].concat(v.map(pct),[hint(v)]);});if(k){RB.forEach(function(b,i){var v=rate(function(r){return r.score[i]/2;});rows.push(['課題　'+b.item].concat(v.map(pct),[hint(v)]));});}
  var p=card('次に直す所','long');p.append(table(['測ったこと'].concat(lab.map(function(x){return x+'（％）';}),['見直しの手がかり']),rows,[0].concat(ws.map(function(){return 1;}),[0])));app.append(p);
  var s=card('自信と、使ったかどうか');s.append(table(['ゴール（自信、5点満点）'].concat(lab),D.goals.map(function(x,j){return [x].concat(ws.map(function(w){var a=use.map(function(i){return find(i,w).conf[j];}).filter(Boolean);return a.length?mean(a).toFixed(1):null;}));}),[0,1,1,1]));
  var cl=R.filter(function(r){return r.when===1&&r.clear;});if(cl.length){s.append(el('p','','分かりやすさ：平均'+mean(cl.map(function(r){return r.clear;})).toFixed(1)+'（5点満点、'+cl.length+'人）'));}
  var us=R.filter(function(r){return r.when===2&&r.use;});if(us.length){s.append(el('h3','',D.use));s.append(table(['答え','人数'],['使った','使う場面がなかった','場面はあったが使えなかった'].map(function(x,i){return [x,us.filter(function(r){return r.use===i+1;}).length+'人'];})));}
  var no=R.filter(function(r){return r.note.trim();});if(no.length){s.append(el('h3','','受講者の声'));var u=el('ul');no.forEach(function(r){u.append(el('li','','（'+T[r.when]+'）'+r.note));});s.append(u);}app.append(s);people(all);
  var h=card('この結果の読み方');var y=el('ul');[(N<10?N+'人の結果なので、一人の増減で数字が大きく動きます。割合だけでなく、一人ずつの変化も見てください。':'人数が増えるほど、数字は安定します。'),'教材を使わなかった人とはくらべていません。職場での経験など、ほかの理由で伸びた分も含まれます。「教材だけの効果」とは言い切れません。','問題は3種類あり、受ける順番を受講番号でずらしています。同じ問題の答えを覚えただけで、点が上がることを防ぐためです。','課題の点は、採点する人によって変わります。大事な判断に使うときは、二人で採点してくらべてください。'].forEach(function(x){y.append(el('li','',x));});h.append(y);var r=el('div','row noprint');r.append(btn('印刷・PDFにする','main',function(){window.print();}));h.append(r);app.append(h);}
function people(all){var c=card('一人ずつの点（％）',all.length>15?'long':''),h=['受講番号'];T.forEach(function(t){h.push('テスト '+t);});if(RB.length){T.forEach(function(t){h.push('課題 '+t);});}c.append(table(h,all.map(function(i){var a=[num(i)];T.forEach(function(_,w){var r=find(i,w);a.push(r?pct(test(r)):null);});if(RB.length){T.forEach(function(_,w){var r=find(i,w),x=r?work(r):null;a.push(x===null?(r?'未採点':null):pct(x));});}return a;}),h.map(function(_,i){return i?1:0;})));app.append(c);}
function csv(){var h=['受講番号','時期','日付','問題','テスト（％）','課題（％）'].concat(D.items.map(function(x,i){return '問'+(i+1)+' '+x.skill;}),RB.map(function(x){return '課題 '+x.item;}),D.goals.map(function(x){return '自信 '+x;}),['分かりやすさ','使ったか','声','課題の回答']);
  var q=function(x){x=x===null||x===undefined?'':String(x);if(/^[=+\-@\t\r]/.test(x)){x="'"+x;}return '"'+x.replace(/"/g,'""')+'"';};var L=[h].concat(R.slice().sort(function(a,b){return a.id-b.id||a.when-b.when;}).map(function(r){var w=work(r);return [num(r.id),T[r.when],r.at,'ABC'[r.form],pct(test(r)),w===null?'':pct(w)].concat(D.items.map(function(_,i){return mark(r,i);}),RB.map(function(_,i){return graded(r)?r.score[i]:'';}),r.conf,[r.clear,r.use?['使った','使う場面がなかった','場面はあったが使えなかった'][r.use-1]:'',r.note,r.task]);}));
  save('効果測定.csv','\ufeff'+L.map(function(r){return r.map(q).join(',');}).join('\r\n'),'text/csv');}
draw();
})();
"""


def screen(name, m, css, script, colors, waiting):
    body = (f'<header><div class="in"><p>{E(m["course"])}　第{m["no"]:02d}単元　{name}</p><h1>{E(m["title"])}</h1></div></header>'
            f'<main><div class="in" id="app"><noscript>このページを使うには、ブラウザのJavaScriptを有効にしてください。</noscript></div></main>')
    return ak.page(f"{name}｜{m['title']}", SCREEN + css, body, colors, waiting, embed(m) + f"<script>{script}</script>")


# ---------- 紙のテスト ----------

PAPER_CSS = ".item{break-inside:avoid;margin:0 0 3.2mm}.item p{white-space:pre-line;line-height:1.5}.o{margin:0 0 0 5mm}.sheet.q{font-size:10pt}.conf td{text-align:center}"


def paper(m, lesson):
    out = [f'<div class="sheet">{ak.head(lesson, "講師用　紙のテスト", False)}<h2 style="margin-top:0">使い方</h2>'
           "<p>問題は A・B・C の3種類あります。受講番号と時期に合う問題を、答えのページを外して渡します。</p>" +
           ak.table(["受講番号", *m["times"]], [[a, *(f"問題{FORMS[(r + w) % 3]}" for w in range(3))] for r, a in enumerate(
               ("1、4、7、10 …（3で割ると1余る）", "2、5、8、11 …（3で割ると2余る）", "3、6、9、12 …（3で割りきれる）"))], False) +
           '<p class="note" style="margin-top:3mm">終わったら回収し、「集計と採点」の「紙で受けた人の結果を入れる」から入力します。</p></div>']
    for k in range(3):
        rows = "".join(f'<div class="item"><p><strong>問{i}　{E(it["forms"][k]["q"])}</strong></p>' +
                       ("".join(f'<p class="o">{KANA[j]}　{E(o)}</p>' for j, o in enumerate(it["forms"][k]["options"])) + '<p class="o">□　まだ分からない</p>'
                        if "options" in it["forms"][k] else f'<p class="o">答え ＿＿＿＿＿＿＿＿ {E(it["forms"][k]["unit"])}　　□　まだ分からない</p>') + "</div>"
                       for i, it in enumerate(m["items"], 1))
        out.append(f'<div class="sheet new q"><div class="head"><div><p>{E(m["course"])}　効果テスト</p><h1>問題{FORMS[k]}</h1></div><div class="name">受講番号 <span></span></div></div>'
                   f'<p>時期：{"　".join("□ " + E(t) for t in m["times"])}</p><p class="note">教材を見ずに、当てはまる記号に○を付けます。分からないときは「まだ分からない」に印を付けてください。</p>{rows}')
        if m["task"]:
            out.append(f'<div class="item new"><h2>{E(m["task"]["title"])}（目安 {m["task"]["minutes"]}分）</h2><p>受講番号 ＿＿＿＿＿　　時期：{"　".join("□ " + E(t) for t in m["times"])}</p><p style="margin-top:3mm">{E(m["task"]["forms"][k]["prompt"])}</p>' + '<div class="line"></div>' * 11 + "</div>")
        conf = "".join(f"<tr><td style='text-align:left'>{E(g)}</td>" + "".join(f"<td>{n}</td>" for n in range(1, 6)) + "</tr>" for g in m["goals"])
        out.append(f'<div class="item"><h2>いまの自信</h2><p>1＝まったくない、5＝とてもある。当てはまる数字に○を付けます。</p><table class="conf"><tr><th style="width:55%">できること</th><th colspan="5">自信</th></tr>{conf}</table>'
                   f'<p style="margin-top:3mm">【{E(m["times"][1])}の人】教材は分かりやすかったですか（5＝とても）　1　2　3　4　5</p>'
                   f'<p>【{E(m["times"][2])}の人】{E(m["use"])}<br>□ 使った　□ 使う場面がなかった　□ 場面はあったが使えなかった</p></div></div>')
    for k in range(3):
        ans = "".join(f'<div class="ans"><strong>問{i}　' + (f"{KANA[it['forms'][k]['ok']]}　{E(it['forms'][k]['options'][it['forms'][k]['ok']])}" if "options" in it["forms"][k]
                      else E(it["forms"][k]["answers"][0] + it["forms"][k]["unit"])) + f'</strong><p>{E(it["forms"][k]["why"])}</p></div>' for i, it in enumerate(m["items"], 1))
        task = f'<h2>課題の答えの例</h2><div class="ans"><p>{E(m["task"]["forms"][k]["sample"])}</p></div>' if m["task"] else ""
        out.append(f'<div class="sheet new"><h2 style="margin-top:0">問題{FORMS[k]}の答え（受講者に渡さない）</h2>{ans}{task}</div>')
    if m["task"]:
        out.append(f'<div class="sheet new"><h2 style="margin-top:0">課題の採点表</h2>{ak.table(["見る所", "0点", "1点", "2点"], [[r["item"], *r["levels"]] for r in m["task"]["rubric"]], False)}</div>')
    return "".join(out)


# ---------- 実行 ----------

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="教材の効果を確かめる道具を作る")
    ap.add_argument("command", choices=("check", "build"))
    ap.add_argument("source", type=Path, help="測定.json")
    ap.add_argument("--lesson", type=Path, required=True, help="教材の親フォルダ")
    ap.add_argument("--no-pdf", action="store_true")
    args = ap.parse_args()
    rep = kit.Report()
    try:
        units = kit.find_units(args.lesson.expanduser().resolve())
        if len(units) > 1:
            raise ValueError("単元ごとに作ります。--lesson に一つの単元のフォルダを指定してください")
        base, path = units[0]
        lesson = kit.load(path)
        if not kit.check_lesson(lesson, path, kit.Report()):
            raise ValueError("先に教材（lesson01.json）のエラーを直してください")
        d = kit.load(args.source.expanduser().resolve())
        d.pop("_lesson", None)
        check(d, lesson, rep)
    except (ValueError, OSError) as e:
        rep.error(str(e))
    for x in rep.errors:
        print(f"エラー: {x}")
    for x in rep.warnings:
        print(f"警告: {x}")
    if rep.errors:
        print(f"\n{len(rep.errors)}件のエラーがあります。測定データを直してください。")
        return 1
    if args.command == "check":
        print("測定データは正しい形です。")
        return 0
    state = kit.expert_state(base)
    if state is None:
        print("エラー: 先に制作メモの「専門家の確認」を書いてください")
        return 1
    waiting, colors = state == "必要", ak.COLORS[d.get("color", "teal")]
    m = compiled(d, lesson, path.parent.parent)
    out = base / "materials"
    (out / "講師用").mkdir(parents=True, exist_ok=True)
    (out / "効果テスト.html").write_text(screen("効果テスト", m, "", TEST_JS, colors, waiting), encoding="utf-8")
    (out / "講師用/集計と採点.html").write_text(screen("講師用　集計と採点", m, BOARD_CSS, BOARD_JS, colors, waiting), encoding="utf-8")
    text = ak.page(f"紙のテスト｜{m['title']}", ak.PRINT_CSS + PAPER_CSS, paper(m, lesson), colors, waiting)
    pdf, plain = out / "講師用/紙のテスト.pdf", out / "講師用/紙のテスト.html"
    pdf.unlink(missing_ok=True)
    plain.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "p.html"
        src.write_text(text, encoding="utf-8")
        if args.no_pdf or not any(ak.to_pdf(b, src, pdf) for b in ak.browsers()):
            plain.write_text(text, encoding="utf-8")
    d["_lesson"] = kit.lesson_mark(base, lesson)
    (out / "講師用/測定データ.json").write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"作りました: {out}\n- 効果テスト.html\n- 講師用/集計と採点.html\n- 講師用/{pdf.name if pdf.is_file() else plain.name}")
    if waiting:
        print("専門家の確認が済むまで、受講者に配らないでください。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
