#!/usr/bin/env python3
"""活動データから、アクティブラーニング用の教材一式を作る。

  python3 active_kit.py check 活動.json --lesson 教材の親フォルダ
  python3 active_kit.py build 活動.json --lesson 教材の親フォルダ [--no-pdf]

親フォルダの materials/ に作るもの
  体験ワーク.html      画面で試す演習（通信なし、回答は送信も保存もしない）
  ワークブック.pdf     書き込み、振り返り、復習と実践の計画
  おぼえるカード.pdf   切って折る、思い出す練習用カード
  グループ活動.pdf     ロールプレイと話し合い
  講師用/進行ガイド.pdf 時間割、声かけ、答え、ふり返りの進め方
  講師用/活動データ.json
PDFはChrome系ブラウザがあるときに作る。なければ印刷できるHTMLにする。
終了コード: 0=成功 / 1=エラーあり / 2=使い方の誤り
"""
import argparse
import base64
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lesson_kit as kit  # noqa: E402

E = kit.esc_br
COLORS = {"teal": ("#0b6170", "#e6f2f4"), "orange": ("#b4430a", "#fdf0e6"),
          "blue": ("#1d4f9e", "#e9f0fb"), "green": ("#1f6b3f", "#e8f4ec")}
PLAY = {"predict": "予想する", "order": "並べる", "sort": "分ける", "decide": "判断する",
        "fill": "答える", "recall": "思い出す"}
SHEETS = {"write": "書く", "table": "表をうめる", "plan": "自分の場面で考える", "draw": "図にする"}
TOP = {"color", "goals", "play", "worksheet", "cards", "scenarios", "group", "rubric", "reflection", "practice", "guide"}
PLAY_KEYS = {
    "predict": {"question", "options", "reveal"},
    "order": {"items"},
    "sort": {"groups", "items"},
    "decide": {"situation", "options"},
    "fill": {"question", "answers"},
    "recall": {"question", "points"},
}


IMAGES = None  # 活動だけで使う図のフォルダ


def locate(src, unit):
    """教材の画像（images/lesson01/…）か、活動用の図のフォルダにある画像を探す。"""
    if not kit.is_text(src):
        return None
    if src.startswith("images/lesson01/") and ".." not in src:
        return unit / src
    return IMAGES / src if IMAGES and Path(src).name == src else None


# ---------- 検品 ----------

