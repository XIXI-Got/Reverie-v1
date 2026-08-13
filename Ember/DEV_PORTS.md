# Ember 日常端口

## 启动 / 停止

| 操作 | 文件 |
|---|---|
| 启动 | 双击 `start.bat` → **仅 1 个 API(:1315 最小化) + 1 个 UI(:1314 本窗口)** |
| 停止 | 关 UI 窗口，再运行 `stop.bat`（或关任务栏最小化的 API） |

浏览器只开：**http://localhost:1314**

## 不要叠多个后端

若已经很卡，先运行 `stop.bat`，再重新 `start.bat`。  
不要同时再开父目录 `Reverie-v1/start.bat` / `start.ps1`（那会再拉一套旧端口服务）。

## 发版

- `cd frontend && npm run build`
- 端口届时再定；静态挂载：`set EMBER_SERVE_DIST=1`

## 样式历史备份（只读）

见显眼目录：`frontend-style-backup/`  
**历史版本，勿直接改；非回退不要覆盖 `frontend/` 最新代码。**
