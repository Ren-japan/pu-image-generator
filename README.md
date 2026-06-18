# 📣 かんたんPU画像ジェネレーター

参考画像のデザインそのまま、**文字とイラストだけ差し替え**てPUバナーを作る単機能ツール。
[winut](https://manage.winut.net) 運用フローの「離脱防止バナー準備」ステップ用。

## 使い方

1. 参考にするPU画像を1枚アップロード
2. ヘッドライン / サブコピー / はい・いいえボタン / 主題イラストを入力
3. サイズを選んで生成（デフォルト = winutポップアップ推奨 1000×1490px）
4. ダウンロード

AI文言生成・ジャンル設定・色設定なし。「ただの差し替え機」に徹した設計。

## セットアップ

```bash
pip install -r requirements.txt
cp .env.example .env   # OPENAI_API_KEY を記入
streamlit run app.py
```

## 技術

- 画像生成: OpenAI gpt-image-2（images.edit でスタイルトランスファー）
- 姉妹アプリ: seo-image-generator / line-image-generator