class Check:
    def __init__(self, data, lesson, unit, rep):
        self.d, self.unit, self.rep = data, unit, rep
        self.ids = {s["id"] for s in lesson["sections"]}

    def text(self, value, where, limit, required=True):
        if not kit.is_text(value):
            if required or value is not None:
                self.rep.error(f"{where} が空か、文章ではありません")
            return False
        if len(value) > limit:
            self.rep.error(f"{where} は{limit}字までにしてください（いま{len(value)}字: {value[:16]}…）")
        return True

    def rows(self, value, where, low, high):
        if not isinstance(value, list) or not low <= len(value) <= high:
            self.rep.error(f"{where} は{low}〜{high}個にしてください")
            return []
        return value

    def dicts(self, value, where, low, high, keys, optional=()):
        out = []
        for i, item in enumerate(self.rows(value, where, low, high), 1):
            if not isinstance(item, dict):
                self.rep.error(f"{where}{i}: 形式が違います")
                continue
            lack, other = set(keys) - set(item), set(item) - set(keys) - set(optional)
            if lack:
                self.rep.error(f"{where}{i}: {'、'.join(sorted(lack))} がありません")
            if other:
                self.rep.error(f"{where}{i}: 使えない項目があります（{'、'.join(sorted(other))}）")
            if not lack:
                out.append((f"{where}{i}", item))
        return out

    def texts(self, value, where, low, high, limit):
        for i, item in enumerate(self.rows(value, where, low, high), 1):
            self.text(item, f"{where}{i}", limit)

    def link(self, item, where):
        if item.get("section") not in self.ids:
            self.rep.error(f"{where}: section「{item.get('section')}」は教材にありません")
        goals = len(self.d["goals"]) if isinstance(self.d.get("goals"), list) else 0
        if type(item.get("goal")) is not int or not 1 <= item["goal"] <= goals:
            self.rep.error(f"{where}: goal は1〜{goals}の番号にしてください")
        if "image" in item:
            found = locate(item["image"], self.unit)
            if not found or not found.is_file() or found.suffix.lower() not in kit.MIME:
                self.rep.error(f"{where}: 図がありません（{item['image']}）。活動だけで使う図は --images のフォルダに置き、ファイル名だけを書いてください")

    def play(self):
        seen = []
        base, common = ("type", "title", "section", "goal"), ("lead", "note", "image", "unit")
        for i, a in enumerate(self.rows(self.d.get("play"), "play", 4, 10), 1):
            where = f"play{i}"
            if not isinstance(a, dict) or a.get("type") not in PLAY:
                self.rep.error(f"{where}: type は {'・'.join(PLAY)} のいずれかにしてください")
                continue
            kind = a["type"]
            need = set(base) | PLAY_KEYS[kind]
            lack, other = need - set(a), set(a) - need - set(common)
            if lack or other:
                self.rep.error(f"{where}: {'、'.join(sorted(lack))} が必要です" if lack else
                               f"{where}: 使えない項目があります（{'、'.join(sorted(other))}）")
                continue
            seen.append(kind)
            self.link(a, where)
            self.text(a["title"], f"{where} の title", 28)
            self.text(a.get("lead"), f"{where} の lead", 90, False)
            self.text(a.get("note"), f"{where} の note", 180, False)
            for key in ("question", "situation", "reveal"):
                if key in need:
                    self.text(a[key], f"{where} の {key}", 220)
            if kind == "predict":
                self.texts(a["options"], f"{where} の options", 2, 4, 50)
            elif kind == "order":
                self.texts(a["items"], f"{where} の items", 3, 7, 45)
                if isinstance(a["items"], list) and len({str(x) for x in a["items"]}) != len(a["items"]):
                    self.rep.error(f"{where}: items に同じ文があります")
            elif kind == "sort":
                self.texts(a["groups"], f"{where} の groups", 2, 4, 14)
                used = set()
                for at, it in self.dicts(a["items"], f"{where} の items", 4, 10, ("text", "group", "why")):
                    self.text(it["text"], f"{at} の text", 60)
                    self.text(it["why"], f"{at} の why", 90)
                    if not isinstance(a["groups"], list) or it["group"] not in a["groups"]:
                        self.rep.error(f"{at}: group は groups の中から選んでください")
                    used.add(str(it["group"]))
                if isinstance(a["groups"], list) and used and used != {str(g) for g in a["groups"]}:
                    self.rep.error(f"{where}: どの groups にも、当てはまる items を入れてください")
            elif kind == "decide":
                good = 0
                for at, it in self.dicts(a["options"], f"{where} の options", 2, 4, ("text", "result", "good")):
                    self.text(it["text"], f"{at} の text", 70)
                    self.text(it["result"], f"{at} の result", 140)
                    if type(it["good"]) is not bool:
                        self.rep.error(f"{at}: good は true か false にしてください")
                    good += it["good"] is True
                if good != 1:
                    self.rep.error(f"{where}: いちばんよい選択肢（good: true）を一つだけにしてください")
            elif kind == "fill":
                self.texts(a["answers"], f"{where} の answers", 1, 8, 30)
                if "note" not in a:
                    self.rep.error(f"{where}: note に、答えの理由か解き方を書いてください")
            elif kind == "recall":
                self.texts(a["points"], f"{where} の points", 2, 6, 70)
        if seen and len(set(seen)) < 3:
            self.rep.error("play: 3種類以上の活動を組み合わせてください")
        if seen and "recall" not in seen:
            self.rep.error("play: 自分の言葉で思い出す活動（recall）を一つ以上入れてください")

    def run(self):
        d, rep = self.d, self.rep
        if set(d) - TOP:
            rep.error(f"使えない項目があります（{'、'.join(sorted(set(d) - TOP))}）")
        if d.get("color", "teal") not in COLORS:
            rep.error(f"color は {'・'.join(COLORS)} のいずれかにしてください")
        for at, g in self.dicts(d.get("goals"), "goals", 2, 3, ("text", "evidence")):
            self.text(g["text"], f"{at} の text", 50)
            self.text(g["evidence"], f"{at} の evidence", 70)
        self.play()
        plans = 0
        for at, w in self.dicts(d.get("worksheet"), "worksheet", 3, 8, ("type", "title", "prompt", "section", "goal"),
                                ("lines", "headers", "rows", "example", "answer", "image")):
            if w["type"] not in SHEETS:
                rep.error(f"{at}: type は {'・'.join(SHEETS)} のいずれかにしてください")
                continue
            plans += w["type"] == "plan"
            self.link(w, at)
            self.text(w["title"], f"{at} の title", 30)
            self.text(w["prompt"], f"{at} の prompt", 200)
            self.text(w.get("example"), f"{at} の example", 160, False)
            self.text(w.get("answer"), f"{at} の answer", 220)
            if "lines" in w and not (type(w["lines"]) is int and 1 <= w["lines"] <= 10):
                rep.error(f"{at}: lines は1〜10にしてください")
            if w["type"] == "table":
                head, body = w.get("headers"), w.get("rows")
                if not (isinstance(head, list) and 2 <= len(head) <= 4 and isinstance(body, list) and 1 <= len(body) <= 7
                        and all(isinstance(r, list) and len(r) == len(head) and all(isinstance(c, str) for c in r) for r in body)):
                    rep.error(f"{at}: headers（2〜4列）と rows（7行まで、列の数をそろえる。書きこむ所は空の文字）が必要です")
                elif all(c.strip() for r in body for c in r):
                    rep.error(f"{at}: 書きこむ空欄がありません")
        if d.get("worksheet") and not plans:
            rep.error("worksheet: 自分の場面に当てはめる活動（plan）を一つ以上入れてください")
        for at, c in self.dicts(d.get("cards"), "cards", 6, 20, ("front", "back")):
            self.text(c["front"], f"{at} の front", 60)
            self.text(c["back"], f"{at} の back", 90)
        if not d.get("scenarios") and not d.get("group"):
            rep.error("scenarios（ロールプレイ）か group（話し合い）を入れてください")
        if "scenarios" in d:
            for at, s in self.dicts(d["scenarios"], "scenarios", 1, 4,
                                    ("title", "situation", "roles", "watch", "debrief", "solo"), ("model",)):
                self.text(s["title"], f"{at} の title", 28)
                self.text(s["situation"], f"{at} の situation", 180)
                self.text(s["solo"], f"{at} の solo", 140)
                for rat, r in self.dicts(s["roles"], f"{at} の roles", 2, 4, ("name", "brief")):
                    self.text(r["name"], f"{rat} の name", 14)
                    self.text(r["brief"], f"{rat} の brief", 170)
                self.texts(s["watch"], f"{at} の watch", 2, 5, 50)
                self.texts(s["debrief"], f"{at} の debrief", 2, 4, 70)
                if "model" in s:
                    self.texts(s["model"], f"{at} の model", 2, 10, 90)
        if "group" in d:
            for at, g in self.dicts([d["group"]], "group", 1, 1, ("title", "size", "minutes", "question", "steps", "share")):
                self.text(g["title"], "group の title", 28)
                self.text(g["question"], "group の question", 140)
                self.text(g["share"], "group の share", 100)
                self.text(g["size"], "group の size", 16)
                if type(g["minutes"]) is not int or not 1 <= g["minutes"] <= 60:
                    rep.error("group の minutes は1〜60にしてください")
                self.texts(g["steps"], "group の steps", 2, 6, 80)
        rub = self.dicts(d.get("rubric"), "rubric", 2, 4, ("goal", "levels"))
        for at, r in rub:
            self.texts(r["levels"], f"{at} の levels", 3, 3, 60)
        goals = d.get("goals") if isinstance(d.get("goals"), list) else []
        if rub and {str(r["goal"]) for _, r in rub} != {str(i) for i in range(1, len(goals) + 1)}:
            rep.error("rubric: すべてのゴールの番号（goal）を一つずつ入れてください")
        self.texts(d.get("reflection"), "reflection", 2, 4, 70)
        for at, p in self.dicts(d.get("practice"), "practice", 3, 5, ("when", "task", "done")):
            self.text(p["when"], f"{at} の when", 12)
            self.text(p["task"], f"{at} の task", 90)
            self.text(p["done"], f"{at} の done", 60)
        for at, g in self.dicts([d.get("guide")], "guide", 1, 1, ("people", "prepare", "timeline", "stuck")):
            self.text(g["people"], "guide の people", 30)
            self.texts(g["prepare"], "guide の prepare", 1, 8, 60)
            for tat, t in self.dicts(g["timeline"], "guide の timeline", 3, 10, ("minutes", "do", "say", "watch")):
                if type(t["minutes"]) is not int or not 1 <= t["minutes"] <= 60:
                    rep.error(f"{tat}: minutes は1〜60にしてください")
                self.text(t["do"], f"{tat} の do", 50)
                self.text(t["say"], f"{tat} の say", 140)
                self.text(t["watch"], f"{tat} の watch", 90)
            for sat, s in self.dicts(g["stuck"], "guide の stuck", 2, 6, ("sign", "help")):
                self.text(s["sign"], f"{sat} の sign", 60)
                self.text(s["help"], f"{sat} の help", 110)
        for n in range(1, len(goals) + 1):
            for key, name in (("play", "体験ワーク"), ("worksheet", "ワークブック")):
                if not any(isinstance(a, dict) and a.get("goal") == n for a in d.get(key) or []):
                    rep.error(f"ゴール{n}を練習する活動が、{name}にありません")
        flat = json.dumps(d, ensure_ascii=False)
        if kit.PENDING in flat:
            rep.error(f"「{kit.PENDING}」は入れません。言いかえてください")
        for kind, pattern in kit.PRIVATE:
            for hit in sorted(set(re.findall(pattern, flat))):
                (rep.error if kind == kit.SECRET_LABEL else rep.warn)(f"活動データに{kind}があります。要確認（{hit[:24]}）")


