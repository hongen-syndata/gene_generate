# gene_generate 開発ルール

## コンセプト
- 疾患名から、本物のリファレンス配列（GRCh38）に架空の変異を入れた**合成テストデータ**を作る、自分の研究用ツール。
- 塩基配列は LLM に作らせない。LLM を使うのは「疾患 → 遺伝子」の対応付けだけ。
- リファレンス配列は Ensembl REST API（APIキー不要）から取得し、ローカルにキャッシュする。
- 出力の土台は FASTA（REF/ALT）＋ 正解 VCF。FASTQ などは後から出力処理を足せる構成にする。

## ゲノムの扱い（間違えると結果が静かに狂う部分）
- 位置は常に **GRCh38 のゲノム座標**（1 始まり・終了位置を含む・forward strand）で持つ。cDNA 番号や配列内の文字数を座標として使わない。
- 配列内の位置（0 始まり）は関数の内部だけにとどめ、変数名を `idx` にして区別する。
- 配列は遺伝子の向きに関係なく forward strand で持つ（VCF に合わせる）。
- 乱数を使う処理は必ず `seed` を受け取り、同じ入力なら同じ出力になるようにする。
- 想定外のデータは黙って処理を続けず、`ValueError` で止める。

## コーディング
- Python 3.12 で動くこと（CI のバージョン）。
- 型は pydantic の `BaseModel` と型ヒントで書く。モデルの `Field(description=...)` は英語。
- コメントと docstring は日本語。「何をしているか」ではなく「なぜそうするか」を書く。
- 外部ライブラリは必要最小限。追加するときは先にユーザーに相談する。
- `ruff check .` で警告ゼロを保つ（設定は `ruff.toml`、CI でもチェックする）。

## テスト
- `app/` の構成に合わせて `app/tests/` に置く（例: `services/x.py` → `tests/services/test_x.py`）。
- 正常系と異常系の両方を書く。バグを直したら、そのバグを再現するテストを必ず追加する。
- 外部通信と LLM はモックする。本物に接続するテストは環境変数（例: `ENSEMBL_LIVE=1`）を設定したときだけ実行する。
- テストは公開している関数（入口）を通して行い、モックは外部との境目（通信・LLM）だけにする。入口からだと再現しにくい条件だけ、内部の関数を直接テストする。
- モデルを返す関数のテストは、期待するモデルを丸ごと組み立てて `==` で比較する（項目を個別に assert すると確認漏れが出るため）。
- 実行は WSL の `.venv` から（Windows 側の Python には依存が入っていない）:
  ```
  wsl bash -c "cd '/mnt/c/Users/takah/OneDrive/ドキュメント/gene_generate' && .venv/bin/python -m pytest app/tests -q"
  wsl bash -c "cd '/mnt/c/Users/takah/OneDrive/ドキュメント/gene_generate' && .venv/bin/ruff check ."
  ```

## Git の運用
- 作業ごとにブランチを切る（`feature/` `fix/` `chore/`）。main へは PR 経由でマージする。
- コミット・push・PR は**ユーザーの指示があってから**行う。
- コミットメッセージは英語、1 行目は命令形（例: `Add ...`, `Fix ...`）。PR の本文は日本語。
- PR 前に `origin/main` の最新へ rebase する。
- マージ後はブランチをローカルとリモートの両方から削除する。
