# CIK to Ticker Mapping

這個專案將 SEC 及其他公開資料來源中的 CIK（Central Index Key）與 ticker 合併成一份可重建、可追蹤來源的對照表。

## 產出的檔案

執行建立流程後，`mapped/`會包含：

- `cik_to_ticker_mapping.json`：相容舊版的單一主 ticker對照表。
- `cik_to_tickers.json`：每個 CIK對應的所有 ticker及主 ticker。
- `cik_details.json`：公司名稱、ticker、各資料來源及完整詳細資訊。
- `conflicts.json`：多 ticker或需要人工檢查的 CIK。

主 ticker的選擇優先序為：exchange快照、2024年SEC快照、其他年度快照、sec-cik-mapper、legacy文本。輸出會保留來源資訊，不會在合併時無聲地丟失其他 ticker。

## 使用方式

需要 Python 3.9以上：

```powershell
python .\cik_to_ticker_mapping.py check
python .\cik_to_ticker_mapping.py validate
python .\cik_to_ticker_mapping.py build
python .\cik_to_ticker_mapping.py update --sec-user-agent "Your-App/1.0 (contact@example.com)"
```

- `check`：確認設定的來源檔案存在。
- `validate`：建立記憶體中的結果並驗證主 ticker及資料格式。
- `build`：產生`mapped/`中的所有 JSON檔案。
- `update`：下載兩份 SEC 官方 JSON、驗證資料量後原子覆寫來源快照，並立即重建全部映射檔。

`update`預設會讀取`SEC_USER_AGENT`環境變數；若未設定，會使用內建的描述性名稱。SEC 建議 User-Agent包含應用名稱及聯絡方式，因此建議在執行前設定：

```powershell
$env:SEC_USER_AGENT = "Your-App/1.0 (contact@example.com)"
python .\cik_to_ticker_mapping.py update
```

更新採原子寫入，不會直接刪除舊檔。若下載失敗或資料量異常，現有快照會保留。更新後仍建議檢視`mapped/conflicts.json`。

執行時不再依賴工作目錄，程式會以專案目錄為基準讀寫檔案。

## 測試

```powershell
python -m unittest discover -s tests -v
```

## 資料格式提醒

CIK代表公司的登記實體，一個CIK可能對應多個證券代號，例如普通股與優先股。因此程式保留完整 ticker清單；若只需用於股票價格或圖表，請使用各筆資料中的`primary_ticker`。

## 資料來源

- SEC `company_tickers.json`及年度快照
- SEC exchange資料快照
- `sec-cik-mapper`資料
- legacy `SEC_CIK_TICKER`映射

更新資料後請重新執行`validate`及`build`，並檢視`mapped/conflicts.json`中的衝突項目。

## 環境變數

- `SEC_USER_AGENT`：全域設定的 User-Agent 字串，用於 SEC 的請求。
- `SEC_COMPANY_TICKERS`：自訂 SEC `company_tickers.json`路徑。
- `SEC_EXCHANGE_SNAPSHOTS`：自訂 SEC exchange 資料快照路徑。
- `SEC_CIK_MAPPER`：自訂 `sec-cik-mapper`資料路徑。
- `LEGACY_SEC_CIK_TICKER`：自訂 legacy `SEC_CIK_TICKER`映射路徑。

## SEC 使用限制

請遵守 SEC 及其他資料來源的使用規範，避免對伺服器造成過大負擔。建議設置適當的請求間隔，並勿同時發送大量請求。

