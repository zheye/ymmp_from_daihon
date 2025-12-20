import streamlit as st
import json
import pandas as pd
import copy
import os
import requests
import contextlib
import wave

# ==========================================
# Webアプリ設定
# ==========================================
st.set_page_config(page_title="YMM4 プロジェクト生成ツール", layout="wide")
st.title("🎬 YMM4 プロジェクト生成ツール")
st.write("台本CSVとテンプレートYMMPから、APIで時間を計算してズレないタイムラインを生成します。")

# サイドバー設定
st.sidebar.header("⚙️ API設定")
voicevox_url = st.sidebar.text_input("VOICEVOX URL", "http://127.0.0.1:50021")
coeiroink_url = st.sidebar.text_input("COEIROINK URL", "http://127.0.0.1:50032")

# キャラクター設定 (必要に応じて拡張可能)
CHAR_SETTINGS = {
    "ぬりー様": {
        "api_type": "voicevox_v2",
        "url": voicevox_url,
        "speaker_id": 2
    },
    "しお": {
        "api_type": "coeiroink_v1",
        "url": coeiroink_url,
        "target_name": "ディアちゃん"
    },
    "しお君": {
        "api_type": "coeiroink_v1",
        "url": coeiroink_url,
        "target_name": "ディアちゃん"
    }
}

# 画像位置・拡大率設定
# キャラクター画像の設定（キャラクター名でマッチング）
CHAR_IMAGE_SETTINGS = {
    "しお君": {"x": -836.0, "y": 416.0, "zoom": 23.9},
    "しお": {"x": -836.0, "y": 416.0, "zoom": 23.9},
    "ぬりー様": {"x": 836.0, "y": 416.0, "zoom": 23.9},
}

# その他の画像の設定（カラム名でマッチング）
IMAGE_COLUMN_SETTINGS = {
    "地図画像": {"x": 0.0, "y": -110.0, "zoom": 79.1},
    "検索画像": {"x": 432.0, "y": 0.0, "zoom": 100.0},
    "生成画像": {"x": 432.0, "y": 0.0, "zoom": 100.0},
    "情報パネル画像": {"x": 578.0, "y": -353.0, "zoom": 100.0},
}

# ==========================================
# ロジック関数群
# ==========================================
coeiroink_cache = {}

def get_coeiroink_info(base_url, target_name):
    key = f"{base_url}_{target_name}"
    if key in coeiroink_cache: return coeiroink_cache[key]
    try:
        res = requests.get(f"{base_url}/v1/speakers", timeout=2)
        if res.status_code != 200: return None, None
        for sp in res.json():
            sname = sp.get('speakerName', sp.get('name', ''))
            if target_name in sname or sname in target_name:
                uuid = sp['speakerUuid']
                styles = sp.get('styles', [])
                if styles:
                    coeiroink_cache[key] = (uuid, styles[0]['styleId'])
                    return uuid, styles[0]['styleId']
    except: pass
    return None, None

def calculate_duration_voicevox(query_data):
    try:
        total_sec = 0.0
        for phrase in query_data.get('accent_phrases', []):
            for mora in phrase.get('moras', []):
                total_sec += (mora.get('consonant_length') or 0.0) + (mora.get('vowel_length') or 0.0)
            pause = phrase.get('pause_mora')
            if pause:
                total_sec += (pause.get('consonant_length') or 0.0) + (pause.get('vowel_length') or 0.0)
        speed = query_data.get('speedScale', 1.0)
        if speed > 0: total_sec /= speed
        total_sec += query_data.get('prePhonemeLength', 0.1) + query_data.get('postPhonemeLength', 0.1)
        return total_sec
    except: return 0.0

def calculate_duration_coeiroink(prosody_data):
    try:
        mora_count = 0
        for phrase in prosody_data.get('detail', []):
            if isinstance(phrase, list): mora_count += len(phrase)
        return (mora_count * 0.15) + 0.5
    except: return 0.0

def get_duration_frames(text, char_name):
    setting = CHAR_SETTINGS.get(char_name)
    if not setting:
        for k in CHAR_SETTINGS:
            if k in char_name: setting = CHAR_SETTINGS[k]; break
    if not setting: return None

    try:
        url = setting['url']
        if setting['api_type'] == "coeiroink_v1":
            uuid, style_id = get_coeiroink_info(url, setting['target_name'])
            if not uuid: return None
            res = requests.post(
                f"{url}/v1/estimate_prosody",
                json={"text": text, "speakerUuid": uuid, "styleId": style_id},
                timeout=3
            )
            if res.status_code == 200:
                sec = calculate_duration_coeiroink(res.json())
                return int(sec * 60) + 15
        elif setting['api_type'] == "voicevox_v2":
            res = requests.post(
                f"{url}/audio_query",
                params={"text": text, "speaker": setting['speaker_id']},
                timeout=3
            )
            if res.status_code == 200:
                sec = calculate_duration_voicevox(res.json())
                return int(sec * 60) + 15
    except: pass
    return None