# ---------- 共通の見た目 ----------

BASE = """*{box-sizing:border-box}body{margin:0;color:#1f2a33;line-height:1.75;overflow-wrap:anywhere;
font-family:"Hiragino Sans","Yu Gothic UI","Yu Gothic",Meiryo,"Noto Sans JP","Noto Sans CJK JP",sans-serif}
h1,h2,h3,p,ul,ol{margin:0}img{max-width:100%;height:auto;display:block}
.wait{background:#7a1f1f;color:#fff;font-weight:700;padding:10px 20px;text-align:center}"""


def page(title, css, body, colors, waiting, script=""):
    band = '<p class="wait">専門家の確認待ちです。確認が済むまで、受講者に配らないでください。</p>' if waiting else ""
    root = f":root{{--c:{colors[0]};--t:{colors[1]}}}"
    return (f'<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{kit.esc(title)}</title>'
            f"<style>{root}{BASE}{css}</style></head><body>{band}{body}{script}</body></html>\n")


def data_uri(item, unit):
    found = locate(item["image"], unit)
    return f"data:{kit.MIME[found.suffix.lower()]};base64,{base64.b64encode(found.read_bytes()).decode()}"


def picture(item, unit):
    return f'<figure><img src="{data_uri(item, unit)}" alt="{kit.esc(item["title"])}"></figure>' if "image" in item else ""


def mixed(n, seed):
    """元の並びと必ず違う並びを、毎回同じ結果で作る。"""
    order = list(range(n))
    rng = random.Random(seed)
    while n > 1 and order == list(range(n)):
        rng.shuffle(order)
    return order


# ---------- 体験ワーク（画面） ----------

PLAY_CSS = """
body{background:#f3f6f7}header{background:var(--c);color:#fff;padding:28px 20px 60px}
.in{max-width:760px;margin:0 auto}header p{opacity:.92}h1{font-size:1.6rem;line-height:1.4}
main{padding:0 16px 48px;margin-top:-40px}.bar{display:flex;gap:6px;margin-top:16px}
.bar i{flex:1;height:8px;border-radius:8px;background:#ffffff55}.bar i.now{background:#fff}.bar i.done{background:#ffd566}
.step{background:#fff;border-radius:16px;box-shadow:0 6px 24px #1f2a331f;padding:28px 26px;scroll-margin-top:12px}
.kind{display:inline-block;background:var(--t);color:var(--c);font-weight:700;border-radius:6px;padding:2px 12px;font-size:.88rem}
h2{font-size:1.35rem;line-height:1.5;margin:8px 0 4px}.lead{color:#4d5b65}.q{font-size:1.1rem;font-weight:700;margin:16px 0 12px}
figure{margin:14px 0}figure img{border-radius:10px;border:1px solid #d8dfe3;margin:0 auto;max-height:340px}
button{font:inherit;cursor:pointer;min-height:48px;border-radius:10px;border:2px solid #b9c5cb;background:#fff;color:inherit;padding:8px 16px}
button:hover{border-color:var(--c)}:focus-visible{outline:3px solid #d97706;outline-offset:2px}
.opt{display:block;width:100%;text-align:left;margin:10px 0}.opt.good{border-color:#1f7a4a;background:#e9f6ee}.opt.bad{border-color:#b3392c;background:#fcefed}
.main{background:var(--c);border-color:var(--c);color:#fff;font-weight:700}.main:disabled{background:#93a4ac;border-color:#93a4ac;cursor:default}
.item{display:flex;align-items:center;gap:10px;border:2px solid #d8dfe3;border-radius:12px;padding:8px 12px;margin:10px 0;background:#fff}
.item b{color:var(--c);min-width:1.6em}.item span{flex:1}.item button{min-width:48px;padding:4px}
.item.good{border-color:#1f7a4a;background:#e9f6ee}.item.bad{border-color:#b3392c;background:#fcefed}
.sort{border:2px solid #d8dfe3;border-radius:12px;padding:12px;margin:12px 0}.sort.good{border-color:#1f7a4a;background:#e9f6ee}.sort.bad{border-color:#b3392c;background:#fcefed}
.pick{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.pick button{min-height:44px;padding:4px 16px}.pick button[aria-pressed=true]{background:var(--c);border-color:var(--c);color:#fff;font-weight:700}
.why{font-size:.95rem;margin-top:8px}textarea,input[type=text]{font:inherit;width:100%;border:2px solid #b9c5cb;border-radius:10px;padding:12px;background:#fff;color:inherit}
textarea{min-height:130px}.inrow{display:flex;align-items:center;gap:10px}input[type=text]{max-width:280px}
.fb{border-left:6px solid var(--c);background:var(--t);border-radius:0 10px 10px 0;padding:14px 18px;margin-top:18px}.fb strong{display:block}
.fb.good{border-color:#1f7a4a;background:#e9f6ee}.fb.bad{border-color:#b3392c;background:#fcefed}
.fb label{display:flex;gap:10px;align-items:flex-start;padding:6px 0;cursor:pointer}.fb input{width:22px;height:22px;margin-top:4px;flex:none;accent-color:var(--c)}
.act{display:flex;flex-wrap:wrap;gap:12px;margin-top:20px}.nav{display:flex;justify-content:space-between;gap:12px;margin-top:20px}
.list{padding-left:1.3em;margin:10px 0}.small{font-size:.9rem;color:#4d5b65}[hidden]{display:none!important}
@media(max-width:520px){.step{padding:22px 16px}h1{font-size:1.35rem}.nav button{flex:1}}
@media print{header{padding-bottom:20px}main{margin-top:0}.nav,.act{display:none}}
"""

