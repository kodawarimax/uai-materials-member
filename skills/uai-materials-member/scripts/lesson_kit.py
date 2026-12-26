#!/usr/bin/env python3
"""U-AI 教材キット: lesson01.json から見本と原稿を作り、検品してZIPにまとめる。

  python3 lesson_kit.py build <親フォルダ>
  python3 lesson_kit.py check <親フォルダ>
  python3 lesson_kit.py pack  <親フォルダ> [--out 保存先] [--edition "PC編"] [--no-build]

Python 3.8以降の標準機能だけで動く。通信はしない。
終了コード: 0=成功 / 1=エラーあり / 2=使い方の誤り
"""
import argparse
import base64
import hashlib
import html
import json
import re
import sys
import unicodedata
import zipfile
from html.parser import HTMLParser
from pathlib import Path

HTML_NAME, MD_NAME, MEMO_NAME = "確認用.html", "教材原稿.md", "制作メモ.txt"
CATEGORIES = {"explanation": "説明", "operation": "操作", "practice": "練習",
              "quiz": "確認", "assignment": "課題", "next": "次へ"}
DEVICES = {"windows": "Windows", "mac": "Mac", "iphone": "iPhone", "android": "Android"}
BLOCKS = {"p": ("text",), "h3": ("text",), "list": ("items",),
          "img": ("src", "alt", "caption"), "a": ("href", "text")}
TOP_KEYS = ("lesson_no", "phase_title", "title", "lead", "duration", "level",
            "asset_base", "sections")
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml"}
MEMO_HEADINGS = ("コース名", "単元番号", "対象", "目的", "環境", "時間配分", "画像の由来と利用条件",
                 "参考資料とURL", "問題・課題・提出の有無", "未確認点", "画像待ち", "確認した範囲")
BANNED_EXT = {".php", ".sql", ".exe", ".msi", ".dmg", ".pkg", ".app", ".sh", ".bat", ".cmd",
              ".ps1", ".command", ".py", ".js", ".jar", ".env", ".pem", ".key"}
BANNED_NAMES = {"SKILL.md", "00_AIに渡す.txt"}
IGNORED = {".DS_Store", "Thumbs.db", "desktop.ini"}
PRIVATE = (("メールアドレス", r"[\w.+-]+@[\w-]+\.[\w.-]+"),
           ("電話番号", r"(?<![\d-])0\d{1,4}-\d{1,4}-\d{3,4}(?![\d-])"),
           ("会議の参加リンク", r"https?://(?:[\w-]+\.)*zoom\.us/(?:j|my)/\S+|https?://meet\.google\.com/[a-z]{3}-\S+"),
           ("認証キーらしい文字列", r"\b(?:sk-[\w-]{16,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|gh[pousr]_\w{20,})"))
EXPERT_WORDS = re.compile(r"症状|服薬|用量|診断|治療|血圧|妊娠|アレルギー|感電|ガス漏れ|確定申告|税務署|税額|控除|年金|労働基準|違約金|相続|投資|融資|応急手当|心肺蘇生")
SECRET_LABEL = "認証キーらしい文字列"
FILL_IN = "自社の決まりを記入"
PENDING, WAITING = "画像待ち", "専門家確認待ち"
NUMBERED = re.compile(r"^\s*(?:[①-⑳]|\d+[.．、)）]|Q\d|問\d|[ア-オA-E][　.．:：)）]|[^：\s]{1,8}：)")


class Report:
    def __init__(self):
        self.errors, self.warnings = [], []

    def error(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)


def nfc(value):
    return unicodedata.normalize("NFC", value)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


# ---------- 読み込み ----------

def find_units(root):
    """親フォルダ自身、または直下の各フォルダを単元として探す。"""
    for bases in ([root], sorted(d for d in root.iterdir() if d.is_dir())):
        units = []
        for base in bases:
            found = sorted(base.glob("course/*/data/lesson01.json"))
            if len(found) > 1:
                raise ValueError(f"{base.name}: 単元が複数あります。単元ごとにフォルダを分けてください")
            units += [(base, p) for p in found]
        if units:
            return units
    raise ValueError("course/単元ID/data/lesson01.json が見つかりません")


def load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError(f"{path.name}: UTF-8で保存されていません")
    except json.JSONDecodeError as e:
        raise ValueError(f"{path.name}: {e.lineno}行目付近が読めません（{e.msg}）")
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: 最上位は {{ }} の形にしてください")
    return data


# ---------- JSONの検品 ----------

