# EDF Viewer

以 [Streamlit](https://streamlit.io/) 製作的 EDF 睡眠多項生理檢查（PSG）訊號檢視器。
可以逐個 epoch 瀏覽波形、依睡眠分期標註快速跳轉，並匯出一份中文睡眠報告 PDF。

## 功能

- **讀取 EDF 檔案** — 從 `data/` 目錄挑選，或直接在瀏覽器上傳 `.edf` 檔
- **自動配對 hypnogram** — 依檔名自動尋找對應的睡眠分期標註檔（見下方「資料放置」）
- **逐 epoch 波形檢視** — 以 Plotly 繪製，每個頻道一列共用時間軸，可捲動縮放、拖曳平移
- **頻道篩選** — 側邊欄自由勾選要顯示的頻道
- **可調 epoch 長度** — 預設 30 秒，可設定 1～600 秒；切換長度時會盡量停留在原本的時間點
- **睡眠分期顯示** — 標示目前 epoch 的分期（W / N1 / N2 / N3 / N4 / REM），各分期有固定配色
- **分期跳轉** — 選定目標分期後按「跳到下一個」，會從目前位置往後尋找（找到結尾會繞回開頭）
- **頻道統計** — 展開面板顯示目前 epoch 各頻道的最大值、最小值、平均值、標準差
- **睡眠報告 PDF** — 一鍵下載，內含 hypnogram 圖與各項睡眠指標

## 環境需求

Python 3.9 以上。相依套件列於 `requirements.txt`：

| 套件 | 用途 |
| --- | --- |
| `streamlit` | 網頁介面 |
| `mne` | 讀取 EDF 與標註 |
| `plotly` | 波形互動圖 |
| `numpy` | 數值運算 |
| `matplotlib` | 報告中的 hypnogram 圖 |
| `reportlab` | 產生 PDF |

## 安裝

```bash
git clone https://github.com/chiayumd15/edf-viewer.git
cd edf-viewer
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

## 執行

```bash
./run.sh
```

或直接：

```bash
./venv/bin/streamlit run app.py
```

瀏覽器會自動開啟 `http://localhost:8501`。

## 資料放置

程式預設讀取 **專案資料夾旁邊**的 `data/` 目錄（也就是 `edf-viewer/../data/`）：

```
.
├── data/
│   ├── SC4002E0-PSG.edf          ← 訊號檔
│   └── SC4002EC-Hypnogram.edf    ← 睡眠分期標註
└── edf-viewer/
    ├── app.py
    └── ...
```

`.edf` 資料檔沒有納入版本控制，需要自行放入。範例檔案可從
[PhysioNet Sleep-EDF Database](https://physionet.org/content/sleep-edfx/) 取得。

若不想建立 `data/` 目錄，也可以在側邊欄選「上傳檔案」直接上傳，
但上傳的檔案不會自動配對 hypnogram，因此不會有分期顯示與睡眠報告。

**hypnogram 自動配對規則**：以 PSG 檔名去掉結尾的 `-PSG` 後，再去掉最後一個字元作為前綴，
在 `data/` 中尋找檔名含 `hypnogram`（不分大小寫）且以該前綴開頭的檔案。
例如 `SC4002E0-PSG.edf` → 前綴 `SC4002E` → 配對到 `SC4002EC-Hypnogram.edf`。

檔名含 `hypnogram` 的檔案不會出現在訊號檔選單中。

## 操作說明

**側邊欄**依序是檔案來源、頻道選擇、epoch 長度設定，以及睡眠報告下載按鈕。
沒有偵測到分期標註時，報告按鈕會顯示「無睡眠分期標註，無法產生報告」。

**主畫面上方**的導覽列由左至右為：`-100`、`-1`、epoch 編號輸入框、`+1`、`+100`、
目標分期下拉選單、「跳到下一個」按鈕。編號輸入框可直接輸入數字跳到指定 epoch。

**波形圖**支援滑鼠滾輪縮放與拖曳平移。頻道太多時圖會自動增高（上限 1000 px）。

## 睡眠報告內容

報告以 A4 排版，包含：

- **基本資訊** — 檔案名稱、錄製時間、總記錄時長、頻道數與取樣率、報告產生時間
- **hypnogram 圖** — 以階梯圖呈現整夜分期變化（縱軸由下而上為 N4 / N3 / N2 / N1 / REM / W）
- **睡眠結構** — 總記錄時間（TRT）、總睡眠時間（TST）、睡眠效率、
  入睡潛伏期、入睡後清醒時間（WASO）、覺醒次數
- **各分期時長與佔比** — W / N1 / N2 / N3 / N4 / REM 六期
- **各頻道統計** — 全段訊號的最大值、最小值、平均值、標準差

中文字型會依序嘗試 `Arial Unicode`、`STHeiti`，都找不到時退回 reportlab 內建的
`MSung-Light`，因此在非 macOS 環境也能正常輸出中文。

## 專案結構

```
edf-viewer/
├── app.py             # 全部程式邏輯
├── requirements.txt
├── run.sh             # 啟動腳本
└── README.md
```

## 備註

- EDF 檔案與 `venv/` 已列入 `.gitignore`，不會進版控。
- 上傳的檔案會依內容 MD5 快取在系統暫存目錄，重複上傳同一份檔案不會重新寫入。
- EDF 讀取與報告產生都有 Streamlit 快取，切換 epoch 時不會重新載入整個檔案。