PLAY_JS = r"""
(function(){
var D=JSON.parse(document.getElementById('data').textContent),A=D.play,N=A.length,at=0,state=A.map(function(){return null;});
var box=document.getElementById('box'),bar=document.getElementById('bar');
function el(t,c,x){var e=document.createElement(t);if(c){e.className=c;}if(x!==undefined){e.textContent=x;}return e;}
function btn(x,c,f){var b=el('button',c,x);b.type='button';b.onclick=f;return b;}
function fb(host,good,head,text){var o=host.querySelector('.fb');if(o){o.remove();}
  var f=el('div','fb'+(good===null?'':good?' good':' bad'));f.setAttribute('role','status');f.append(el('strong','',head));
  if(text){f.append(el('div','',text));}host.append(f);return f;}
function finish(i,ok){if(state[i]!==true){state[i]=ok;}draw();var n=document.getElementById('next');if(n){n.disabled=false;}}
function draw(){bar.textContent='';A.forEach(function(_,i){var s=el('i',i===at?'now':state[i]!==null?'done':'');bar.append(s);});
  bar.setAttribute('aria-label','全'+N+'問のうち、'+state.filter(function(x){return x!==null;}).length+'問が終わりました');}
function norm(s){return s.normalize('NFKC').replace(/[\s,、。]/g,'').toLowerCase();}
var make={
 predict:function(a,i,h){h.append(el('p','q',a.question));var g=el('div');a.options.forEach(function(o){g.append(btn(o,'opt',function(){
   g.querySelectorAll('button').forEach(function(b){b.classList.remove('good');b.disabled=true;});this.classList.add('good');
   fb(h,null,'予想できました。答え合わせです',a.reveal);finish(i,true);}));});h.append(g);},
 order:function(a,i,h){var cur=a.mix.slice(),l=el('div');h.append(l);
   function show(f){l.textContent='';cur.forEach(function(k,p){var r=el('div','item');r.append(el('b','',String(p+1)),el('span','',a.items[k]));
     [[-1,'↑','上へ'],[1,'↓','下へ']].forEach(function(m){var b=btn(m[1],'',function(){var q=p+m[0];cur.splice(p,1);cur.splice(q,0,k);show([k,m[0]]);});
       b.setAttribute('aria-label',a.items[k]+' を'+m[2]);b.disabled=p+m[0]<0||p+m[0]>=cur.length;b.dataset.k=k+'/'+m[0];r.append(b);});l.append(r);});
     if(f){var b=l.querySelector('[data-k="'+f[0]+'/'+f[1]+'"]');if(b.disabled){b=l.querySelector('[data-k="'+f[0]+'/'+(-f[1])+'"]');}b.focus();}}
   show();var act=el('div','act');act.append(btn('答え合わせ','main',function(){var ok=0;[].forEach.call(l.children,function(r,p){var g=cur[p]===p;ok+=g;r.classList.remove('good','bad');r.classList.add(g?'good':'bad');});
     var all=ok===cur.length;fb(h,all,all?'順番どおりです':cur.length+'このうち、'+ok+'こ合っています',all?a.note:'赤い所を動かして、もう一度試しましょう。');if(all){finish(i,state[i]!==false);}else if(state[i]===null){finish(i,false);}}));h.append(act);},
 sort:function(a,i,h){var ans={},rows=[];a.mix.forEach(function(k){var it=a.items[k],r=el('div','sort');r.append(el('div','',it.text));var p=el('div','pick');
   a.groups.forEach(function(g){var b=btn(g,'',function(){ans[k]=g;p.querySelectorAll('button').forEach(function(x){x.setAttribute('aria-pressed',x===b);});r.classList.remove('good','bad');var w=r.querySelector('.why');if(w){w.remove();}go.disabled=Object.keys(ans).length<a.items.length;});b.setAttribute('aria-pressed',false);p.append(b);});
   r.append(p);h.append(r);rows.push([k,r]);});
   var go=btn('答え合わせ','main',function(){var ok=0;rows.forEach(function(x){var it=a.items[x[0]],g=ans[x[0]]===it.group;ok+=g;x[1].classList.remove('good','bad');x[1].classList.add(g?'good':'bad');
     var w=x[1].querySelector('.why');if(w){w.remove();}x[1].append(el('div','why',(g?'○ ':'× ')+it.why));});var all=ok===rows.length;
     fb(h,all,all?'全部、正しく分けられました':rows.length+'このうち、'+ok+'こ合っています',all?a.note:'× の理由を読んで、選び直してみましょう。');if(all){finish(i,state[i]!==false);}else if(state[i]===null){finish(i,false);}});
   go.disabled=true;var act=el('div','act');act.append(go);h.append(act);},
 decide:function(a,i,h){h.append(el('p','q',a.situation));a.mix.forEach(function(k){var o=a.options[k];h.append(btn(o.text,'opt',function(){this.classList.add(o.good?'good':'bad');
   fb(h,o.good,o.good?'よい判断です':'こうなります',o.result+(o.good&&a.note?'\n'+a.note:''));h.querySelector('.fb').style.whiteSpace='pre-line';if(!o.good){h.querySelector('.fb').append(el('div','small','別の選び方も試してみましょう。'));}
   if(o.good){finish(i,state[i]!==false);}else if(state[i]===null){finish(i,false);}}));});},
 fill:function(a,i,h){var l=el('label','q',a.question);l.htmlFor='in'+i;h.append(l);var t=el('input');t.type='text';t.id='in'+i;t.autocomplete='off';var r=el('div','inrow');r.append(t);if(a.unit){r.append(el('span','',a.unit));}h.append(r);var miss=0;
   function chk(){if(!t.value.trim()){t.focus();return;}var u=a.unit?norm(a.unit):'',v=norm(t.value);if(u&&v.endsWith(u)){v=v.slice(0,-u.length);}
     var ok=a.answers.some(function(x){return norm(x)===v;});if(ok){fb(h,true,'正解です',a.note);finish(i,miss===0);}else{miss++;var f=fb(h,false,'もう一度考えてみましょう',miss>1?'':'問題の数字や条件を、もう一度見てみてください。');
     if(miss>1){f.append(btn('答えと考え方を見る','',function(){fb(h,null,'答え：'+a.answers[0]+(a.unit||''),a.note);}));}if(state[i]===null){finish(i,false);}}}
   t.onkeydown=function(e){if(e.key==='Enter'&&!e.isComposing){chk();}};var act=el('div','act');act.append(btn('答え合わせ','main',chk));h.append(act);},
 recall:function(a,i,h){var l=el('label','q',a.question);l.htmlFor='in'+i;h.append(l,el('p','small','教材を見ずに書いてみましょう。思い出そうとすること自体が、練習になります。'));var t=el('textarea');t.id='in'+i;h.append(t);
   var act=el('div','act'),b=btn('見くらべる','main',function(){var f=fb(h,null,'書けていた内容に、チェックを付けましょう','');a.points.forEach(function(p){var L=el('label'),c=el('input');c.type='checkbox';c.onchange=function(){var n=f.querySelectorAll('input:checked').length;state[i]=n===a.points.length;draw();};L.append(c,el('span','',p));f.append(L);});if(a.note){f.append(el('div','small',a.note));}b.disabled=true;finish(i,false);});b.disabled=true;
   t.oninput=function(){b.disabled=!t.value.trim();};act.append(b);h.append(act);}
};
function build(i){var a=A[i],s=el('section','step');s.append(el('span','kind',a.kind+'　'+(i+1)+' / '+N));var h=el('h2','',a.title);h.tabIndex=-1;s.append(h);if(a.lead){s.append(el('p','lead',a.lead));}
  if(a.img){var f=el('figure'),m=el('img');m.src=a.img;m.alt=a.title;f.append(m);s.append(f);}make[a.type](a,i,s);s.hidden=true;return s;}
var pages=A.map(function(_,i){var s=build(i);box.append(s);return s;});
function retry(i){var s=build(i);pages[i].replaceWith(s);pages[i]=s;state[i]=null;go(i);}
var end=el('section','step');end.hidden=true;box.append(end);
var nav=el('div','nav');box.append(nav);
function go(i,first){at=i;pages.concat(end).forEach(function(p,k){p.hidden=k!==i;});nav.textContent='';
  if(i>0){nav.append(btn('← 前へ','',function(){go(i-1);}));}else{nav.append(el('span'));}
  if(i<N){var n=btn(i===N-1?'まとめへ →':'次へ →','main',function(){go(i+1);});n.id='next';n.disabled=state[i]===null;nav.append(n);}
  if(i===N){end.textContent='';var h=el('h2','','おつかれさまでした');h.tabIndex=-1;end.append(h);var again=A.filter(function(_,k){return state[k]!==true;});
    if(again.length){end.append(el('p','','もう一度試すと、身につきやすい活動です。'));var u=el('ul','list');again.forEach(function(a){var l=el('li');l.append(btn(a.title,'',function(){retry(A.indexOf(a));}));l.style.margin='8px 0';u.append(l);});end.append(u);}
    else{end.append(el('p','','すべて、自分の力でできました。'));}
    end.append(el('p','q','次にすること'));var o=el('ol','list');D.practice.forEach(function(p){o.append(el('li','',p.when+'：'+p.task));});end.append(o);}
  draw();if(!first){(i<N?pages[i]:end).querySelector('h2').focus({preventScroll:true});window.scrollTo({top:0,behavior:'instant'});}}
go(0,true);
})();
"""