def parse_duration(text):
    """「約1時間15分30秒」を秒にする。読めなければ None。"""
    text = unicodedata.normalize("NFKC", text)
    total, hit = 0, False
    for unit, sec in (("時間", 3600), ("分", 60), ("秒", 1)):
        m = re.search(r"(\d+(?:\.\d+)?)\s*" + unit, text)
        if m:
            total, hit = total + float(m.group(1)) * sec, True
    return total if hit else None


def check_src(src, unit_dir, where, rep):
    if not src.startswith("images/lesson01/") or "\\" in src or ".." in src.split("/"):
        rep.error(f"{where}: 画像は images/lesson01/ で始まる相対パスにしてください（{src}）")
        return False
    if Path(src).suffix.lower() not in MIME:
        rep.error(f"{where}: 対応していない画像形式です（{src}）")
        return False
    folder = unit_dir
    for part in src.split("/"):  # 大文字小文字を区別しないPCでも違いを見つける
        names = {nfc(p.name): p for p in folder.iterdir()} if folder.is_dir() else {}
        if nfc(part) not in names:
            rep.error(f"{where}: 画像がありません。大文字・小文字も確認してください（{src}）")
            return False
        folder = names[nfc(part)]
    return True


def check_block(block, unit_dir, where, rep):
    if not isinstance(block, dict) or block.get("type") not in BLOCKS:
        rep.error(f"{where}: type は {'・'.join(BLOCKS)} のいずれかにしてください")
        return False
    kind, ok = block["type"], True
    for key in BLOCKS[kind]:
        value = block.get(key)
        good = (isinstance(value, list) and value and all(is_text(v) for v in value)
                if key == "items" else is_text(value))
        if not good:
            rep.error(f"{where}: {kind} の {key} が空か、形式が違います")
            ok = False
    extra = set(block) - {"type", "device", "device_label", *BLOCKS[kind]}
    if extra:
        rep.error(f"{where}: 使えない項目があります（{'、'.join(sorted(extra))}）")
    if ok and kind == "img":
        ok = check_src(block["src"], unit_dir, where, rep)
    if ok and kind == "a" and not re.match(r"https?://", block["href"]):
        rep.error(f"{where}: リンクは https:// で始めてください（{block['href']}）")
        ok = False
    if "device" in block or "device_label" in block:
        dev = block.get("device")
        if dev not in DEVICES or block.get("device_label") != DEVICES[dev]:
            rep.error(f"{where}: device と device_label の組み合わせが正しくありません")
            ok = False
    return ok


def check_devices(section, declared, where, rep):
    runs = [key for key, _ in device_runs(section["blocks"])]
    if runs.count(True) > 1:
        rep.error(f"{where}: 端末別の説明は、セクション内の一か所にまとめてください")
    order, prev = [], None
    for b in section["blocks"]:
        dev = b.get("device")
        if dev and dev != prev:
            if dev in order:
                rep.error(f"{where}: {DEVICES[dev]} の説明が分かれています")
            order.append(dev)
            if b["type"] != "h3":
                rep.error(f"{where}: {DEVICES[dev]} の先頭は h3 にしてください")
        prev = dev
    labels = [DEVICES[d] for d in order]
    if order and not runs.count(True) > 1:
        if [d for d in declared if d in labels] != labels:
            rep.error(f"{where}: 端末の順番か種類が devices と合っていません")
        elif set(declared) != set(labels):
            rep.warn(f"{where}: 説明のない端末があります（{'、'.join(d for d in declared if d not in labels)}）")
    return set(labels)


