# CPU 最佳化學習筆記

## 1. 程序優先權與親和性

優先權決定排程器何時選擇程序執行，親和性決定程序可以在哪些邏輯處理器執行。

- 優先權不等於加速：過高優先權可能餓死其他工作。
- 親和性也不等於更快：不必要的 CPU 限制會讓排程彈性變差。
- 最適合親和性的是已知 NUMA 或硬體隔離需求，不是盲目綁死所有程序。

Windows 使用 `SetPriorityClass` 與 `SetProcessAffinityMask`；Linux 使用 `nice()` 與 `sched_setaffinity()`。親和性遮罩可用逗號與連字號表示，例如 `0,2-3`。

## 2. 電源計畫與電源狀態

在 Windows 可使用 `powercfg /LIST`、`powercfg /GETACTIVESCHEME` 與 `powercfg /SETACTIVE` 切換計畫。切換後應量測實際延遲、節能與溫度，不應假設「高效能」一定是最速。

Linux 可從 `/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor`監看 governor；修改 governor 通常需要權限且不在本工具預設寫入範圍內。

## 3. 記憶體修剪

修剪只能減少可釋放或未使用的工作集，不會保證降低 RSS 或改善 CPU 效能。

- Windows：`SetProcessWorkingSetSizeEx` 提醒系統可縮減工作集。
- Linux：`malloc_trim(0)` 是 glibc 分配器介面，只能在目前 Python 程序呼叫；跨進程修剪不應視為可靠功能。
- `VmRSS` 是 Linux 狀態資料，可用於量測前後差異。

長期來說，修正記憶體保留、資料結構與可預期的生命週期比反覆修剪更有效。

## 4. 多執行緒與程序並行

Python 的執行緒適合等待型工作，CPU 密集工作可受 GIL 限制。程序並行可跨核心執行，但有序列化與啟動成本。

開始並行前先確認：

1. 工作可否拆成獨立任務。
2. 每個任務是否真正需要大量 CPU。
3. 任務比啟動與通訊成本更大嗎？
4. 在兩個以上核心數量下是否確實縮短完成時間。

## 5. 效能分析與演算法最佳化

先量測，再改碼：

- `cProfile` 找出熱門函式與累積時間。
- `tracemalloc` 找出 Python heap 峰值。
- 將前後變更放在相同資料、重複次數與環境中比較。
- 優先移除重複運算、改成適當資料結構、沿連續記憶體存取、減少配置與複製。

微基準測試會受 CPU 選速、頻率、溫度與背景負載影響。大量重複與中位數可減少雜訊，但不會取代實際工作負載量測。

## 6. 安全操作與風險控制

- Realtime 優先權預設封鎖：需 `--allow-realtime`、精確確認字串 `I_UNDERSTAND_THE_RISK`，以及環境變數 `CPU_TOOLKIT_ALLOW_REALTIME=I_UNDERSTAND_THE_RISK`；受保護系統程序一律拒絕。
- 優先權、親和性、遊戲模式與還原若指定其他 PID，需要 `--confirm-other-process`。
- 工作集修剪預設只允許目前程序。修剪其他 PID 需要 `--allow-trim-other --confirm-trim-other I_UNDERSTAND_THE_RISK`；系統關鍵 PID 另需 `--allow-critical`。
- 電源計畫預設不變更。切換或還原電源計畫需要 `--allow-power-change` 與 `--confirm-power-change I_UNDERSTAND_THE_RISK`。
- Windows 只支援低於 64 logical CPU 且不跨 processor group 的親和性設定；超過此限制會明確拒絕。
- strict ACL 是預設；狀態目錄、暫存檔與最終檔案的保護失敗時會停止寫入或載入。僅可透過明確的 `--allow-insecure-acl` 退出。
- restore 現在會驗證保存的 PID identity，若 PID 已由另一個程序重新使用，會拒絕修改。
- 所有 dry-run 不執行 mutation，僅顯示預計變更。

## 7. 常見命令與範例輸出

查看目前狀態：

```text
$ cpu-tools status
{
  "pid": 7034,
  "priority": "0",
  "affinity": [0, 1],
  "memory": {
    "vms": "26.5 MB",
    "rss": "18.8 MB"
  },
  "logical_cpu_count": 2
}
```

## 8. 完整遊戲前後流程

```text
$ cpu-tools game --pid 1234 --name lol --priority high --affinity 2-7 --dry-run
{
  "dry_run": true,
  "pid": 1234,
  "name": "lol",
  "change": {
    "priority": "high",
    "affinity": [2, 3, 4, 5, 6, 7],
    "power": "high performance"
  }
}

$ cpu-tools game --pid 1234 --name lol --priority high --affinity 2-7
$ cpu-tools restore --name lol
```

若設定失敗，`restore`會保留已命名的狀態，方便修正權限或程序狀態後重試。

## 常見問題

- **親和性設定後沒有變化**：程序可能已結束、沒有足夠權限，或核心被系統活動 CPU 集合排除。先執行 `cpu-tools status --pid <PID>`。
- **找不到電源計畫名稱**：執行 `cpu-tools power --list`，也可以直接使用輸出中的 GUID。
- **提示權限不足**：修改其他程序時請確認以系統管理員身分執行；若僅修改自身程序，通常不需管理員權限，但仍可能受安全軟體限制。

設定親和性：

```text
$ cpu-tools affinity 0,2-3
Windows 上可能輸出：[0, 2, 3]
超出範圍時會直接回報：
Error: CPU 8 is outside the logical CPU range 0-7
```

套用遊戲模式並還原：

```text
$ cpu-tools game --pid 1234
{
  "applied_priority": "high",
  "applied_power_plan": "GUID\\... (高效能)"
}

$ cpu-tools restore
{
  "restored_priority": "normal",
  "restored_affinity": [0, 1, 2, 3],
  "restored_power_plan": "GUID\\... (原始計畫)"
}
```

記憶體修剪報告包含釋放量與百分比：

```text
{
  "trim_requested": true,
  "memory": {
    "rss": {
      "before": "120.0 MB",
      "after": "105.0 MB",
      "released": "15.0 MB",
      "released_percent": 12.5
    }
  }
}
```