def play_html(d, lesson, unit, colors, waiting):
    acts, decided = [], 0
    for i, a in enumerate(d["play"]):
        x = {k: v for k, v in a.items() if k not in ("image", "section", "goal")}
        x["kind"] = PLAY[a["type"]]
        if a["type"] in ("order", "sort"):
            x["mix"] = mixed(len(a["items"]), f"{i}{a['title']}")
        if a["type"] == "decide":
            good = next(k for k, o in enumerate(a["options"]) if o["good"])
            order = [k for k in mixed(len(a["options"]), f"{i}{a['title']}") if k != good]
            decided += 1  # 正解の位置が偏らないように、問題ごとにずらす
            order.insert((decided * 2 - 1) % len(a["options"]) if len(a["options"]) != 2 else decided % 2, good)
            x["mix"] = order
        if "image" in a:
            x["img"] = data_uri(a, unit)
        acts.append(x)
    payload = json.dumps({"play": acts, "practice": d["practice"]}, ensure_ascii=False).replace("<", "\\u003c")
    goals = "".join(f"<li>{E(g['text'])}</li>" for g in d["goals"])
    body = (f'<header><div class="in"><p>{E(lesson["phase_title"])}　体験ワーク</p><h1>{E(lesson["title"])}</h1>'
            f'<div class="bar" id="bar" role="img"></div></div></header><main><div class="in" id="box"></div>'
            f'<div class="in"><p class="small" style="margin-top:28px">できるようになること</p><ul class="list small">{goals}</ul>'
            f'<p class="small">書いた内容は、どこにも送信・保存されません。ページを閉じると消えます。</p>'
            f"<noscript><p>この教材を使うには、ブラウザのJavaScriptを有効にしてください。ワークブックでも同じ内容を学べます。</p></noscript></div></main>")
    script = f'<script type="application/json" id="data">{payload}</script><script>{PLAY_JS}</script>'
    return page(f"体験ワーク｜{lesson['title']}", PLAY_CSS, body, colors, waiting, script)


