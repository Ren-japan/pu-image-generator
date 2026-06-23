"""
かんたんPU画像ジェネレーター（単機能）

winut運用フローの「バナー画像準備」用。
参考画像を1枚アップロード → 主要フィールドに文字を入れる → 参考画像のデザインそのまま
文字とイラストだけ差し替えたPUバナーを生成する。

AI文言生成・ジャンル設定・色設定なし。「ただの差し替え機」に徹する。
"""

import io
import os
import datetime
import streamlit as st
from dotenv import load_dotenv
from pathlib import Path
from PIL import Image

PROJECT_ROOT = Path(__file__).parent
load_dotenv(PROJECT_ROOT / ".env")

from lib.openai_image_client import OpenAIImageClient
from lib.image_postprocessor import resize_to_target, trim_whitespace, image_to_bytes

st.set_page_config(
    page_title="かんたんPU画像ジェネレーター",
    page_icon="📣",
    layout="centered",
)

# ----- セッションステート -----
if "openai_api_key" not in st.session_state:
    st.session_state.openai_api_key = os.getenv("OPENAI_API_KEY", "")
if "pu_results" not in st.session_state:
    st.session_state.pu_results = []

# サイズプリセット（winutポップアップ推奨 = 1000×1490）
SIZE_PRESETS = {
    "winut ポップアップ (1000×1490)": (1000, 1490),
    "スクエア (1080×1080)": (1080, 1080),
    "縦長 (1080×1920 / ストーリー)": (1080, 1920),
    "横長 (1200×630)": (1200, 630),
}

# OpenAI出力サイズ（gpt-image-2は離散値）への丸め
def _openai_size(w: int, h: int) -> str:
    r = w / h
    if r < 0.85:
        return "1024x1536"   # 縦長
    if r > 1.2:
        return "1536x1024"   # 横長
    return "1024x1024"       # 正方形


# =============================================================
# ヘッダー
# =============================================================
st.title("📣 かんたんPU画像ジェネレーター")
st.caption("参考画像のデザインそのまま、文字とイラストだけ差し替え。winutの離脱防止バナー準備用。")

# APIキー状態
if not st.session_state.openai_api_key:
    st.warning("OpenAI APIキーが未設定です。下に入力してください。")
    key_in = st.text_input("OpenAI API Key", type="password", key="key_input")
    if key_in:
        st.session_state.openai_api_key = key_in
        st.rerun()
    st.stop()
else:
    st.success("OpenAI API: 設定済み", icon="✅")

st.divider()

# =============================================================
# Step 1: 参考画像
# =============================================================
st.subheader("Step 1: 参考にするPU画像を読み込み")
st.caption("過去に使ったPU/離脱防止バナーなど、デザインを真似したい画像を1枚。"
           "ファイル選択・ドラッグ&ドロップ・クリップボード貼り付け（Cmd/Ctrl+V）のどれでもOK。")

ref_image = None

up_col, paste_col = st.columns([2, 1])

with up_col:
    st.markdown("**A. ファイル選択 / ドラッグ&ドロップ**")
    ref_file = st.file_uploader(
        "ここに画像をドラッグ&ドロップ、またはクリックして選択",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=False,
        key="ref_uploader",
        label_visibility="collapsed",
    )
    if ref_file:
        ref_image = Image.open(ref_file).convert("RGB")

with paste_col:
    st.markdown("**B. コピペ貼り付け**")
    try:
        from streamlit_paste_button import paste_image_button
        paste_result = paste_image_button(
            label="📋 クリップボードから貼り付け",
            key="paste_btn",
            errors="ignore",
        )
        if paste_result is not None and getattr(paste_result, "image_data", None) is not None:
            ref_image = paste_result.image_data.convert("RGB")
    except Exception:
        st.caption("（貼り付けボタンの読み込みに失敗。ファイル選択を使ってください）")

if ref_image is not None:
    st.image(ref_image, caption="この参考画像のデザインを踏襲します", width=300)

# =============================================================
# Step 2: 差し替える文字（診断PU構成）
# =============================================================
st.subheader("Step 2: 差し替える文字")
st.caption("離脱防止ポップアップ（診断PU）の構成に合わせたフィールドです。")

