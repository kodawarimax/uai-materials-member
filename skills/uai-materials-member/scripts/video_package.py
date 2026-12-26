#!/usr/bin/env python3
"""教材と台本から、course-video-producer に渡す動画パッケージを作る。

  python3 video_package.py find
  python3 video_package.py build   台本.json --lesson 教材の親フォルダ --out パッケージ
  python3 video_package.py collect パッケージ --lesson 教材の親フォルダ --out 保存先

動画と音声の作成そのものは course-video-producer が行う（このツールは描画も読み上げもしない）。
標準機能だけで動き、通信しない。終了コード: 0=成功 / 1=エラーあり / 2=使い方の誤り
"""
import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lesson_kit as kit  # noqa: E402

PRODUCER = "course-video-producer"
PLACES = ("~/.claude/skills", "~/.agents/skills", "~/.codex/skills", "~/.gemini/config/skills",
          "~/.gemini/skills", "~/Claude/ai-ops/master_skills/content", ".agents/skills", ".claude/skills")
COMMON = {"kind", "section", "heading", "sub", "narration", "tip", "warning"}
# 種類ごとに (必ず要る項目, 使ってよい項目)
KINDS = {
    "title": ({"points"}, {"image", "imageCaption"}),
    "steps": ({"steps"}, set()),
    "cards": ({"cards"}, set()),
    "summary": ({"cards"}, set()),
    "table": ({"table"}, {"image", "imageCaption"}),
    "split-image": ({"image"}, {"points", "steps", "imageCaption", "spotlights"}),
    "full-image": ({"image"}, {"imageCaption", "spotlights"}),
    "dual-image": ({"image", "secondImage"}, {"imageCaption", "secondImageCaption"}),
    "chart": ({"chartData"}, set()),
    "dialogue": ({"dialogue"}, set()),
}
EXTRA = (("demo", "02", "実演"), ("review", "03", "確認とまとめ"))
STATE = "uai_media.json"


def find_producer():
    env = os.environ.get("COURSE_VIDEO_PRODUCER_DIR")
    for base in ([Path(env).expanduser()] if env else []) + [Path(p).expanduser() / PRODUCER for p in PLACES]:
        if (base / "scripts" / "render_course_package.py").is_file():
            return base.resolve()
    return None


def one_unit(root):
    units = kit.find_units(root)
    if len(units) > 1:
        raise ValueError("単元ごとに作ります。--lesson に一つの単元のフォルダを指定してください")
    base, path = units[0]
    data, rep = kit.load(path), kit.Report()
    if not kit.check_lesson(data, path, rep):
        raise ValueError("先に教材を直してください: " + " / ".join(rep.errors[:3]))
    return base, path.parent.parent, data


def too_long(rep, where, name, text, limit):
    if len(text) > limit:
        rep.error(f"{where}: {name} は{limit}字までにしてください（いま{len(text)}字: {text[:18]}…）")


def check_text(rep, where, text):
    for word in (kit.PENDING, kit.FILL_IN):
        if word in text:
            rep.error(f"{where}: 「{word}」は動画に出しません。言いかえてください")


def check_items(rep, where, name, items, most, title_len, desc_len):
    if not isinstance(items, list) or not 2 <= len(items) <= most:
        rep.error(f"{where}: {name} は2〜{most}個にしてください")
        return
    for it in items:
        if not isinstance(it, dict) or not kit.is_text(it.get("title")) or set(it) - {"title", "desc", "tag"}:
            rep.error(f"{where}: {name} は title と desc で書いてください")
            continue
        too_long(rep, where, f"{name} の title", it["title"], title_len)
        too_long(rep, where, f"{name} の tag", it.get("tag", ""), 10)
        too_long(rep, where, f"{name} の desc", it.get("desc", ""), desc_len)


def locate(src, unit, extra):
    """教材の画像（images/lesson01/…）か、動画用の図のフォルダにある画像を探す。"""
    if src.startswith("images/lesson01/"):
        return unit / src
    return extra / src if extra and Path(src).name == src else None