# ==========================================
# メイン処理 UI
# ==========================================

col1, col2 = st.columns(2)

# デフォルトのテンプレートファイル名
DEFAULT_TEMPLATE = "template.ymmp"

with col1:
    uploaded_ymmp = st.file_uploader("1. テンプレートYMMPを選択 (任意)", type=["ymmp"])
    
    # アップロードがない場合、ローカルファイルを探す
    if not uploaded_ymmp:
        if os.path.exists(DEFAULT_TEMPLATE):
            st.success(f"✅ デフォルトテンプレート '{DEFAULT_TEMPLATE}' を使用します")
        else:
            st.warning(f"⚠️ テンプレートが選択されておらず、'{DEFAULT_TEMPLATE}' も見つかりません")

with col2:
    uploaded_csv = st.file_uploader("2. 台本CSVを選択 (必須)", type=["csv"])

# 実行ボタンの有効化条件
is_ready = False
ymmp_source = None

if uploaded_ymmp:
    ymmp_source = uploaded_ymmp
    is_ready = True
elif os.path.exists(DEFAULT_TEMPLATE):
    # ファイルパスを直接指定する場合
    ymmp_source = DEFAULT_TEMPLATE
    is_ready = True

if is_ready and uploaded_csv:
    if st.button("🚀 プロジェクト生成開始", type="primary"):
        progress_bar = st.progress(0)
        status_text = st.empty()
        
        try:
            # 1. データ読み込み
            if isinstance(ymmp_source, str):
                # ローカルファイルパスの場合
                with open(ymmp_source, 'r', encoding='utf-8-sig') as f:
                    ymmp_data = json.load(f)
            else:
                # アップロードされたファイルオブジェクトの場合
                ymmp_data = json.load(ymmp_source)

            try:
                df = pd.read_csv(uploaded_csv, encoding='utf-8')
            except:
                uploaded_csv.seek(0)
                df = pd.read_csv(uploaded_csv, encoding='cp932')

            # 2. 初期化
            full_data = copy.deepcopy(ymmp_data)
            
            # タイムライン取得 (安全策)
            timelines = ymmp_data.get('Timelines', [])
            if not timelines:
                st.error("テンプレートにタイムラインが見つかりません。")
                st.stop()
                
            source_items = timelines[0].get('Items', [])
            
            # 画像カラムの動的検出（「～画像」で終わるカラムを検出）
            all_image_columns = [col for col in df.columns if col.endswith('画像')]
            
            # キャラ画像を最前面に配置し、その他はCSV列順で並べる
            image_columns = []
            if 'キャラ画像' in all_image_columns:
                image_columns.append('キャラ画像')
                # キャラ画像以外を元の順序で追加
                image_columns.extend([col for col in all_image_columns if col != 'キャラ画像'])
            else:
                image_columns = all_image_columns
            
            # レイヤー番号の計算（画像数に応じて動的に調整）
            num_image_layers = len(image_columns)
            audio_layer = 1 + num_image_layers
            video_layer = 2 + num_image_layers
            text_layer = 3 + num_image_layers
            
            templates = {'Voice': {}, 'Image': None, 'Audio': None, 'Video': None, 'Text': None}
            
            for item in source_items:
                itype = item.get('$type', '')
                if 'VoiceItem' in itype:
                    cname = item.get('CharacterName')
                    if cname: templates['Voice'][cname] = item
                elif 'ImageItem' in itype and not templates['Image']: templates['Image'] = item
                elif 'AudioItem' in itype and not templates['Audio']: templates['Audio'] = item
                elif 'VideoItem' in itype and not templates['Video']: templates['Video'] = item
                elif 'TextItem' in itype and not templates['Text']: templates['Text'] = item

            if not templates['Text']:
                templates['Text'] = {
                    "$type": "YukkuriMovieMaker.Project.Items.TextItem, YukkuriMovieMaker",
                    "Text": "", "Layer": 4, "X": {"Values": [{"Value": 0.0}]}, "Y": {"Values": [{"Value": 180.0}]},
                    "FontSize": {"Values": [{"Value": 50.0}]}, "FontColor": "#FFFFFFFF", "Opacity": {"Values": [{"Value": 100.0}]}
                }

            new_items = []
            script_data = []  # セリフCSV用のデータ
            current_frame = 0
            total_rows = len(df)

            # 3. ループ処理
            for index, row in df.iterrows():
                progress = int((index / total_rows) * 100)
                progress_bar.progress(progress)
                
                cname = str(row.get('キャラクター名', '')).strip()
                serif = str(row.get('セリフ', '')).strip()
                img_p = str(row.get('画像', '')).strip()
                se_p = str(row.get('効果音', '')).strip()
                vid_p = str(row.get('動画', '')).strip()
                txt_c = str(row.get('テキスト', '')).strip()

                if serif == 'nan': serif = ""
                
                # セリフCSV用のデータ収集
                if serif:
                    script_data.append({
                        'キャラクター名': cname,
                        'セリフ': serif
                    })
                
                # APIで長さを計算
                length = len(serif) * 15 + 30 if serif else 60
                if serif:
                    status_text.text(f"計算中: {cname}「{serif[:10]}...」")
                    api_frames = get_duration_frames(serif, cname)
                    if api_frames: length = api_frames

                    tmpl = templates['Voice'].get(cname)
                    if not tmpl and templates['Voice']:
                        for k in templates['Voice']:
                            if cname in k or k in cname: tmpl = templates['Voice'][k]; break
                        if not tmpl: tmpl = list(templates['Voice'].values())[0]

                    if tmpl:
                        item = copy.deepcopy(tmpl)
                        item['Frame'] = current_frame
                        item['Length'] = length
                        item['Serif'] = serif
                        item['Layer'] = 0
                        item['CharacterName'] = tmpl.get('CharacterName', cname)
                        # 内部生成させるのでHatsuon等は消す
                        item['Hatsuon'] = None
                        item['PhoneticParams'] = None
                        if 'FilePath' in item: del item['FilePath']
                        if 'IsWaveformEnabled' in item: del item['IsWaveformEnabled']
                        new_items.append(item)

                # 検出されたすべての画像カラムを処理
                for idx, img_col in enumerate(image_columns):
                    img_path = str(row.get(img_col, '')).strip()
                    if img_path and img_path != 'nan' and templates['Image']:
                        item = copy.deepcopy(templates['Image'])
                        item['Frame'] = current_frame
                        item['Length'] = length
                        item['FilePath'] = img_path.replace('"', '').replace('\\', '/')
                        item['Layer'] = 1 + idx  # 画像の順序に応じてレイヤーを割り当て
                        
                        # 位置と拡大率の設定を適用
                        settings = None
                        
                        # キャラ画像の場合、キャラクター名でマッチング
                        if img_col == 'キャラ画像':
                            for char_key in CHAR_IMAGE_SETTINGS:
                                if char_key in cname or cname in char_key:
                                    settings = CHAR_IMAGE_SETTINGS[char_key]
                                    break
                        # その他の画像はカラム名でマッチング
                        elif img_col in IMAGE_COLUMN_SETTINGS:
                            settings = IMAGE_COLUMN_SETTINGS[img_col]
                        
                        # 設定が見つかった場合、X, Y, Zoom を適用
                        if settings:
                            item['X'] = {'Values': [{'Value': settings['x']}]}
                            item['Y'] = {'Values': [{'Value': settings['y']}]}
                            item['Zoom'] = {'Values': [{'Value': settings['zoom']}]}
                        
                        new_items.append(item)
                
                if se_p and se_p != 'nan' and templates['Audio']:
                    item = copy.deepcopy(templates['Audio'])
                    item['Frame'] = current_frame
                    item['Length'] = length
                    item['FilePath'] = se_p.replace('"', '').replace('\\', '/')
                    item['Layer'] = audio_layer
                    new_items.append(item)

                if vid_p and vid_p != 'nan' and templates['Video']:
                    item = copy.deepcopy(templates['Video'])
                    item['Frame'] = current_frame
                    item['Length'] = length
                    item['FilePath'] = vid_p.replace('"', '').replace('\\', '/')
                    item['Layer'] = video_layer
                    item['IsLooped'] = True
                    item['X'] = {"Values": [{"Value": 0.0}]}
                    item['Opacity'] = {"Values": [{"Value": 100.0}]}
                    new_items.append(item)

                if txt_c and txt_c != 'nan' and templates['Text']:
                    item = copy.deepcopy(templates['Text'])
                    item['Frame'] = current_frame
                    item['Length'] = length
                    item['Text'] = txt_c
                    item['Layer'] = text_layer
                    new_items.append(item)

                current_frame += length

            full_data['Timelines'][0]['Items'] = new_items
            
            # 4. JSON生成とダウンロードボタン
            # 容量対策のため separators を指定して圧縮
            result_json = json.dumps(full_data, ensure_ascii=False, separators=(',', ':'))
            
            # セリフCSVの生成
            script_df = pd.DataFrame(script_data)
            script_csv = script_df.to_csv(index=False, header=False, encoding='utf-8')
            
            progress_bar.progress(100)
            status_text.text("✅ 生成完了！")
            st.success(f"全 {len(new_items)} アイテムの生成が完了しました。")
            
            # 2つのダウンロードボタンを横並びで配置
            base_name = os.path.splitext(uploaded_csv.name)[0]
            col1, col2 = st.columns(2)
            
            with col1:
                st.download_button(
                    label="💾 .ymmpファイルをダウンロード",
                    data=result_json,
                    file_name=f"{base_name}_output.ymmp",
                    mime="application/json"
                )
            
            with col2:
                st.download_button(
                    label="📄 セリフCSVをダウンロード",
                    data=script_csv,
                    file_name=f"{base_name}_script.csv",
                    mime="text/csv"
                )

        except Exception as e:
            st.error(f"エラーが発生しました: {e}")
            # st.exception(e) # 詳細ログが必要ならコメントアウト解除