diagnosis_name = st.text_input(
    "① 診断名（上部の大きいタイトル）",
    placeholder="例: ダイエット薬診断 / 隠れ肥満度チェック",
    key="f_diag",
)
main_copy = st.text_input(
    "② メインコピー（中央の訴求文）",
    placeholder="例: 自分に合うダイエット薬を知りたい",
    key="f_main",
)
hook = st.text_input(
    "③ 煽りテキスト（ボタン上の吹き出し）",
    value="LINEでたった15秒！",
    key="f_hook",
)
c1, c2 = st.columns(2)
with c1:
    yes_label = st.text_input("④ 「はい」ボタン", value="はい", key="f_yes")
with c2:
    no_label = st.text_input("　「いいえ」ボタン", value="いいえ", key="f_no")

visual = st.text_area(
    "⑤ 中央ビジュアルの指定（商品画像 or 人物イラスト）",
    placeholder="例: マンジャロやリベルサスなどダイエット薬のパッケージ画像 / お腹を気にする悩む女性のイラスト",
    height=70,
    key="f_visual",
)

# =============================================================
# Step 3: サイズ + 生成
# =============================================================
st.subheader("Step 3: サイズと生成")

size_label = st.radio(
    "出力サイズ",
    options=list(SIZE_PRESETS.keys()),
    index=0,  # winut推奨をデフォルト
    key="size_preset",
)
out_w, out_h = SIZE_PRESETS[size_label]

n_variations = st.slider("生成枚数（バリエーション）", 1, 4, 1, key="n_var")

st.caption(f"出力: {out_w}×{out_h}px")

can_generate = bool(ref_image) and bool(diagnosis_name.strip()) and bool(main_copy.strip())
if not can_generate:
    st.info("参考画像のアップロードと、①診断名・②メインコピーの入力をしてください。")

if st.button("🚀 PU画像を生成", type="primary", disabled=not can_generate, use_container_width=True):
    client = OpenAIImageClient(api_key=st.session_state.openai_api_key)

    # プロンプト（参考画像のデザイン完全コピー + 診断PUの各要素を差し替え）
    visual_line = f"- 中央のビジュアル（商品画像 or 人物イラスト）: {visual.strip()}\n" if visual.strip() else ""
    hook_line = f"- ボタン上の煽りテキスト（吹き出し）: 「{hook.strip()}」\n" if hook.strip() else ""
    prompt = f"""【出力画像サイズ: {out_w}×{out_h}px】

添付の参照画像のデザインを完全にコピーして、テキストと中央のビジュアルだけ差し替えた
LINE誘導の離脱防止ポップアップ（診断PU）バナーを作成してください。

【最重要原則】
- 参照画像のレイアウト・配色・フォント・装飾・背景・ボタンや吹き出しの形状/位置を完全にコピーする
- 参照画像に存在する要素だけを描画し、新しい要素は追加しない
- 参照画像の元の文字は全て無視して、下記の文字に差し替える（元の文言を残さない）

【差し替える文字（これ以外の文字は一切描画しない）】
- 上部の診断名（最も大きいタイトル）: 「{diagnosis_name.strip()}」
- 中央のメインコピー（訴求文）: 「{main_copy.strip()}」
{hook_line}- 「はい」ボタン内の文字: 「{yes_label.strip()}」
- 「いいえ」ボタン内の文字: 「{no_label.strip()}」
{visual_line}
【メインコピーの強調ルール（最重要）】
- 中央のメインコピーは、この画像で **最も目立つ訴求要素**。診断名の次に大きく、しっかり読ませる
- フォントサイズは大きめにする。横幅いっぱいに小さい字でビチビチに詰めるのは厳禁
- 文が長い場合は **意味の切れ目で2〜3行に改行** し、各行が画像幅にちょうど収まるバランスにする
- キーワード（商品名・悩みの核）はマーカーや色変えで強調（参照画像に強調表現があれば踏襲）

【イラスト/ビジュアルのテイスト統一ルール（AI感を消す）】
- 中央のビジュアルは、**参照画像のイラストの画風・タッチ・塗り・線の質感に完全に合わせる**
- 参照画像がフラットイラスト調ならフラットイラストで、手描き風なら手描き風で統一する
- 商品画像と人物イラストで画風を混在させない（写実的な商品＋イラストの人物 のような不一致は禁止）
- 全要素が「同じ絵師が描いた1枚」に見えるよう、テイストを徹底的に揃える

【参照画像の固定装飾（あれば踏襲、なければ無理に追加しない）】
- 「あなたにぴったりの」等の小さい煽り（診断名の上の吹き出し）
- スマホを持った手 + 「無料診断」の装飾

【厳守ルール】
- 上記「」内の文字を一字一句そのまま描画。文言を変えたり省略したり追加しない
- 診断名は参照画像のタイトル位置、メインコピーは中央、ボタンはボタン位置に配置
- 「はい」「いいえ」の二択ボタンを参照画像と同じ形状・色・位置で描く
- テキストは日本語のみ
- 参照画像にない別ブランドのロゴ・商品・文言を勝手に足さない
"""

    openai_size = _openai_size(out_w, out_h)
    progress = st.progress(0, text="生成中...")
    st.session_state.pu_results = []
    for i in range(n_variations):
        progress.progress((i + 1) / n_variations, text=f"生成中... ({i+1}/{n_variations})")
        try:
            img, _txt = client.generate_image(
                prompt=prompt,
                reference_images=[ref_image],
                aspect_ratio="9:16" if out_h > out_w else ("16:9" if out_w > out_h else "1:1"),
                image_size="2K",
            )
            if img:
                # 指定サイズにリサイズ（gpt-image-2の離散サイズ→希望サイズ）
                final = resize_to_target(img, out_w, out_h)
                st.session_state.pu_results.append(final)
        except Exception as e:
            st.error(f"生成エラー: {e}")
    progress.progress(1.0, text="完了!")
    st.rerun()