def check_scene(sc, where, ids, unit, extra, rep):
    if not isinstance(sc, dict) or sc.get("kind") not in KINDS:
        rep.error(f"{where}: kind は {'・'.join(KINDS)} のいずれかにしてください")
        return
    kind = sc["kind"]
    need, may = KINDS[kind]
    lack, other = need - set(sc), set(sc) - COMMON - need - may
    if lack:
        rep.error(f"{where}: {kind} には {'、'.join(sorted(lack))} が必要です")
    if other:
        rep.error(f"{where}: {kind} では使えない項目です（{'、'.join(sorted(other))}）")
    if not kit.is_text(sc.get("heading")):
        rep.error(f"{where}: heading がありません")
        return
    too_long(rep, where, "heading", sc["heading"], 26)
    for name, limit in (("sub", 45), ("tip", 60), ("warning", 60), ("imageCaption", 40), ("secondImageCaption", 40)):
        too_long(rep, where, name, sc.get(name, ""), limit)
    if "section" in sc and sc["section"] not in ids:
        rep.error(f"{where}: section「{sc['section']}」は教材にありません")
    if kind == "dialogue":
        turns = sc.get("dialogue")
        if not isinstance(turns, list) or len(turns) < 2 or not all(
                isinstance(t, dict) and kit.is_text(t.get("speaker")) and kit.is_text(t.get("text"))
                and t.get("role") in ("host", "guest") for t in turns):
            rep.error(f"{where}: dialogue は speaker・role（host / guest）・text で2つ以上書いてください")
    elif not kit.is_text(sc.get("narration")):
        rep.error(f"{where}: narration（話す文）がありません")
    else:
        size = len(sc["narration"])
        if size > 330:
            rep.error(f"{where}: narration が長すぎます（{size}字）。330字までにするか、場面を分けてください")
        elif size > 230:
            rep.warn(f"{where}: narration が{size}字あります。同じ画面が長く続くので、分けられないか要確認")
        if sc.get("image") and re.search(r"[左右]上|[左右]下|画面(?:の)?(?:中央|下部|上部)", sc["narration"]) and "spotlights" not in sc:
            rep.warn(f"{where}: 「右上」などの言葉があると、画像に赤枠が自動で付きます。位置が合うか下見で要確認")
    points = sc.get("points")
    if points is not None:
        if not isinstance(points, list) or not 1 <= len(points) <= 4 or not all(kit.is_text(p) for p in points):
            rep.error(f"{where}: points は1〜4個の短い文にしてください")
        else:
            for p in points:
                too_long(rep, where, "points", p, 34)
    if "steps" in sc:
        check_items(rep, where, "steps", sc["steps"], 4, 22, 50)
    if "cards" in sc:
        check_items(rep, where, "cards", sc["cards"], 4, 22, 50)
    if "table" in sc:
        t = sc["table"] if isinstance(sc["table"], dict) else {}
        head, rows = t.get("headers"), t.get("rows")
        if not (isinstance(head, list) and 2 <= len(head) <= 4 and isinstance(rows, list) and 1 <= len(rows) <= 6
                and all(isinstance(r, list) and len(r) == len(head) and all(isinstance(c, str) for c in r) for r in rows)):
            rep.error(f"{where}: table は headers（2〜4列）と rows（6行まで、列の数をそろえる）で書いてください")
        else:
            for c in [c for r in rows for c in r]:
                too_long(rep, where, "table の1マス", c, 40)
    if "chartData" in sc:
        c = sc["chartData"] if isinstance(sc["chartData"], dict) else {}
        items = c.get("items")
        if not (isinstance(items, list) and 2 <= len(items) <= 5 and all(
                isinstance(i, dict) and kit.is_text(i.get("label")) and type(i.get("value")) in (int, float) for i in items)):
            rep.error(f"{where}: chartData は items（label と value を2〜5個）と unit で書いてください")
    for key in ("image", "secondImage"):
        if key in sc:
            if not kit.is_text(sc[key]):
                rep.error(f"{where}: {key} に画像の場所を書いてください")
            elif sc[key].startswith("images/"):
                kit.check_src(sc[key], unit, where, rep)
            else:
                found = locate(sc[key], unit, extra)
                if not found or not found.is_file():
                    rep.error(f"{where}: 図がありません（{sc[key]}）。動画用の図は --images のフォルダに置き、ファイル名だけを書いてください")
                elif found.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                    rep.error(f"{where}: 図は PNG か JPG にしてください（{sc[key]}）")
    check_text(rep, where, json.dumps(sc, ensure_ascii=False))


def flat(src):
    """course-video-producer は images/ の直下の画像を読む。"""
    return "images/" + Path(src).name


