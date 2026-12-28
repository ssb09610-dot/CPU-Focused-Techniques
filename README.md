# CPU-Focused-Techniques

以 Python 標準庫與作業系統官方 API 學習「不修改硬體電壓、不超頻」的 CPU 效能技巧。

> 本專案用於教育與診錄，不保證任何環境都能提升效能；親和性、優先順序、記憶體修剪或電源計畫可能需要管理員權限。

## 功能

- Windows：透過 `ctypes` 呼叫 `SetPriorityClass`、`SetProcessAffinityMask`
- Windows：透過 `powercfg` 查詢或切換電源計畫
- Windows：透過 `SetProcessWorkingSetSizeEx` 提醒程序釋放工作集
- Linux：透過 `os.sched_*` 設定親和性，透過 `nice` 調整優先權
- Linux：讀取 `/proc` 記憶體資訊，視情況呼叫 `malloc_trim(0)`
- `ThreadPoolExecutor` 與 `ProcessPoolExecutor` 任務式並行範例
- `cProfile`、`tracemalloc` 與重複計時的簡易效能量測
- 無第三方套件，僅使用 Python 標準庫與作業系統公開介面

## 安裝與執行

需要 Python 3.10 或更新版本。

```bash
python -m cpu_toolkit.cli status
```

若要使用 `cpu-tools` 命令：

```bash
pip install -e .
cpu-tools status
```

## 常用命令

```bash
# 查看目前程序優先權、親和性、記憶體與電源狀態
cpu-tools status

# 查詢或設定目前程序優先權
cpu-tools priority
cpu-tools priority above_normal

# 查詢或設定 CPU 親和性（Windows/Linux）
cpu-tools affinity
cpu-tools affinity 0,2-3

# 查看記憶體；--apply 為目前流程提出釋放工作集要求
cpu-tools trim
cpu-tools trim --apply

# Windows 電源計畫
cpu-tools power --list
cpu-tools power "<power-plan-guid>"

# Linux 查看目前 CPU frequency governor
cpu-tools power

# 對 16 個工作分別比較執行緒與程序並行
cpu-tools parallel --tasks 16 --iterations 100000 --workers 4

# 單執行緒、執行緒或程序 CPU 基準測試
cpu-tools benchmark --mode process --tasks 16 --iterations 100000 --repeat 3

# cProfile 或 Python heap 峰值
cpu-tools profile --iterations 100000
cpu-tools profile --memory
```

## 安全與還原

> 危險操作預設封鎖：Realtime、其他 PID、電源計畫、工作集修剪與 strict ACL 都需要明確旗標。

```bash
# realtime 預設封鎖；需額外環境變數與兩個確認
$env:CPU_TOOLKIT_ALLOW_REALTIME="I_UNDERSTAND_THE_RISK"
cpu-tools priority realtime --allow-realtime --confirm-realtime I_UNDERSTAND_THE_RISK

# 儲存目前設定並套用預設；若要改系統電源計畫則需明確確認
cpu-tools game --pid <PID> --no-power
cpu-tools game --pid <PID> --allow-power-change --confirm-power-change I_UNDERSTAND_THE_RISK

# 還原 game 命令前的設定
cpu-tools restore

# 命名狀態與預覽模式
cpu-tools game --pid <PID> --name lol --priority above_normal --affinity 2-7 --dry-run
cpu-tools restore --name lol --dry-run

# 跨 PID 操作與工作集修剪需要獨立確認
cpu-tools game --pid <PID> --no-power --confirm-other-process
cpu-tools trim --pid <PID> --apply --allow-trim-other --confirm-trim-other I_UNDERSTAND_THE_RISK

# 修剪 PID 4 等核心系統程序時額外需要 allow-critical
cpu-tools trim --pid 4 --apply --allow-critical

# Windows 可用中文或英文計畫名稱
cpu-tools power 高效能
cpu-tools power "Balanced"
```

Windows 程序控制可能需要以系統管理員身分執行。對其他 PID 使用親和性或優先權控制時，程序必須擁有足夠權限。

### Windows 安全限制

- Realtime 優先權預設封鎖：需 `--allow-realtime`、`--confirm-realtime I_UNDERSTAND_THE_RISK`，以及環境變數 `CPU_TOOLKIT_ALLOW_REALTIME=I_UNDERSTAND_THE_RISK`；受保護系統程序一律禁止。
- 跨 PID priority/affinity/game/restore 操作需要 `--confirm-other-process`。
- 工作集修剪預設只允許目前程序；其他 PID 需要 `--allow-trim-other --confirm-trim-other I_UNDERSTAND_THE_RISK`，系統關鍵 PID 另需 `--allow-critical`。
- 電源計畫預設不變更；`power` 與 `game` 的系統範圍變更需要 `--allow-power-change` 與 `--confirm-power-change I_UNDERSTAND_THE_RISK`。
- Windows 目前僅支援低於 64 logical CPU 且不跨 processor group 的 affinity。超過此限制會明確拒絕。
- Windows state 的 strict ACL 為預設；目錄、暫存檔與最終檔案的保護失敗時會中止寫入或載入。僅可透過明確的 `--allow-insecure-acl` 退出此保護。

## 獨立範例

每個範例都聚焦於一項技巧，可直接執行：

```text
examples/01_priority_affinity.py
examples/02_power_plan.py
examples/03_memory_trim.py
examples/04_parallel_threads.py
examples/05_parallel_processes.py
examples/06_profile_benchmark.py
```

## 學習筆記

詳細原理與風險請見 [docs/README.zh-TW.md](docs/README.zh-TW.md)。

## 測試

```bash
python -m unittest discover -s tests -v
```
