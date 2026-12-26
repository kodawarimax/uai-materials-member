#!/usr/bin/env python3
"""教材の元になる資料（文章・PDF・音声・動画）を、AIが読める形に取り出す。

  python3 extract_source.py 資料1 [資料2 ...] --out 読み取り結果フォルダ
      [--lang ja] [--model small] [--max-images 40]

結果: 一覧.md と、資料ごとのフォルダ（text.md、images/）
元の資料は変更しない。資料の内容を外部へ送らない。
ただし文字起こしモデルは、初回だけ配布元からダウンロードされる。
終了コード: 0=すべて読めた / 1=読めない資料がある / 2=使い方の誤り / 3=文字起こしや目視が必要
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

TEXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log"}
WEB = {".html", ".htm"}
SUBS = {".srt", ".vtt"}
AUDIO = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".opus", ".wma", ".aiff", ".aif"}
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv", ".mpg", ".mpeg"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
SPARSE_PAGE = 30  # これより文字が少ないPDFページは、画像として読む

OK, LOOK, FAILED = "読めた", "追加の作業が必要", "読めない"


class Result:
    def __init__(self, src, kind):
        self.src, self.kind, self.status = src, kind, OK
        self.info, self.todo, self.body, self.images = [], [], "", 0

    def need(self, message):
        if self.status == OK:
            self.status = LOOK
        self.todo.append(message)

    def fail(self, message):
        self.status = FAILED
        self.todo.append(message)


def run(cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)


def clock(sec):
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp932", "euc_jp"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    raise ValueError("文字コードを判別できません。UTF-8で保存し直してください")


# ---------- 文章 ----------

class Strip(HTMLParser):
    BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def strip_html(text):
    p = Strip()
    p.feed(text)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(p.out)).strip()


def cues(text):
    """字幕（SRT/VTT）を [(開始秒, 文), ...] にする。"""
    out = []
    for chunk in re.split(r"\r?\n\s*\r?\n", text.replace("\ufeff", "")):
        lines = chunk.strip().splitlines()
        for i, line in enumerate(lines):
            m = re.match(r"\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,]\d+\s*-->", line)
            if m:
                start = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                said = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", " ".join(l.strip() for l in lines[i + 1:])).strip()
                if said and (not out or out[-1][1] != said):
                    out.append((start, said))
                break
    return out


def timed(items):
    return "\n".join(f"[{clock(t)}] {s}" for t, s in items)


def office(path):
    """docx と pptx の文字を、標準機能だけで取り出す。"""
    with zipfile.ZipFile(path) as z:
        def paragraphs(name):
            root = ElementTree.fromstring(z.read(name))
            for p in root.iter():
                if p.tag.endswith("}p"):
                    line = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                    if line.strip():
                        yield line
        if path.suffix.lower() == ".docx":
            return "\n\n".join(paragraphs("word/document.xml"))
        slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[0]))
        return "\n\n".join(f"## スライド{i}\n\n" + "\n".join(paragraphs(n)) for i, n in enumerate(slides, 1))


# ---------- PDF ----------

def pdf_pages(path):
    if shutil.which("pdftotext"):
        r = run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"])
        if r.returncode == 0:
            pages = r.stdout.split("\f")
            return pages[:-1] if len(pages) > 1 and not pages[-1].strip() else pages
        if "assword" in r.stderr:
            raise ValueError("パスワードで保護されています。解除したPDFが必要です")
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("パスワードで保護されています。解除したPDFが必要です")
    return [p.extract_text() or "" for p in reader.pages]


def pdf_images(path, pages, folder):
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.which("pdftoppm"):
        for n in pages:
            run(["pdftoppm", "-f", n, "-l", n, "-singlefile", "-scale-to", 1500, "-png", path, folder / f"p{n:03d}"])
    else:
        try:
            import pypdfium2
            doc = pypdfium2.PdfDocument(str(path))
            for n in pages:
                page = doc[n - 1]
                page.render(scale=1500 / max(page.get_size())).to_pil().save(folder / f"p{n:03d}.png")
        except ImportError:
            pass
    return len(list(folder.glob("*.png")))


def read_pdf(path, res, folder, limit):
    pages = pdf_pages(path)
    if pages is None:
        res.fail("PDFを読む道具がありません。pypdf を入れるか、AIの機能で直接PDFを開いてください")
        return
    sparse = [n for n, t in enumerate(pages, 1) if len(re.sub(r"\s", "", t)) < SPARSE_PAGE]
    # 文字のないページを優先し、残りを前から画像にする
    order = sparse + [n for n in range(1, len(pages) + 1) if n not in sparse]
    res.images = pdf_images(path, sorted(order[:limit]), folder / "images")
    res.info.append(f"{len(pages)}ページ")
    res.body = "\n\n".join(
        f"## p.{n}\n\n" + ("（文字を取り出せないページ。画像を見て読む）" if n in sparse else t.strip())
        for n, t in enumerate(pages, 1))
    if sparse:
        res.need("文字を取り出せないページを画像で読む: " + "、".join(f"p.{n}" for n in sparse))
    if not res.images:
        res.need("ページを画像にできなかった。図表は、AIの機能でPDFを直接開いて確かめる")
    elif len(pages) > limit:
        res.need(f"ページ画像は{res.images}枚まで。ほかの図表が必要なら --max-images を増やす")


# ---------- 音声・動画 ----------

def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type:stream_disposition=attached_pic",
             "-of", "json", path])
    try:
        data = json.loads(r.stdout)
        streams = data.get("streams", [])
    except json.JSONDecodeError:
        streams = []
    if not streams:
        raise ValueError("音声・動画として開けません。ファイルが壊れていないか確かめてください")
    kinds = {s.get("codec_type") for s in streams if not s.get("disposition", {}).get("attached_pic")}
    return float(data.get("format", {}).get("duration") or 0), kinds


def sidecar(path):
    """同じ名前の字幕・文字起こし（動画.srt、動画.ja.vtt、動画.txt など）を探す。"""
    for p in sorted(path.parent.iterdir()):
        if p != path and p.suffix.lower() in SUBS | {".txt"} and (
                p.stem == path.stem or p.name == path.name + p.suffix or p.stem.startswith(path.stem + ".")):
            return p
    return None


def transcribe(path, lang, model):
    """端末の中で文字起こしする。(行の一覧, 使った道具) か (None, 理由) を返す。"""
    language = None if lang == "auto" else lang
    try:
        from faster_whisper import WhisperModel
        engine = "faster-whisper"
    except ImportError:
        try:
            import whisper
            engine = "whisper"
        except ImportError:
            return None, "文字起こしの道具（faster-whisper）が入っていません"
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        r = run(["ffmpeg", "-v", "error", "-y", "-i", path, "-vn", "-ac", 1, "-ar", 16000, wav])
        if r.returncode:
            return None, "音声を取り出せませんでした"
        try:
            if engine == "faster-whisper":
                segments, _ = WhisperModel(model, device="auto", compute_type="int8").transcribe(
                    str(wav), language=language, vad_filter=True)
                rows = [(s.start, s.text, s.avg_logprob) for s in segments]
            else:
                got = whisper.load_model(model).transcribe(str(wav), language=language)
                rows = [(s["start"], s["text"], s["avg_logprob"]) for s in got["segments"]]
        except Exception as e:  # モデルの取得失敗、メモリ不足など
            return None, f"文字起こしを実行できませんでした（{type(e).__name__}。モデルの取得には通信が必要です）"
    return [(t, s.strip() + ("（聞き取り不確か）" if p < -1.0 else "")) for t, s, p in rows if s.strip()], f"{engine} {model}"


def frames(path, duration, folder, limit):
    """画面が変わった所と一定間隔で静止画を切り出す。[(秒, ファイル名), ...]"""
    folder.mkdir(parents=True, exist_ok=True)
    gap = max(5, duration / max(limit, 1))
    pick = f"isnan(prev_selected_t)+gt(scene,0.08)*gte(t-prev_selected_t,1.5)+gte(t-prev_selected_t,{gap:.2f})"
    with tempfile.TemporaryDirectory() as tmp:
        r = run(["ffmpeg", "-hide_banner", "-y", "-i", path, "-an", "-sn",
                 "-vf", f"select='{pick}',scale='min(1600,iw)':-2,showinfo", "-fps_mode", "vfr",
                 Path(tmp) / "%05d.png"])
        if r.returncode:  # 古い ffmpeg には -fps_mode がない
            r = run(["ffmpeg", "-hide_banner", "-y", "-i", path, "-an", "-sn",
                     "-vf", f"select='{pick}',scale='min(1600,iw)':-2,showinfo", "-vsync", "vfr",
                     Path(tmp) / "%05d.png"])
        times = [float(t) for t in re.findall(r"pts_time:\s*([\d.]+)", r.stderr)]
        shots = list(zip(times, sorted(Path(tmp).glob("*.png"))))
        if len(shots) > limit:
            step = len(shots) / limit
            shots = [shots[int(i * step)] for i in range(limit)]
        out = []
        for i, (t, f) in enumerate(shots, 1):
            name = f"{i:03d}_{clock(t).replace(':', '-')}.png"
            shutil.copyfile(f, folder / name)
            shutil.copyfile(f, Path(tmp) / f"s{i:04d}.png")
            out.append((t, name))
        if out:  # まとめて眺めるための縮小一覧
            run(["ffmpeg", "-v", "error", "-y", "-i", Path(tmp) / "s%04d.png", "-vf",
                 "scale=400:300:force_original_aspect_ratio=decrease,pad=408:308:(ow-iw)/2:(oh-ih)/2:gray,tile=4x4",
                 folder.parent / "一覧画像_%02d.png"])
    return out


def read_media(path, res, folder, args):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        res.fail("ffmpeg がないため、音声・動画を開けません")
        return
    duration, kinds = probe(path)
    res.info.append(f"長さ {clock(duration)}")
    said, how = None, ""
    side = sidecar(path)
    if side:
        text = decode(side.read_bytes())
        said = timed(cues(text)) if side.suffix.lower() in SUBS else text.strip()
        how = f"添付の {side.name}"
    if not said and "subtitle" in kinds:
        r = run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:s:0", "-f", "srt", "-"])
        said, how = timed(cues(r.stdout)), "動画に入っている字幕"
    if not said and "audio" in kinds:
        rows, how = transcribe(path, args.lang, args.model)
        if rows is None:
            res.need(f"{how}。references/sources.md の「文字起こしができないとき」へ進む")
        elif not rows:
            res.need("話し声を見つけられなかった。音声の内容を確かめる")
        else:
            said = timed(rows)
    if said:
        res.info.append(f"文字の出どころ: {how}")
    elif "audio" not in kinds:
        res.info.append("音声なし")
    parts = ["## 話した内容\n\n" + (said or "（未取得）")]
    if "video" in kinds:
        shots = frames(path, duration, folder / "images", args.max_images)
        res.images = len(shots)
        if shots:
            parts.append("## 画面\n\n" + "\n".join(f"[{clock(t)}] images/{n}" for t, n in shots))
        else:
            res.need("画面を切り出せなかった")
    res.body = "\n\n".join(parts)


# ---------- 実行 ----------

def read_one(path, folder, args):
    ext = path.suffix.lower()
    kind = ("文章" if ext in TEXT | WEB | SUBS | {".docx", ".pptx"} else "PDF" if ext == ".pdf" else
            "音声" if ext in AUDIO else "動画" if ext in VIDEO else "画像" if ext in IMAGE else "不明")
    res = Result(path, kind)
    try:
        if ext in TEXT:
            res.body = decode(path.read_bytes()).strip()
        elif ext in WEB:
            res.body = strip_html(decode(path.read_bytes()))
        elif ext in SUBS:
            res.body = timed(cues(decode(path.read_bytes())))
        elif ext in (".docx", ".pptx"):
            res.body = office(path)
            res.need("図や写真は取り出していない。必要ならAIの機能で直接開く")
        elif ext == ".pdf":
            read_pdf(path, res, folder, args.max_images)
        elif ext in AUDIO | VIDEO:
            read_media(path, res, folder, args)
        elif ext in IMAGE:
            res.need("画像を直接見て読む")
        else:
            res.fail(f"対応していない形式です（{ext or '拡張子なし'}）。AIの機能で直接開けるか試す")
        if res.kind == "文章" and not res.body:
            res.fail("中身が空です")
    except (ValueError, OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as e:
        res.fail(str(e) or type(e).__name__)
    except Exception as e:  # 壊れたPDFなど、部品側の例外で全体を止めない
        res.fail(f"読み取り中に問題が起きました（{type(e).__name__}）")
    if res.body:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "text.md").write_text(f"# {path.name}\n\n{res.body}\n", encoding="utf-8")
        if "（未取得）" not in res.body:
            res.info.append(f"文字数: {len(''.join(res.body.split())):,}")
    return res


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="教材の元になる資料を読み取る")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="読み取り結果のフォルダ（新しく作る）")
    ap.add_argument("--lang", default="ja", help="話している言語。分からなければ auto")
    ap.add_argument("--model", default="small", help="文字起こしモデル。tiny / base / small / medium / large-v3")
    ap.add_argument("--max-images", type=int, default=40)
    args = ap.parse_args()
    if args.max_images < 1:
        ap.error("--max-images は1以上にしてください")
    out = args.out.expanduser().resolve()
    if out.exists() and any(out.iterdir()):
        print(f"空のフォルダを指定してください: {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    results, lines = [], ["# 読み取り結果", ""]
    for n, src in enumerate(args.files, 1):
        src = src.expanduser().resolve()
        name = f"{n:02d}_" + (re.sub(r'[\\/:*?"<>|\s]+', "_", src.stem)[:40] or "資料")
        if src.is_file():
            res = read_one(src, out / name, args)
        else:
            res = Result(src, "不明")
            res.fail("ファイルが見つかりません")
        results.append(res)
        lines += [f"## {n:02d}　{src.name}", "", f"- 種類: {res.kind}", f"- 状態: {res.status}"]
        lines += [f"- {i}" for i in res.info]
        if res.body:
            lines.append(f"- 読み取った文章: {name}/text.md")
        if res.images:
            lines.append(f"- 画像: {name}/images/（{res.images}枚）")
        if (out / name / "一覧画像_01.png").exists():
            lines.append(f"- 縮小一覧: {name}/一覧画像_01.png から")
        lines += [f"- 要対応: {t}" for t in res.todo] + [""]
    report = "\n".join(lines)
    (out / "一覧.md").write_text(report, encoding="utf-8")
    print(report)
    states = {r.status for r in results}
    return 1 if FAILED in states else 3 if LOOK in states else 0


if __name__ == "__main__":
    sys.exit(main())