def convert(sc, number, sections, order, waiting):
    """台本の1場面を、course-video-producer の場面にする。"""
    titles = {s["id"]: s["title"] for s in sections}
    sec = sc.get("section")
    out = {"id": f"s{number:03d}", "kind": sc["kind"], "heading": sc["heading"]}
    out["sectionLabel"] = titles.get(sec, sc["heading"])[:24]
    if sec:
        out["sectionId"] = f"section{order[sec]:02d}"
    badge = f"第{order[sec]}章" if sec else ("はじめに" if number == 1 else "まとめ")
    out["badge"] = f"専門家の確認待ち｜{badge}" if waiting else badge
    if waiting:
        out["badgeColor"] = "red"
    for key in ("sub", "tip", "warning", "image", "secondImage", "imageCaption", "secondImageCaption",
                "spotlights", "table", "chartData", "dialogue"):
        if key in sc:
            out[key] = flat(sc[key]) if key in ("image", "secondImage") else sc[key]
    if "points" in sc:
        out["bullets"] = sc["points"]
    if "steps" in sc:
        out["steps"] = [{"num": str(i), "title": s["title"], "desc": s.get("desc", "")} for i, s in enumerate(sc["steps"], 1)]
    if "cards" in sc:
        out["cards"] = [{"tag": c.get("tag") or f"ポイント {i}", "title": c["title"], "body": c.get("desc", "")} for i, c in enumerate(sc["cards"], 1)]
    out["narration"] = sc.get("narration") or "".join(t["text"] for t in sc.get("dialogue", []))
    return out


def build(args, rep):
    base, unit, data = one_unit(args.lesson.expanduser().resolve())
    script = kit.load(args.source.expanduser().resolve())
    out = args.out.expanduser().resolve()
    if out == base or base in out.parents:
        raise ValueError("パッケージは、教材の親フォルダの外に作ってください")
    if out.exists() and any(out.iterdir()) and not (out / STATE).is_file():
        raise ValueError(f"別のファイルが入っているフォルダです: {out}")
    if set(script) - {"scenes", "demo", "review", "readings"}:
        rep.error("台本: 使えるのは scenes、demo、review、readings です")
    ids = {s["id"] for s in data["sections"]}
    extra = args.images.expanduser().resolve() if args.images else None
    scenes = script.get("scenes")
    if not isinstance(scenes, list) or len(scenes) < 4:
        rep.error("台本: scenes は4場面以上にしてください")
        return None
    for n, sc in enumerate(scenes, 1):
        check_scene(sc, f"場面{n:02d}", ids, unit, extra, rep)
    if isinstance(scenes[0], dict) and scenes[0].get("kind") != "title":
        rep.error("場面01: 最初は title にしてください")
    for key, _, label in EXTRA:
        part = script.get(key)
        if not isinstance(part, dict):
            rep.error(f"台本: {key}（{label}の短い動画）がありません")
            continue
        picks = part.get("scenes")
        if not (isinstance(picks, list) and len(picks) >= 2 and all(type(p) is int and 2 <= p <= len(scenes) for p in picks)):
            rep.error(f"{key}: scenes に、使う場面の番号を2つ以上書いてください")
        opening = {k: v for k, v in part.items() if k != "scenes"}
        check_scene({**opening, "kind": "title"}, key, ids, unit, extra, rep)
    readings = script.get("readings", {})
    if not isinstance(readings, dict) or not all(kit.is_text(k) and kit.is_text(v) for k, v in readings.items()):
        rep.error("台本: readings は {\"言葉\": \"よみ\"} の形にしてください")
    if rep.errors:
        return None
    pictured = sum("image" in sc for sc in scenes)
    if pictured < len(scenes) * 0.7:
        rep.warn(f"図のある場面が{len(scenes)}場面のうち{pictured}です。7割以上を目安に、図を足してください")
    kinds = [sc["kind"] for sc in scenes]
    if len(set(kinds)) < 3:
        rep.warn("画面の種類が少なめです。表・手順・図・まとめなどを使い分けられないか要確認")
    if any(len(set(kinds[i:i + 5])) == 1 for i in range(len(kinds) - 4)):
        rep.warn("同じ種類の画面が5回続いています。要確認")
    missing = [s["title"] for s in data["sections"] if s["id"] not in {sc.get("section") for sc in scenes}]
    if missing:
        rep.warn("動画で扱っていないセクションがあります: " + "、".join(missing))

    waiting = kit.expert_state(base) == "必要"
    course = unit.name
    lesson = f"lesson{data['lesson_no']:02d}"
    order = {}  # 章の番号は、動画に出てくる順に付ける
    for sc in scenes:
        if sc.get("section"):
            order.setdefault(sc["section"], len(order) + 1)
    for sec in data["sections"]:
        order.setdefault(sec["id"], len(order) + 1)
    full = [convert(sc, n, data["sections"], order, waiting) for n, sc in enumerate(scenes, 1)]
    jobs = {f"{course}-full": {"videoType": "本編", "lessonTitle": data["title"], "scenes": full}}
    for key, tail, label in EXTRA:
        part = script[key]
        opening = convert({**{k: v for k, v in part.items() if k != "scenes"}, "kind": "title"}, 1, data["sections"], order, waiting)
        body = [dict(full[p - 1]) for p in part["scenes"]]
        opening["id"] = f"{key}-intro"
        jobs[f"{course}-{tail}"] = {"videoType": label, "lessonTitle": data["title"], "scenes": [opening] + body}
    if out.exists():
        shutil.rmtree(out / "images", ignore_errors=True)
    for src in {s[k] for s in scenes + [script["demo"], script["review"]] for k in ("image", "secondImage") if s.get(k)}:
        (out / "images").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(locate(src, unit, extra), out / flat(src))
    out.mkdir(parents=True, exist_ok=True)

    def save(name, value):
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    save("batch.json", {"courseId": course, "lessonId": lesson, "lessonTitle": data["title"], "job_count": len(jobs),
                        "jobs": [{"id": j, "folder": j, "output": f"{j}/{j}.mp4", "video_type": v["videoType"]}
                                 for j, v in jobs.items()]})
    save("scenes_spec.json", {"course_id": course, "lesson_id": lesson, "lesson_title": data["title"], "jobs": jobs})
    if readings:
        save("reading_dict.json", {"user_overrides": readings})
    else:
        (out / "reading_dict.json").unlink(missing_ok=True)
    save(STATE, {"jobs": list(jobs), "waiting": waiting})
    chars = sum(len(s["narration"]) for s in full)
    print(f"パッケージを作りました: {out}\n本編 {len(full)}場面、話す文字数 {chars}字（約{chars / 330:.1f}分）")
    return out