# ---------- 印刷する教材 ----------

PRINT_CSS = """
@page{size:A4;margin:13mm 15mm 12mm}body{font-size:11pt;line-height:1.65;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.sheet{max-width:180mm;margin:0 auto}.keep{break-inside:avoid}.new{break-before:page}
.head{border-bottom:3px solid var(--c);padding-bottom:3mm;margin-bottom:5mm;display:flex;justify-content:space-between;align-items:flex-end;gap:8mm}
.head p{color:var(--c);font-weight:700;font-size:10pt}h1{font-size:19pt;line-height:1.35}.name{white-space:nowrap;font-size:10pt}.name span{display:inline-block;width:45mm;border-bottom:1px solid #333}
h2{font-size:14pt;color:var(--c);margin:7mm 0 2.5mm;break-after:avoid}h3{font-size:12pt;break-after:avoid}
.goal{background:var(--t);border-radius:3mm;padding:4mm 6mm}.goal li{margin:1mm 0}ul,ol{padding-left:1.4em}
.task{break-inside:avoid;border:1px solid #c3cdd2;border-radius:3mm;padding:4.5mm 5mm;margin:0 0 5mm}
.tag{display:inline-block;background:var(--c);color:#fff;font-weight:700;font-size:9pt;border-radius:1mm;padding:0 2.5mm;margin-right:2.5mm;vertical-align:1pt}
.ex{color:#4d5b65;font-size:10pt;background:#f4f6f7;border-radius:2mm;padding:2mm 3.5mm;margin-top:2.5mm}
.line{border-bottom:1px solid #8b989f;height:9.5mm}.draw{border:1px dashed #8b989f;border-radius:2mm;height:56mm;margin-top:3mm}
table{border-collapse:collapse;width:calc(100% - 2px);margin-left:1px;margin-top:3mm;table-layout:fixed}th{background:var(--t);text-align:left}th,td{border:1px solid #9fabb1;padding:2.2mm 3mm;vertical-align:top;font-size:10.5pt}
tr{break-inside:avoid}td.blank{height:14mm}figure{margin:3mm auto;max-width:120mm}figure img{max-height:75mm;margin:0 auto}
.sq{display:inline-block;width:4.2mm;height:4.2mm;border:1.5px solid #4d5b65;border-radius:.8mm;vertical-align:-.7mm;margin-right:2mm}
.cards .c{display:grid;grid-template-columns:1fr 1fr;height:44mm;break-inside:avoid;border:1px dashed #8b989f;margin-top:-1px}
.cards .c>div{padding:4mm 6mm;display:flex;flex-direction:column;justify-content:center;text-align:center}.cards .f{border-right:1px dotted #8b989f;background:var(--t);font-weight:700;font-size:13pt}
.cards small{font-weight:400;font-size:8.5pt;color:#4d5b65}.cards .b{font-size:11.5pt}.note{font-size:10pt;color:#4d5b65;margin:2mm 0 4mm}
.role{border:1px dashed #8b989f;padding:5mm 6mm;break-inside:avoid;margin-top:-1px}.role h3{color:var(--c)}
.pair{display:grid;grid-template-columns:1fr 1fr}.pair .role{margin-left:-1px}.ans{border-left:4px solid var(--c);background:var(--t);padding:2.5mm 4mm;margin:2mm 0;break-inside:avoid}
.min{width:16mm}.do{width:36mm}.w{width:44mm}@media screen{body{background:#e9edef}.sheet{background:#fff;max-width:210mm;padding:15mm;margin:8mm auto}}
"""


def head(lesson, name, sign=True):
    mark = '<div class="name">名前 <span></span></div>' if sign else ""
    return (f'<div class="head"><div><p>{E(lesson["phase_title"])}　第{lesson["lesson_no"]:02d}単元　{name}</p>'
            f'<h1>{E(lesson["title"])}</h1></div>{mark}</div>')


def table(headers, rows, blanks=True, widths=()):
    cls = [f' class="{w}"' if w else "" for w in widths] or [""] * len(headers)
    top = "".join(f"<th{c}>{E(h)}</th>" for h, c in zip(headers, cls))
    body = "".join("<tr>" + "".join(f"<td>{E(c)}</td>" if c.strip() or not blanks else '<td class="blank"></td>' for c in r) + "</tr>"
                   for r in rows)
    return f"<table><tr>{top}</tr>{body}</table>"