# =============================================================
# 結果
# =============================================================
if st.session_state.pu_results:
    st.divider()
    st.subheader("生成結果")
    st.caption("気になる箇所があれば、各画像の下の「修正指示」で出し直せます。")

    for i, img in enumerate(st.session_state.pu_results):
        img_col, ctrl_col = st.columns([1, 1])
        with img_col:
            st.image(img, caption=f"バリエーション {i+1}（{img.size[0]}×{img.size[1]}px）", use_container_width=True)
            st.download_button(
                f"⬇️ バリエーション{i+1} をダウンロード",
                data=image_to_bytes(img),
                file_name=f"pu_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{i+1}.png",
                mime="image/png",
                key=f"dl_{i}",
                use_container_width=True,
            )
        with ctrl_col:
            st.markdown("**✏️ 指示を加えて再生成**")
            refine_text = st.text_area(
                "修正指示",
                placeholder="例:\n・はいボタンをもっと大きく\n・メインコピーの文字をさらに大きく\n・女性の表情を笑顔に\n・薬のパッケージを箱だけに",
                height=120,
                key=f"refine_text_{i}",
                label_visibility="collapsed",
            )
            if st.button("🔄 この指示で再生成", key=f"refine_btn_{i}", disabled=not refine_text.strip(), use_container_width=True):
                with st.spinner("再生成中..."):
                    try:
                        client = OpenAIImageClient(api_key=st.session_state.openai_api_key)
                        instruction = (
                            "この画像を以下の指示に従って修正してください。\n"
                            "レイアウト・配色・フォント・テイスト・指示されていない要素はすべて維持し、"
                            "指示された箇所だけを変更すること。元の文字は変えない（指示で文字変更を求められた場合のみ変える）。\n\n"
                            f"【修正指示】\n{refine_text.strip()}"
                        )
                        new_img, _ = client.refine_image(current_image=img, instruction=instruction)
                        if new_img:
                            st.session_state.pu_results[i] = resize_to_target(new_img, img.size[0], img.size[1])
                            st.rerun()
                        else:
                            st.error("再生成に失敗しました。指示を変えて再試行してください。")
                    except Exception as e:
                        st.error(f"再生成エラー: {e}")
        st.divider()