def collect(args, rep):
    base, _, data = one_unit(args.lesson.expanduser().resolve())
    package, out = args.source.expanduser().resolve(), args.out.expanduser().resolve()
    state = kit.load(package / STATE)
    stem = f"{kit.safe_name(data['phase_title'])}_第{data['lesson_no']:02d}単元"
    waiting = f"_{kit.WAITING}" if kit.expert_state(base) == "必要" else ""
    plan = []
    for job, label in zip(state["jobs"], ("動画", "動画_実演", "動画_確認とまとめ")):
        for suffix in (".mp4", ".ja.srt"):
            src = package / job / f"{job}{suffix}"
            if src.is_file():
                plan.append((src, f"{stem}_{label}{waiting}", ".srt" if suffix == ".ja.srt" else suffix))
            elif suffix == ".mp4":
                rep.error(f"{label} がまだできていません（{src.name}）")
    first = state["jobs"][0]
    voice = package / "_audio_preview" / first / f"{first}_full.mp3"
    if voice.is_file():
        plan.append((voice, f"{stem}_音声{waiting}", ".mp3"))
    else:
        rep.error("音声がまだできていません")
    if not any(ext == ".mp4" for _, _, ext in plan) and not voice.is_file():
        return
    out.mkdir(parents=True, exist_ok=True)
    version = 1
    while any((out / f"{name}{f'_v{version}' if version > 1 else ''}{ext}").exists() for _, name, ext in plan):
        version += 1
    for src, name, ext in plan:
        target = out / f"{name}{f'_v{version}' if version > 1 else ''}{ext}"
        shutil.copyfile(src, target)
        print(f"- {target}")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="教材を course-video-producer に渡す")
    ap.add_argument("command", choices=("find", "build", "collect"))
    ap.add_argument("source", type=Path, nargs="?", help="build は台本.json、collect はパッケージ")
    ap.add_argument("--lesson", type=Path, help="教材の親フォルダ")
    ap.add_argument("--images", type=Path, help="動画だけで使う図のフォルダ")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.command == "find":
        found = find_producer()
        print(found or f"{PRODUCER} が見つかりません")
        return 0 if found else 1
    if not (args.source and args.lesson and args.out):
        ap.error("source、--lesson、--out が必要です")
    rep = kit.Report()
    try:
        (build if args.command == "build" else collect)(args, rep)
    except (ValueError, OSError, KeyError) as e:
        rep.error(str(e))
    for m in rep.errors:
        print(f"エラー: {m}")
    for m in rep.warnings:
        print(f"警告: {m}")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