def workbook(d, lesson, unit):
    goals = "".join(f"<li>{E(g['text'])}</li>" for g in d["goals"])
    out = [f'<div class="sheet">{head(lesson, "ワークブック")}<div class="goal"><strong>できるようになること</strong><ul>{goals}</ul></div><h2>やってみる</h2>']
    for i, w in enumerate(d["worksheet"], 1):
        area = {"table": lambda: table(w["headers"], w["rows"]), "draw": lambda: '<div class="draw"></div>'}.get(
            w["type"], lambda: '<div class="line"></div>' * w.get("lines", 4))()
        ex = f'<p class="ex">例：{E(w["example"])}</p>' if "example" in w else ""
        out.append(f'<div class="task"><h3><span class="tag">{i}　{SHEETS[w["type"]]}</span>{E(w["title"])}</h3>'
                   f'<p>{E(w["prompt"])}</p>{picture(w, unit)}{ex}{area}</div>')
    rub = [[d["goals"][int(r["goal"]) - 1]["text"]] + ["□ " + x for x in r["levels"]] for r in sorted(d["rubric"], key=lambda r: r["goal"])]
    out.append(f'</div><div class="sheet new"><h2 style="margin-top:0">いまの自分を確かめる</h2><p>当てはまる所に印を付けます。低い所があれば、そこが次に練習する所です。</p>'
               f'{table(["できるようになること", "これから", "できた", "人に教えられる"], rub, False)}<h2>ふり返る</h2>')
    out += [f'<div class="task"><h3>{E(q)}</h3>' + '<div class="line"></div>' * 2 + "</div>" for q in d["reflection"]]
    plan = "".join(f"<tr><td><strong>{E(p['when'])}</strong><br>　　月　　日</td><td>{E(p['task'])}</td><td><span class=\"sq\"></span>{E(p['done'])}</td></tr>" for p in d["practice"])
    out.append(f"<div class=\"keep\"><h2>日を空けて、もう一度</h2><p>一度に長くやるより、日を空けて思い出すほうが身につきやすくなります。先に日付を書いておきましょう。</p>"
               f'<table><tr><th class="do">いつ</th><th>すること</th><th class="w">できたら印</th></tr>{plan}</table></div></div>')
    return "".join(out)


def cards(d, lesson):
    row = "".join(f'<div class="c"><div class="f"><small>{i}　問い</small>{E(c["front"])}</div><div class="b"><small>答え</small>{E(c["back"])}</div></div>'
                  for i, c in enumerate(d["cards"], 1))
    return (f'<div class="sheet cards">{head(lesson, "おぼえるカード", False)}<p class="note">横の点線で切り、中央で折ります。問いを読み、'
            f'<strong>声に出して答えてから</strong>裏を見ます。答えられたカードは3日後、答えられなかったカードは翌日にもう一度。</p>{row}</div>')


def group(d, lesson):
    out = []
    for n, s in enumerate(d.get("scenarios", [])):
        roles = "".join(f'<div class="role"><h3>{E(r["name"])}</h3><p>{E(r["brief"])}</p></div>' for r in s["roles"])
        watch = "".join(f'<p><span class="sq"></span>{E(w)}</p>' for w in s["watch"])
        talk = "".join(f"<li>{E(q)}</li>" for q in s["debrief"])
        out.append(f'<div class="sheet{" new" if n else ""}">{head(lesson, "グループ活動", False)}<h2 style="margin-top:0">ロールプレイ：{E(s["title"])}</h2>'
                   f'<div class="goal"><strong>場面</strong><p>{E(s["situation"])}</p></div>'
                   f'<ol style="margin:3mm 0"><li>役を決め、自分の役のカードだけを読む（1分）</li><li>演じる（3分）。見る人は、下の「見る人のカード」に印を付ける</li><li>話し合う（3分）。役を替えて、もう一度</li></ol>'
                   f'<p class="note">点線で切って、一人ずつ渡します。</p><div class="pair">{roles}</div><div class="role"><h3>見る人のカード</h3>{watch}</div>'
                   f'<h2>終わったら話し合う</h2><ul>{talk}</ul><p class="ex">一人で学ぶとき：{E(s["solo"])}</p></div>')
    if "group" in d:
        g = d["group"]
        steps = "".join(f"<li>{E(x)}</li>" for x in g["steps"])
        lines = '<div class="line"></div>' * (3 if len(g["steps"]) <= 4 else 2)
        out.append(f'<div class="sheet{" new" if out else ""}">{head(lesson, "グループ活動", False)}<h2 style="margin-top:0">話し合い：{E(g["title"])}</h2>'
                   f'<p>{E(g["size"])}　／　{g["minutes"]}分</p><div class="goal"><strong>問い</strong><p style="font-size:13pt;font-weight:700">{E(g["question"])}</p></div>'
                   f"<h2>進め方</h2><ol>{steps}</ol><h2>まず、自分の考え</h2>" + lines +
                   "<h2>ほかの人の考えで、なるほどと思ったこと</h2>" + lines +
                   f"<h2>グループの答え</h2><p>{E(g['share'])}</p>" + lines + "</div>")
    return "".join(out)


def answer(a):
    kind = a["type"]
    if kind == "predict":
        return a["reveal"]
    if kind == "order":
        return " → ".join(a["items"]) + ("\n" + a["note"] if "note" in a else "")
    if kind == "sort":
        return "\n".join(f"{g}：" + "、".join(i["text"] for i in a["items"] if i["group"] == g) for g in a["groups"])
    if kind == "decide":
        good = next(o for o in a["options"] if o["good"])
        return f"{good['text']}\n{good['result']}"
    if kind == "fill":
        return f"{a['answers'][0]}{a.get('unit', '')}\n{a['note']}"
    return "ふくまれるとよい内容：" + "、".join(a["points"])


