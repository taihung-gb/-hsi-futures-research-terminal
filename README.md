# HSI Futures Research Terminal v8.3（GitHub Pages + Actions 自動更新版）

專為 **GitHub Pages + GitHub Actions** 打造的恆指研究終端，支援 Windows PC 與 iPad Safari 免手動匯入 CSV 自動載入最新收市數據，同時保留完整 13 分頁、10/10 單元驗證測試與一鍵生成離線 AI 研報。

## 專案結構

```text
.
├── index.html                           # 完整 13 分頁研究終端（啟動自動讀取 ./data/）
├── .github/
│   └── workflows/
│       └── update_hsi_data.yml          # 每個交易日 17:15 / 18:30 HKT 自動抓取並推送
├── scripts/
│   └── fetch_hsi_data.py                # 抓取近 2 年 ^HSI 日線並自動合併 data/hkex_hsi_oi.csv
├── data/
│   ├── hkex_hsi_oi.csv                  # 你的 HKEX OI 與結算價檔案（隨時可於 GitHub 覆蓋更新）
│   └── manifest.json                    # 數據更新時間與版本紀錄
└── README.md
```

## 快速部署步驟

### 1. 建立倉庫並推送
1. 在 GitHub 建立新倉庫（例如 `hsi-futures-research-terminal`），設為 **Public**。
2. 解壓壓縮包後，將全部檔案推送到 `main` 分支（包含隱藏資料夾 `.github/`）：
   ```bash
   git init
   git add .
   git commit -m "feat: deploy HSI Futures Research Terminal v8.3 GitHub Edition"
   git branch -M main
   git remote add origin https://github.com/taihung-gb/hsi-futures-research-terminal.git
   git push -u origin main
   ```
   *(若用 iPad 網頁拖放上傳，GitHub 網頁版不會上傳 `.github` 隱藏資料夾，請手動按 **Add file → Create new file**，檔名輸入 `.github/workflows/update_hsi_data.yml` 貼上內容即可。)*

### 2. 執行第一次 GitHub Actions 抓數
1. 進入倉庫 **Actions** 分頁 → 點左側 **Update HSI Research Data** → 按 **Run workflow**。
2. 等待約 30 秒變綠燈後，`data/hsi_1d.csv` 與 `data/manifest.json` 即會自動生成並合併 `data/hkex_hsi_oi.csv`。

### 3. 開啟 GitHub Pages
1. 進入倉庫 **Settings → Pages** → Source 選 `Deploy from a branch`，Branch 選 `main` / `/ (root)`，按 **Save**。
2. 約 1 分鐘後即可打開 `https://taihung-gb.github.io/hsi-futures-research-terminal/`，打開網頁自動同步最新數據與 OI。