def check_lesson(data, path, rep):
    """構造を確かめる。HTML等を生成できる状態なら True。"""
    unit_dir, before = path.parent.parent, len(rep.errors)
    for key in TOP_KEYS:
        if key not in data:
            rep.error(f"JSON: {key} がありません")
    extra = set(data) - set(TOP_KEYS) - {"devices"}
    if extra:
        rep.error(f"JSON: 使えない項目があります（{'、'.join(sorted(extra))}）")
    for key in ("phase_title", "title", "lead", "duration", "level", "asset_base"):
        if key in data and not is_text(data[key]):
            rep.error(f"JSON: {key} に文章を入れてください")
    no = data.get("lesson_no")
    if type(no) is not int or no < 1:
        rep.error("JSON: lesson_no は1以上の整数にしてください")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", unit_dir.name):
        rep.error(f"単元ID「{unit_dir.name}」は英小文字・数字・ハイフンにしてください")
    if data.get("asset_base") != f"course/{unit_dir.name}":
        rep.error(f"JSON: asset_base は course/{unit_dir.name} にしてください")

    declared = data.get("devices", [])
    canonical = [d for d in DEVICES.values() if isinstance(declared, list) and d in declared]
    if "devices" in data and (not declared or declared != canonical):
        rep.error("JSON: devices は Windows、Mac、iPhone、Android の順で、使う端末だけを入れてください")
        declared = canonical

    sections = data.get("sections")
    if not isinstance(sections, list) or not sections:
        rep.error("JSON: sections が空です")
        return False
    ids, total, used = set(), 0, set()
    for n, sec in enumerate(sections, 1):
        where = f"セクション{n:02d}"
        if not isinstance(sec, dict):
            rep.error(f"{where}: 形式が違います")
            continue
        extra = set(sec) - {"id", "title", "category", "duration_seconds", "blocks"}
        if extra:
            rep.error(f"{where}: 使えない項目があります（{'、'.join(sorted(extra))}）")
        sid = sec.get("id")
        if not isinstance(sid, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", sid):
            rep.error(f"{where}: id は英字で始まる英小文字・数字・ハイフンにしてください")
        elif sid in ids:
            rep.error(f"{where}: id「{sid}」が重複しています")
        else:
            ids.add(sid)
        if not is_text(sec.get("title")):
            rep.error(f"{where}: title がありません")
        elif re.match(r"\s*[0-9０-９]{1,2}[\s　.．:：]", sec["title"]):
            rep.warn(f"{where}: 見出しの番号は自動で付きます。title の番号が不要か要確認")
        if sec.get("category") not in CATEGORIES:
            rep.error(f"{where}: category は {'・'.join(CATEGORIES)} のいずれかにしてください")
        secs = sec.get("duration_seconds")
        if type(secs) is not int or secs < 1:
            rep.error(f"{where}: duration_seconds は正の整数にしてください")
        else:
            total += secs
        blocks = sec.get("blocks")
        if not isinstance(blocks, list) or not blocks:
            rep.error(f"{where}: blocks が空です")
            continue
        results = [check_block(b, unit_dir, f"{where} ブロック{i}", rep) for i, b in enumerate(blocks, 1)]
        if all(results):
            used |= check_devices(sec, declared, where, rep)
    if set(declared) - used and len(rep.errors) == before:
        rep.error(f"JSON: devices にあるのに説明がない端末があります（{'、'.join(sorted(set(declared) - used))}）")

    if is_text(data.get("duration")):
        shown = parse_duration(data["duration"])
        if shown is None:
            rep.error("JSON: duration は「約15分」のように書いてください")
        elif abs(shown - total) > 30:
            rep.error(f"時間が合いません: 表示は{data['duration']}、合計は{total // 60}分{total % 60:02d}秒です")
    if len(rep.errors) > before:
        return False
    first = sections[0]["blocks"]
    goal = next((i for i, b in enumerate(first) if b["type"] == "h3" and "ゴール" in b["text"]), None)
    if goal is None or goal + 1 >= len(first) or first[goal + 1]["type"] != "list":
        rep.warn("最初のセクションに「今日のゴール」（h3 と list）がありません。要確認")
    elif not 2 <= len(first[goal + 1]["items"]) <= 3:
        rep.warn("「今日のゴール」は2〜3個が目安です。要確認")
    return True


# ---------- 生成 ----------

def device_runs(blocks):
    """連続する「共通」「端末別」のまとまりに分ける。[(端末別か, blocks), ...]"""
    runs = []
    for b in blocks:
        key = "device" in b
        if not runs or runs[-1][0] != key:
            runs.append((key, []))
        runs[-1][1].append(b)
    return runs


def by_device(blocks):
    groups = {}
    for b in blocks:
        groups.setdefault(b["device"], []).append(b)
    return groups


def pending(data):
    return [b["text"] for s in data["sections"] for b in s["blocks"]
            if b["type"] == "p" and b["text"].lstrip().startswith(PENDING)]


def esc(value):
    return html.escape(value, quote=True)


def esc_br(value):
    return esc(value).replace("\n", "<br>")


def render_block(b, unit_dir):
    kind = b["type"]
    if kind == "h3":
        return f"<h3>{esc(b['text'])}</h3>"
    if kind == "p":
        cls = ' class="pending"' if b["text"].lstrip().startswith(PENDING) else ""
        return f"<p{cls}>{esc_br(b['text'])}</p>"
    if kind == "list":
        cls = ' class="numbered"' if all(NUMBERED.match(i) for i in b["items"]) else ""
        return f"<ul{cls}>" + "".join(f"<li>{esc_br(i)}</li>" for i in b["items"]) + "</ul>"
    if kind == "a":
        return (f'<p><a href="{esc(b["href"])}" target="_blank" rel="noopener noreferrer">'
                f"{esc(b['text'])}</a></p>")
    path = unit_dir / b["src"]
    uri = f"data:{MIME[path.suffix.lower()]};base64,{base64.b64encode(path.read_bytes()).decode()}"
    return (f'<figure><img src="{uri}" alt="{esc(b["alt"])}">'
            f"<figcaption>{esc(b['caption'])}</figcaption></figure>")


def render_flow(blocks, unit_dir, split):
    """h3ごとに区切る。操作画像があれば左に説明、右に画像。"""
    groups = []
    for b in blocks:
        if not groups or b["type"] == "h3":
            groups.append([])
        groups[-1].append(b)
    out = []
    for g in groups:
        texts = [render_block(b, unit_dir) for b in g if b["type"] != "img"]
        images = [render_block(b, unit_dir) for b in g if b["type"] == "img"]
        if split and texts and images:
            out.append(f'<div class="split"><div>{"".join(texts)}</div><div>{"".join(images)}</div></div>')
        else:
            out += [render_block(b, unit_dir) for b in g]
    return "\n".join(out)


def render_section(n, sec, unit_dir):
    split, parts = sec["category"] == "operation", []
    for is_device, blocks in device_runs(sec["blocks"]):
        if not is_device:
            parts.append(render_flow(blocks, unit_dir, split))
            continue
        groups = by_device(blocks)
        tabs = "".join(
            f'<button type="button" role="tab" id="tab-{sec["id"]}-{d}" data-device="{d}" '
            f'aria-controls="panel-{sec["id"]}-{d}">{DEVICES[d]}</button>' for d in groups)
        panels = "".join(
            f'<div class="panel" id="panel-{sec["id"]}-{d}" data-device="{d}" '
            f'aria-labelledby="tab-{sec["id"]}-{d}"><p class="device">{DEVICES[d]}</p>'
            f"{render_flow(bs, unit_dir, split)}</div>" for d, bs in groups.items())
        parts.append(f'<div class="tabs"><div class="tablist" role="tablist" '
                     f'aria-label="お使いの端末" hidden>{tabs}</div>{panels}</div>')
    body = "\n".join(parts)
    return (f'<section id="{sec["id"]}"><h2><span class="no">{n:02d}</span>{esc(sec["title"])}'
            f'<span class="cat">{CATEGORIES[sec["category"]]}</span></h2>\n{body}\n</section>')


CSS = """
:root{--ink:#1f2a33;--soft:#5a6872;--line:#d8dfe3;--accent:#0b6170;--tint:#eef5f6}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:#fff;color:var(--ink);line-height:1.85;overflow-wrap:anywhere;
font-family:"Hiragino Sans","Yu Gothic UI","Yu Gothic",Meiryo,"Noto Sans JP","Noto Sans CJK JP",sans-serif}
main,header{max-width:980px;margin:0 auto;padding:0 24px}header{padding-top:48px}
.course{color:var(--accent);font-weight:700;margin:0}h1{font-size:2rem;line-height:1.4;margin:.2em 0 .4em}
.meta{color:var(--soft);margin:0}.lead{font-size:1.1rem;margin:1.4em 0}
nav{background:var(--tint);border-radius:8px;padding:16px 24px;margin:28px 0}
nav p{margin:0;font-weight:700}nav ol{list-style:none;margin:.4em 0 0;padding:0}nav a{display:block;padding:4px 0}
a{color:var(--accent)}section{padding:20px 0 28px;border-top:1px solid var(--line)}
h2{font-size:1.45rem;line-height:1.5}.no{color:var(--accent);margin-right:.6em}
.cat{font-size:.8rem;font-weight:700;color:var(--accent);border:1px solid var(--accent);
border-radius:4px;padding:2px 8px;margin-left:.8em;vertical-align:middle;white-space:nowrap}
h3{font-size:1.12rem;margin:1.6em 0 .4em}ul{padding-left:1.4em}li{margin:.35em 0}
ul.numbered{list-style:none;padding-left:0}
.pending{border:2px dashed #a86800;background:#fff8ea;border-radius:8px;padding:12px 16px}
figure{margin:1.2em 0}img{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:8px}
figcaption{color:var(--soft);font-size:.9rem;margin-top:.4em}
figure{max-width:640px}.wait{background:#7a1f1f;color:#fff;font-weight:700;margin:0;padding:12px 24px;text-align:center}
.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:28px;align-items:start}
.tablist{display:flex;flex-wrap:wrap;gap:8px;margin:20px 0 8px}.tablist[hidden]{display:none}
.tablist button{font:inherit;min-height:44px;padding:6px 18px;border:1px solid var(--accent);
border-radius:8px;background:#fff;color:var(--accent);cursor:pointer}
.tablist button[aria-selected=true]{background:var(--accent);color:#fff;font-weight:700}
:focus-visible{outline:3px solid #d97706;outline-offset:2px}
.device{display:inline-block;margin:1em 0 0;font-weight:700;color:var(--accent)}
@media(max-width:720px){main,header{padding-left:18px;padding-right:18px}header{padding-top:28px}
h1{font-size:1.55rem}h2{font-size:1.25rem}.split{display:block}}
/* タブが使えるときは、端末名を重ねて出さない */
.tablist:not([hidden])~.panel .device{display:none}
@media print{.panel .device{display:inline-block!important}.tablist{display:none}.panel[hidden]{display:block!important}}
"""

JS = """
(function(){
  var sets=[].slice.call(document.querySelectorAll('.tabs'));
  function pick(set,device){
    var tabs=[].slice.call(set.querySelectorAll('[role=tab]'));
    if(!tabs.some(function(t){return t.dataset.device===device;})){return;}
    tabs.forEach(function(t){
      var on=t.dataset.device===device;
      t.setAttribute('aria-selected',on);t.tabIndex=on?0:-1;
      document.getElementById(t.getAttribute('aria-controls')).hidden=!on;
    });
  }
  function choose(tab){
    var top=tab.getBoundingClientRect().top;
    sets.forEach(function(s){pick(s,tab.dataset.device);});
    window.scrollBy({top:tab.getBoundingClientRect().top-top,behavior:'instant'});
  }
  sets.forEach(function(set){
    var list=set.querySelector('[role=tablist]'),tabs=[].slice.call(list.children);
    list.hidden=false;
    set.querySelectorAll('.panel').forEach(function(p){p.setAttribute('role','tabpanel');});
    pick(set,tabs[0].dataset.device);
    tabs.forEach(function(tab,i){
      tab.addEventListener('click',function(){choose(tab);});
      tab.addEventListener('keydown',function(e){
        var n={ArrowRight:i+1,ArrowLeft:i-1,Home:0,End:tabs.length-1}[e.key];
        if(n===undefined){return;}
        e.preventDefault();var next=tabs[(n+tabs.length)%tabs.length];
        choose(next);next.focus({preventScroll:true});
      });
    });
  });
})();
"""


def render_html(data, unit_dir, waiting=False):
    band = '<p class="wait">専門家の確認待ちです。確認が済むまで、受講者に配らないでください。</p>' if waiting else ""
    secs = data["sections"]
    toc = "".join(f'<li><a href="#{s["id"]}">{i:02d}　{esc(s["title"])}</a></li>' for i, s in enumerate(secs, 1))
    body = "\n".join(render_section(i, s, unit_dir) for i, s in enumerate(secs, 1))
    script = f"<script>{JS}</script>" if data.get("devices") else ""
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(data['title'])}｜{esc(data['phase_title'])}</title>
<style>{CSS}</style>
</head>
<body>
{band}<header>
<p class="course">{esc(data['phase_title'])}　第{data['lesson_no']:02d}単元</p>
<h1>{esc(data['title'])}</h1>
<p class="meta">{esc(data['duration'])}／{esc(data['level'])}</p>
<p class="lead">{esc_br(data['lead'])}</p>
</header>
<main>
<nav aria-label="目次"><p>目次</p><ol>{toc}</ol></nav>
{body}
</main>
{script}
</body>
</html>
"""


def md_text(value):
    return value.replace("<", "\\<")


def render_md(data):
    out = [f"# {md_text(data['title'])}", "",
           f"{md_text(data['phase_title'])}　第{data['lesson_no']:02d}単元／{data['duration']}／{md_text(data['level'])}",
           "", md_text(data["lead"]), ""]
    for n, sec in enumerate(data["sections"], 1):
        out += [f"## {n:02d}　{md_text(sec['title'])}（{CATEGORIES[sec['category']]}）", ""]
        for b in sec["blocks"]:
            kind = b["type"]
            if kind == "h3":
                label = b.get("device_label", "")
                suffix = f"（{label}）" if label and label not in b["text"] else ""
                out.append(f"### {md_text(b['text'])}{suffix}")
            elif kind == "p":
                out.append(md_text(b["text"]).replace("\n", "  \n"))
            elif kind == "list":
                out += ["- " + md_text(i).replace("\n", "  \n  ") for i in b["items"]]
            elif kind == "a":
                out.append(f"[{md_text(b['text'])}](<{b['href']}>)")
            else:
                out += [f"![{md_text(b['alt'])}](<{data['asset_base']}/{b['src']}>)", "", md_text(b["caption"])]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def build_unit(base, path, data):
    (base / HTML_NAME).write_text(render_html(data, path.parent.parent, expert_state(base) == "必要"), encoding="utf-8")
    (base / MD_NAME).write_text(render_md(data), encoding="utf-8")


# ---------- ファイルの検品 ----------

class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text, self.srcs, self.links, self.ids, self.external, self.skip = [], [], [], set(), [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag == "img":
            self.srcs.append(a.get("src") or "")
            self.text.append(a.get("alt") or "")
        ref = a.get("src") if tag != "a" else None
        if tag == "link":
            ref = a.get("href")
        if ref and re.match(r"(https?:)?//", ref):
            self.external.append(ref)
        if tag in ("form", "iframe", "object", "embed"):
            self.external.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, text):
        if not self.skip:
            self.text.append(text)


def squash(value):
    return re.sub(r"\s+", "", nfc(value))


def lesson_strings(data):
    yield from (data["phase_title"], data["title"], data["lead"])
    for sec in data["sections"]:
        yield sec["title"]
        for b in sec["blocks"]:
            if b["type"] == "list":
                yield from b["items"]
            else:
                yield from (b[k] for k in ("text", "alt", "caption") if k in b)


ACTIVE = {f"materials/{n}{e}" for n in ("体験ワーク", "ワークブック", "おぼえるカード", "グループ活動", "講師用/進行ガイド")
          for e in (".html", ".pdf")} | {
    "materials/講師用/活動データ.json", "materials/効果テスト.html", "materials/講師用/集計と採点.html",
    "materials/講師用/紙のテスト.pdf", "materials/講師用/紙のテスト.html", "materials/講師用/測定データ.json"}


def lesson_mark(base, data):
    """活動教材が、いまの教材から作られたかを見分ける印。"""
    text = json.dumps(data, ensure_ascii=False, sort_keys=True) + str(expert_state(base))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def expert_state(base):
    """制作メモの「専門家の確認」を読む。不要・必要・済、または None。"""
    memo = base / MEMO_NAME
    if not memo.is_file():
        return None
    m = re.search(r"専門家の確認[】\]\s]*[：:]?\s*[-・]?\s*(不要|必要|済)", nfc(memo.read_text(encoding="utf-8-sig")))
    return m.group(1) if m else None


def check_outputs(base, path, data, rep):
    for name in (HTML_NAME, MD_NAME, MEMO_NAME):
        if not (base / name).is_file():
            rep.error(f"{name} がありません")
    page = PageText()
    if (base / HTML_NAME).is_file():
        page.feed((base / HTML_NAME).read_text(encoding="utf-8"))
        flat = squash("".join(page.text))
        for s in lesson_strings(data):
            if squash(s) not in flat:
                rep.error(f"{HTML_NAME} にJSONと同じ文がありません: {s[:40]}")
        for link in page.links:
            if link.startswith("#") and link[1:] not in page.ids:
                rep.error(f"{HTML_NAME}: 目次などの移動先がありません（{link}）")
        for ref in page.external:
            rep.error(f"{HTML_NAME}: 外部の読み込みや入力欄があります（{ref}）")
        for src in page.srcs:
            if not src.startswith("data:") and not (base / src).is_file():
                rep.error(f"{HTML_NAME}: 画像がありません（{src}）")
    if (base / MD_NAME).is_file():
        raw = (base / MD_NAME).read_text(encoding="utf-8")
        flat = squash(raw.replace("\\<", "<"))
        for s in lesson_strings(data):
            if squash(s) not in flat:
                rep.error(f"{MD_NAME} にJSONと同じ文がありません: {s[:40]}")
        for target in re.findall(r"!\[[^\]]*\]\(<?([^)>]+)>?\)", raw):
            if not (base / target).is_file():
                rep.error(f"{MD_NAME}: 画像がありません（{target}）")
    count = len(pending(data))
    if (base / MEMO_NAME).is_file():
        memo = nfc((base / MEMO_NAME).read_text(encoding="utf-8"))
        for heading in MEMO_HEADINGS:
            if heading not in memo:
                rep.error(f"{MEMO_NAME} に「{heading}」がありません")
        m = re.search(r"画像待ち[^\d０-９なし]{0,12}([\d０-９]+)\s*[件枚点]", memo)
        if count and (not m or int(m.group(1)) != count):
            rep.error(f"{MEMO_NAME}: 「画像待ち」に件数を「{count}件」と書いてください")

    state = expert_state(base)
    if state is None:
        rep.error(f"{MEMO_NAME} に「専門家の確認：不要」か「必要（だれに、どこを）」か「済（立場、日付）」を書いてください")
    elif state == "不要":
        hits = sorted(set(EXPERT_WORDS.findall(" ".join(lesson_strings(data)))))
        if hits:
            rep.warn(f"「専門家の確認：不要」ですが、専門分野の言葉があります。要確認（{'、'.join(hits)}）")

    used = {nfc(b["src"]) for s in data["sections"] for b in s["blocks"] if b["type"] == "img"}
    unit_dir = path.parent.parent
    for f in files_in(base):
        rel = nfc(f.relative_to(base).as_posix())
        if f.is_symlink():
            rep.error(f"リンクファイルは入れられません（{rel}）")
        elif f.suffix.lower() in BANNED_EXT or f.name in BANNED_NAMES or f.name.startswith(".env"):
            rep.error(f"入れてはいけないファイルです（{rel}）")
        elif rel in (HTML_NAME, MD_NAME, MEMO_NAME) or f == path:
            pass
        elif rel.startswith(f"course/{unit_dir.name}/images/lesson01/"):
            if nfc(f.relative_to(unit_dir).as_posix()) not in used:
                rep.error(f"使っていない画像があります（{rel}）")
        elif rel in ACTIVE:
            pass
        elif rel.startswith("materials/"):
            rep.warn(f"配布してよい資料か要確認（{rel}）")
        else:
            rep.error(f"構成にないファイルがあります（{rel}）")
    for name, tool in (("活動データ", "active_kit.py"), ("測定データ", "measure_kit.py")):
        source = base / f"materials/講師用/{name}.json"
        if source.is_file() and load(source).get("_lesson") != lesson_mark(base, data):
            rep.error(f"教材を直したあと、作り直していないものがあります。{tool} build を実行してください")
    for label, name in (("教材", path), ("制作メモ", base / MEMO_NAME)):
        if not name.is_file():
            continue
        text = name.read_text(encoding="utf-8-sig")
        for kind, pattern in PRIVATE:
            for hit in sorted(set(re.findall(pattern, text))):
                if kind == SECRET_LABEL:
                    rep.error(f"{label}に{kind}があります（{hit[:6]}…）")
                else:
                    rep.warn(f"{label}に{kind}があります。要確認（{hit}）")


def files_in(base):
    return sorted(p for p in base.rglob("*")
                  if (p.is_file() or p.is_symlink()) and p.name not in IGNORED and not p.name.startswith("._"))


# ---------- ZIP ----------

def safe_name(value):
    return re.sub(r'[\\/:*?"<>|\s]+', "", nfc(value)).strip(".") or "教材"


def copy_lessons(units, target):
    """教材だけを、そのまま開ける1ファイルとしてZIPの隣に置く。"""
    out = []
    for base, _, data in units:
        head = safe_name(data["phase_title"])
        wait = f"_{WAITING}" if expert_state(base) == "必要" else ""
        version = re.search(r"(_v\d+)?$", target.stem).group(0)
        page = target.parent / f"{head}_第{data['lesson_no']:02d}単元_教材{wait}{version}.html"
        n = 1
        while page.exists():
            n += 1
            page = page.with_name(f"{head}_第{data['lesson_no']:02d}単元_教材{wait}_v{n}.html")
        page.write_bytes((base / HTML_NAME).read_bytes())
        out.append(page)
        kit = [f for f in files_in(base) if nfc(f.relative_to(base).as_posix()) in ACTIVE and f.suffix != ".json"]
        if kit:  # 活動教材は、受講者用と講師用に分けて置く
            stem = f"{head}_第{data['lesson_no']:02d}単元_活動教材{wait}"
            folder, n = target.parent / f"{stem}{version}", 1
            while folder.exists():
                n += 1
                folder = target.parent / f"{stem}_v{n}"
            for f in kit:
                place = folder / ("講師用" if f.parent.name == "講師用" else "受講者用")
                place.mkdir(parents=True, exist_ok=True)
                (place / f.name).write_bytes(f.read_bytes())
            out.append(folder)
    return out


def make_zip(root, units, out_dir, edition):
    lessons = [d for _, _, d in units]
    nos = sorted(d["lesson_no"] for d in lessons)
    span = f"第{nos[0]:02d}単元"
    if len(nos) > 1:
        joined = f"{nos[0]:02d}-{nos[-1]:02d}" if nos == list(range(nos[0], nos[-1] + 1)) else "・".join(f"{n:02d}" for n in nos)
        span = f"第{joined}単元"
    stem = "_".join(filter(None, [safe_name(lessons[0]["phase_title"]), edition and safe_name(edition), span, "受け渡し",
                                  any(expert_state(b) == "必要" for b, _, _ in units) and WAITING]))
    out_dir.mkdir(parents=True, exist_ok=True)
    target, version = out_dir / f"{stem}.zip", 1
    while target.exists():
        version += 1
        target = out_dir / f"{stem}_v{version}.zip"
    files = [f for base, _, _ in units for f in files_in(base)]
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f"{target.stem}/{nfc(f.relative_to(root).as_posix())}")
    with zipfile.ZipFile(target) as z:  # 開き直して確かめる
        bad = z.testzip()
        same = all(z.read(f"{target.stem}/{nfc(f.relative_to(root).as_posix())}") == f.read_bytes() for f in files)
        if bad or not same or len(z.namelist()) != len(files):
            raise ValueError("ZIPを開き直した内容が元のファイルと一致しません")
    return target, len(files)


# ---------- 実行 ----------

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="U-AI 教材キット")
    ap.add_argument("command", choices=("build", "check", "pack"))
    ap.add_argument("folder", type=Path, help="作業用の親フォルダ")
    ap.add_argument("--out", type=Path, help="ZIPの保存先（省略時は親フォルダの隣）")
    ap.add_argument("--edition", default="", help='端末編の名前。例: "PC編"')
    ap.add_argument("--no-build", action="store_true", help="HTMLとMarkdownを作り直さずに検品する")
    args = ap.parse_args()
    root = args.folder.expanduser().resolve()
    if not root.is_dir():
        print(f"フォルダがありません: {args.folder}", file=sys.stderr)
        return 2
    out_dir = (args.out.expanduser().resolve() if args.out else root.parent)
    if args.command == "pack" and (out_dir == root or root in out_dir.parents):
        print("保存先は、作業用の親フォルダの外にしてください", file=sys.stderr)
        return 2

    rep, units, waiting = Report(), [], 0
    try:
        for base, path in find_units(root):
            data, before = load(path), len(rep.errors)
            sub, tag = Report(), "" if base == root else f"{base.name} / "
            if check_lesson(data, path, sub):
                if args.command != "check" and not args.no_build:
                    build_unit(base, path, data)
                if args.command != "build":
                    check_outputs(base, path, data, sub)
                waiting += len(pending(data))
            rep.errors += [tag + m for m in sub.errors]
            rep.warnings += [tag + m for m in sub.warnings]
            units.append((base, path, data))
        if len({d.get("phase_title") for _, _, d in units}) > 1:
            rep.error("単元によってコース名（phase_title）が違います")
        if len({d.get("lesson_no") for _, _, d in units}) < len(units):
            rep.error("単元番号（lesson_no）が重複しています")
        if units[0][0] != root:
            unit_dirs = [b for b, _, _ in units]
            for f in files_in(root):
                if not any(b in f.parents for b in unit_dirs):
                    rep.error(f"単元フォルダの外にファイルがあります（{f.relative_to(root).as_posix()}）")
    except (ValueError, OSError) as e:
        rep.error(str(e))

    for m in rep.errors:
        print(f"エラー: {m}")
    for m in rep.warnings:
        print(f"警告: {m}")
    if rep.errors:
        print(f"\n{len(rep.errors)}件のエラーがあります。直してから、もう一度実行してください。")
        return 1
    print(f"画像待ち: {waiting}件")
    blanks = sum(s.count(FILL_IN) for _, _, d in units for s in lesson_strings(d))
    if blanks:
        print(f"自社の記入欄: {blanks}か所")
    if args.command == "build":
        for base, _, _ in units:
            print(f"作成しました: {base / HTML_NAME}\n作成しました: {base / MD_NAME}")
    elif args.command == "check":
        print("検品に合格しました。")
    else:
        try:
            target, count = make_zip(root, units, out_dir, args.edition)
            pages = copy_lessons(units, target)
        except (ValueError, OSError) as e:
            print(f"エラー: ZIPを作れませんでした（{e}）")
            return 1
        print(f"検品に合格し、ZIPを作りました（{count}ファイル）: {target}")
        if WAITING in target.stem:
            print("専門家の確認が済むまで、受講者に配らないでください。")
        for page in pages:
            print(f"教材: {page}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