def guide(d, lesson):
    g = d["guide"]
    total = sum(t["minutes"] for t in g["timeline"])
    goals = "".join(f"<li>{E(x['text'])}<br><small>できた証拠：{E(x['evidence'])}</small></li>" for x in d["goals"])
    at, rows = 0, []
    for t in g["timeline"]:
        rows.append([f"{at}〜{at + t['minutes']}分", t["do"], f"「{t['say']}」", t["watch"]])
        at += t["minutes"]
    out = [f'<div class="sheet">{head(lesson, "講師用　進行ガイド", False)}<div class="goal"><strong>ゴール</strong><ul>{goals}</ul></div>'
           f'<h2>準備</h2><p>人数：{E(g["people"])}　／　合計 {total}分</p><ul>' + "".join(f"<li>{E(p)}</li>" for p in g["prepare"]) +
           f'</ul><h2>時間割と声かけ</h2>{table(["時間", "すること", "声かけの例", "見る所"], rows, False, ("min", "do", "", "w"))}'
           f'<h2>つまずいたとき</h2>{table(["ようす", "助け方"], [[s["sign"], s["help"]] for s in g["stuck"]], False)}'
           f'<p class="note" style="margin-top:3mm">答えを先に言わず、「どうしてそう思いましたか」と聞きます。待つ時間は、5秒を目安に長めに取ります。</p></div>'
           f'<div class="sheet new"><h2 style="margin-top:0">体験ワークの答え</h2>']
    out += [f'<div class="ans"><strong>{i}　{E(a["title"])}</strong><p>{E(answer(a))}</p></div>' for i, a in enumerate(d["play"], 1)]
    out.append("<h2>ワークブックの答えの例</h2>")
    out += [f'<div class="ans"><strong>{i}　{E(w["title"])}</strong><p>{E(w["answer"])}</p></div>' for i, w in enumerate(d["worksheet"], 1)]
    for s in d.get("scenarios", []):
        out.append(f'<div class="keep"><h2>ロールプレイ（{E(s["title"])}）で引き出すこと</h2><ul>' + "".join(f"<li>{E(q)}</li>" for q in s["watch"] + s["debrief"]) + "</ul></div>")
        if "model" in s:
            out.append('<div class="ans"><strong>やり取りの例</strong>' + "".join(f"<p>{E(m)}</p>" for m in s["model"]) + "</div>")
    return "".join(out) + "</div>"


# ---------- PDF ----------

def browsers():
    names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge", "microsoft-edge")
    found = [shutil.which(n) for n in names]
    found += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    for base in filter(None, (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA"))):
        found += [f"{base}/Google/Chrome/Application/chrome.exe", f"{base}/Microsoft/Edge/Application/msedge.exe"]
    for home in (os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "", str(Path.home() / ".cache/ms-playwright"),
                 str(Path.home() / "Library/Caches/ms-playwright"), "/opt/pw-browsers"):
        if home:
            found += sorted(glob.glob(f"{home}/chromium*/chrome-*/*hell*") + glob.glob(f"{home}/chromium*/chrome-linux*/chrome"))
    return [f for f in dict.fromkeys(found) if f and Path(f).is_file() and os.access(f, os.X_OK)]


def to_pdf(browser, source, target):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as tmp:
        cmd = [browser, "--headless", "--disable-gpu", "--no-first-run", "--disable-background-networking",
               "--disable-component-update", "--disable-sync", "--no-default-browser-check",
               "--host-resolver-rules=MAP * ~NOTFOUND", f"--user-data-dir={tmp}",
               "--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={target}", source.as_uri()]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            cmd.insert(1, "--no-sandbox")
        try:
            subprocess.run(cmd, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            pass
    return target.is_file() and target.read_bytes()[:5] == b"%PDF-"


# ---------- 実行 ----------

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="アクティブラーニング用の教材を作る")
    ap.add_argument("command", choices=("check", "build"))
    ap.add_argument("source", type=Path, help="活動.json")
    ap.add_argument("--lesson", type=Path, required=True, help="教材の親フォルダ")
    ap.add_argument("--images", type=Path, help="活動だけで使う図のフォルダ")
    ap.add_argument("--no-pdf", action="store_true", help="PDFにせず、印刷できるHTMLにする")
    args = ap.parse_args()
    global IMAGES
    IMAGES = args.images.expanduser().resolve() if args.images else None
    rep = kit.Report()
    try:
        units = kit.find_units(args.lesson.expanduser().resolve())
        if len(units) > 1:
            raise ValueError("単元ごとに作ります。--lesson に一つの単元のフォルダを指定してください")
        base, path = units[0]
        unit, lesson = path.parent.parent, kit.load(path)
        if not kit.check_lesson(lesson, path, kit.Report()):
            raise ValueError("先に教材（lesson01.json）のエラーを直してください")
        d = kit.load(args.source.expanduser().resolve())
        d.pop("_lesson", None)
        Check(d, lesson, unit, rep).run()
    except (ValueError, OSError) as e:
        rep.error(str(e))
    for m in rep.errors:
        print(f"エラー: {m}")
    for m in rep.warnings:
        print(f"警告: {m}")
    if rep.errors:
        print(f"\n{len(rep.errors)}件のエラーがあります。活動データを直してください。")
        return 1
    if args.command == "check":
        print("活動データは正しい形です。")
        return 0

    state = kit.expert_state(base)
    if state is None:
        print("エラー: 先に制作メモの「専門家の確認」を書いてください")
        return 1
    waiting, colors = state == "必要", COLORS[d.get("color", "teal")]
    out = base / "materials"
    (out / "講師用").mkdir(parents=True, exist_ok=True)
    prints = {"ワークブック": workbook(d, lesson, unit), "おぼえるカード": cards(d, lesson),
              "グループ活動": group(d, lesson), "講師用/進行ガイド": guide(d, lesson)}
    (out / "体験ワーク.html").write_text(play_html(d, lesson, unit, colors, waiting), encoding="utf-8")
    made, tools = ["体験ワーク.html"], [] if args.no_pdf else browsers()
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in prints.items():
            text = page(f"{name.split('/')[-1]}｜{lesson['title']}", PRINT_CSS, body, colors, waiting)
            for ext in (".pdf", ".html"):
                (out / f"{name}{ext}").unlink(missing_ok=True)
            src = Path(tmp) / "p.html"
            src.write_text(text, encoding="utf-8")
            while tools and not to_pdf(tools[0], src, out / f"{name}.pdf"):
                tools.pop(0)
            if tools:
                made.append(f"{name}.pdf")
            else:
                (out / f"{name}.html").write_text(text, encoding="utf-8")
                made.append(f"{name}.html")
    d["_lesson"] = kit.lesson_mark(base, lesson)
    (out / "講師用/活動データ.json").write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("作りました: " + str(out))
    for name in made:
        print(f"- {name}")
    if not tools and not args.no_pdf:
        print("PDFを作れるブラウザがないため、印刷できるHTMLにしました（ブラウザの印刷からPDFにできます）。")
    if waiting:
        print("専門家の確認が済むまで、受講者に配らないでください。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
