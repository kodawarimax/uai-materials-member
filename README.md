# U-AI 教材作成スキル（uai-materials-member）v4.2

テーマか資料を渡すだけで、教材一式を作るAIエージェント用スキルです。Antigravity、Claude、Codexで共通に使えます。

## できること

- **教材**：ブラウザで読める教材HTML、原稿、変換用JSON、制作メモ、受け渡し用ZIP
- **活動教材**：体験ワーク（画面）、ワークブック、おぼえるカード、グループ活動、講師用の進行ガイド
- **効果測定**：受講前・直後・1週間後のテスト、名前を隠した採点、伸びをまとめたレポート、紙のテスト（外部への通信なし）
- **資料の読み取り**：文章、PDF、音声、動画（字幕のない音声・動画は、文字起こしの道具が必要）
- **動画と音声**：別のスキル `course-video-producer` と連携して作成
- **分野**：知識、操作、手順、作成、対人、実技、語学、計算、制度。医療・法律・税金などは「専門家確認待ち」になる

## 使い方

| 環境 | 置き場所 | 呼び出し方 |
|---|---|---|
| Antigravity | `~/.gemini/config/skills/` | `/uai-materials-member` |
| Codex | `~/.agents/skills/` | `$uai-materials-member` |
| Claude Code | `~/.claude/skills/` | `/uai-materials-member` |
| Claudeアプリ | `dist/uai-materials-member.skill` を登録 | 「教材を作りたい」 |

`skills/uai-materials-member` を、丸ごと置き場所にコピーします。すぐ試すときは、次のように頼みます。

> おすすめモードで。テーマは、はじめての生成AI

## 構成

```
skills/uai-materials-member/   スキル本体（編集するのはここ）
  SKILL.md                     進め方
  references/                  本文、分野、資料、形式、動画、活動教材、効果測定の決まり
  scripts/                     lesson_kit / extract_source / active_kit / measure_kit / video_package
tools/build_dist.py            配布物を作り直す
tools/はじめにお読みください.txt  メンバー向けの説明書
dist/                          メンバー配布用ZIP と .skill（自動生成）
```

スキル本体を直したら、`python3 tools/build_dist.py` で `dist/` を作り直します。`dist/` の中は直接編集しません。

## 必要なもの

- Python 3.8以上（基本機能は標準ライブラリだけで動く）
- PDFの作成：ChromeまたはEdge（なければ印刷用HTMLになる）
- PDFの読み取り：popplerまたはpypdf　／　音声・動画の読み取り：ffmpeg、faster-whisper
- 動画と音声の作成：`course-video-producer`

## まだ確かめていないこと

- Antigravity、Codex、Claude Codeの実機での起動
- 実際の声の文字起こし
- 本物の受講者での効果測定
