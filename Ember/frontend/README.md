# Reverie Dashboard (New Frontend)

现代 React + Vite + Tailwind 实现的暗色磨砂玻璃仪表盘，严格遵循指定设计规范。

## 设计规范（已完全实现）

- React 19 + TypeScript + Vite
- Tailwind CSS v3.4（稳定 PostCSS 集成）
- 背景 `#0f1117`，卡片 `#1a1d27`
- 主色：暖琥珀 `#f59e0b` + 柔紫 `#a78bfa`
- 卡片：`backdrop-blur(20px)` + 半透明白边框模拟磨砂玻璃
- 圆角 `12px`
- 柔和阴影 + 所有过渡 `200ms cubic-bezier(0.4, 0, 0.2, 1)`

## 快速开始（开发模式）

**前提**：`api.py` 运行在 `http://localhost:8080`（`python api.py`）。

```bash
cd frontend
npm install          # 仅第一次需要
npm run dev
```

打开 http://localhost:5173

Vite 代理已配置，所有 `/api/*`（含 `/api/auth/*`）请求转发到 `:8080`，无需处理 CORS。

首次访问会弹出密码设置/登录界面（对接 `/api/auth/status`、`/api/auth/setup`、`/api/auth/login`）。

## 生产构建（api.py 同域托管）

```bash
npm run build
cd .. && python api.py
```

浏览器访问 http://localhost:8080/ — 前后端同源，cookie 登录即可。

`VITE_API_BASE` 留空（见 `.env.example`）。

## 云端 / Capacitor Android

**云端**（Render 等）：`render.yaml` 会构建 frontend 并由 `uvicorn api:app` 托管；公网 URL 即 dashboard 地址。

**Android APK**（需 Android Studio + JDK 17）：

```bash
cd frontend
npm install
VITE_API_BASE=https://your-reverie-domain npm run build
npx cap add android          # 首次
npx cap sync
npx cap open android         # 或 npm run cap:android — Gradle 构建 APK
```

移动端通过 `Authorization: Bearer` 头认证（token 存于 `@capacitor/preferences`）。

### 真机预览操作说明

在已安装 Android SDK、JDK 17 与 `@capacitor/android` 的前提下，可用 **Capacitor Live Reload** 在真机上边改边看（无需每次 `npm run build`）。

**环境变量（Windows 示例，请按本机路径调整）**

```powershell
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"   # 或独立 JDK 17
$env:Path = "$env:ANDROID_HOME\platform-tools;$env:JAVA_HOME\bin;$env:Path"
adb devices   # 应列出已授权的设备 serial
```

**前提**

- 手机开启 **USB 调试**（开发者选项），用数据线连接 PC；`adb devices` 显示 `device`（非 `unauthorized`）。
- 电脑与手机在同一 **Wi‑Fi**；Capacitor 7 用 `-l --host <电脑局域网IP> --port 5173` 让 App 通过局域网访问 Vite（旧版 `--external` 已废弃）。
- **防火墙**：允许 Node/Vite（默认 `:5173`）与 `python api.py`（`:8080`）的入站；Windows 防火墙首次弹窗需点允许。
- 首次需已执行 `npx cap add android`（本仓库 `frontend/android/` 已生成）。

**三个终端（顺序启动）**

| 终端 | 目录 | 命令 | 作用 |
|------|------|------|------|
| 1 | 仓库根目录 | `python api.py` | 后端 API `:8080` |
| 2 | `frontend/` | `npm run dev -- --host` | Vite 开发服（`--host` 绑定 `0.0.0.0`，供手机访问） |
| 3 | `frontend/` | `npx cap run android -l --host <电脑局域网IP> --port 5173` | 编译安装 APK 并连到终端 2 做热更新 |

> **Capacitor 7 说明**：旧版 `-l --external` 已移除。真机与 PC 同 Wi‑Fi 时用 `--host` 填本机 IP（如 `192.168.1.10`）；若仅 USB 连接，可改用 `npx cap run android -l --forwardPorts 5173:5173`（adb reverse，无需填 IP）。

终端 3 会提示选择设备/模拟器；成功后改 `src/` 内 React 代码应数秒内反映到手机。

**热更新验证标记**

开发模式下导航栏品牌名旁会显示琥珀色 **`live`** 小字（`App.tsx` → `nav-brand`，仅 `import.meta.env.DEV` 为真时渲染）。修改该文案或任意页面内容，保存后应在真机即时刷新；生产构建不会出现此标记。

**本机验证记录（2026-06-14）**

- `ANDROID_HOME` / `JAVA_HOME` 未写入系统环境变量；SDK 位于 `%LOCALAPPDATA%\Android\Sdk`，`adb` 需用完整路径或先设置 `Path`。
- `adb devices`：无已连接设备（列表为空）。
- `npx cap add android`：已成功生成 `frontend/android/`。
- 未执行 `npx cap run android`（缺 JDK 路径 + 无真机/模拟器）。

## 已实现功能

- 完整密码认证流（首次设置 + 登录 + 退出）
- 实时加载 `/api/buckets` 并渲染记忆卡片
- 全局搜索 + 固定/最近筛选（纯前端过滤，响应极快）
- 加载骨架屏、Sonner 优雅 Toast、悬停/过渡微交互
- 所有核心视觉组件（glass-card、btn-amber、input-glass、tab 等）

## 待完成（欢迎继续）

- Breath 调试面板（`/api/breath-debug`）真机触控优化
- 导入审查流程批量操作 UX
- 下方「风格×页面检查表」中 ⚠️ 项需真机验收

## Package F · 风格×页面检查表（Mobile QA）

**用途**：在 ≤768px 宽度（或 Capacitor 真机）上，按 UI 风格与页面逐项验收。  
**图例**：✅ 代码审查通过（CSS/结构已就绪） · ⚠️ 需真机/模拟器确认 · ❌ 已知问题

**真机 blocker（本机 2026-06-14）**：无已连接 Android 设备；`JAVA_HOME` / `ANDROID_HOME` 未配置 → 暂无法跑 `npx cap run android`。浏览器响应式模式（DevTools ≤768px）可先做 ⚠️ 项预检。

**验收步骤**

1. `npm run dev` → DevTools 设宽度 375–768px，或按上文「真机预览」连手机。
2. 汉堡菜单切换 **风格 1–6**（≡ → 风格切换器）与 **Dawn/Dusk**（主题切换，风格 1 可见）。
3. 底部栏：首页 / 聊天 / 记忆墙 / 关系网络；汉堡：搜索 / 审核 / 配置。
4. 在记忆墙或搜索打开 **记忆详情** 抽屉。
5. 聊天页聚焦输入框，确认键盘不遮挡发送区（`useVisualViewportBottomInset`）。

### 主导航（6 风格 × 组件）

| Style | Page | Dawn/Dusk | Status | Notes |
|------:|------|-----------|:------:|-------|
| 1 | 底部栏 | Both | ✅ | Package C/D：`nav-bottom-tab` 下划线 active；safe-area 已接入 |
| 1 | 汉堡菜单 | Both | ✅ | `nav-menu-panel` 含搜索/审核/配置 + 语言/主题/风格 |
| 2 | 底部栏 | Both | ✅ | 极简细边框；accent 色 active |
| 2 | 汉堡菜单 | Both | ✅ | 同结构；`--border-thin` 风格 |
| 3 | 底部栏 | Both | ✅ | 毛玻璃 pill active；tab 圆角 margin |
| 3 | 汉堡菜单 | Both | ✅ | 透明顶栏 + 玻璃面板 |
| 4 | 底部栏 | Both | ✅ | Surreal pill tab；浅色 blur |
| 4 | 汉堡菜单 | Both | ✅ | 白底菜单面板 |
| 5 | 底部栏 | Both | ✅ | 暗色玻璃 + gradient CTA active |
| 5 | 汉堡菜单 | Both | ✅ | `--glass-sidebar` 面板 |
| 6 | 底部栏 | Both | ✅ | Neo-brutalist 橙 pill + 蓝阴影 |
| 6 | 汉堡菜单 | Both | ✅ | 奶油底 + 硬边框 |

### 主页面（6 风格 × 7 页）

| Style | Page | Dawn/Dusk | Status | Notes |
|------:|------|-----------|:------:|-------|
| 1 | 首页 | Both | ⚠️ | `home-stage` 居中 mascot；风格 1 有 overlay 图；真机视口高度待验 |
| 1 | 聊天 | Both | ⚠️ | 全屏 layout + 键盘 inset；真机软键盘必测 |
| 1 | 记忆墙 | Both | ✅ | `.page` + 单列 `memory-grid`；底栏留白由 `#root` padding |
| 1 | 搜索 | Both | ✅ | 搜索栏 wrap；结果卡片 stack |
| 1 | 关系网络 | Both | ⚠️ | canvas `touch-action: none`；legend 横滚；真机 pinch/拖拽待验 |
| 1 | 审核 | Both | ✅ | 标准 `.page` 滚动列表 |
| 1 | 配置 | Both | ✅ | `config-grid` 单列 @600px |
| 2 | 首页 | Both | ⚠️ | 极简浅色体系；hero 排版待验 |
| 2 | 聊天 | Both | ⚠️ | 同聊天 layout；风格 token 已 scope |
| 2 | 记忆墙 | Both | ✅ | 风格 2 卡片/筛选 CSS 已 scope |
| 2 | 搜索 | Both | ✅ | |
| 2 | 关系网络 | Both | ⚠️ | |
| 2 | 审核 | Both | ✅ | |
| 2 | 配置 | Both | ✅ | |
| 3 | 首页 | Both | ⚠️ | 玻璃 mesh 背景；粒子在风格 3 仍显示 |
| 3 | 聊天 | Both | ⚠️ | 透明 input area 样式 |
| 3 | 记忆墙 | Both | ✅ | |
| 3 | 搜索 | Both | ✅ | |
| 3 | 关系网络 | Both | ⚠️ | |
| 3 | 审核 | Both | ✅ | |
| 3 | 配置 | Both | ✅ | |
| 4 | 首页 | Both | ⚠️ | 超现实渐变 stage |
| 4 | 聊天 | Both | ⚠️ | |
| 4 | 记忆墙 | Both | ✅ | |
| 4 | 搜索 | Both | ✅ | |
| 4 | 关系网络 | Both | ⚠️ | |
| 4 | 审核 | Both | ✅ | |
| 4 | 配置 | Both | ✅ | |
| 5 | 首页 | Both | ⚠️ | 暗色 shell；1100px 下 shell 边距在 ≤768 已去除 |
| 5 | 聊天 | Both | ⚠️ | 玻璃 shell 与 mobile chrome 高度已对齐 |
| 5 | 记忆墙 | Both | ✅ | |
| 5 | 搜索 | Both | ✅ | |
| 5 | 关系网络 | Both | ⚠️ | |
| 5 | 审核 | Both | ✅ | |
| 5 | 配置 | Both | ✅ | |
| 6 | 首页 | Both | ⚠️ | 新 brutalist；粒子隐藏 |
| 6 | 聊天 | Both | ⚠️ | |
| 6 | 记忆墙 | Both | ✅ | |
| 6 | 搜索 | Both | ✅ | |
| 6 | 关系网络 | Both | ⚠️ | |
| 6 | 审核 | Both | ✅ | |
| 6 | 配置 | Both | ✅ | |

### 记忆详情抽屉（6 风格）

| Style | Page | Dawn/Dusk | Status | Notes |
|------:|------|-----------|:------:|-------|
| 1 | 记忆详情 | Both | ⚠️ | 底部 sheet（`panelSlideUp`）；safe-top/bottom padding |
| 2 | 记忆详情 | Both | ⚠️ | 风格 2 modal token |
| 3 | 记忆详情 | Both | ⚠️ | 玻璃 modal 圆角 |
| 4 | 记忆详情 | Both | ⚠️ | 浅色 modal  typography |
| 5 | 记忆详情 | Both | ⚠️ | 暗色 glass modal |
| 6 | 记忆详情 | Both | ⚠️ | brutalist border modal |

### Package F 代码审查摘要（2026-06-14）

| 项目 | 结果 |
|------|------|
| `viewport-fit=cover` + safe-area CSS vars | ✅ `index.html` + `:root` |
| JS/CSS 断点一致（768px） | ✅ `useIsMobile` + `@media (max-width:768px)` |
| 汉堡/底栏仅 mobile 渲染 | ✅ `App.tsx` `isMobile` 门控 |
| 风格 D 移动 nav 不与 C 冲突 | ✅ `[data-ui-style="N"]` scoped 在 Package D 块 |
| 聊天/网络满屏高度 | ✅ 已减 `--mobile-chrome-top/bottom` |
| 顶栏 notch 区 | ✅ `--mobile-chrome-top` 扩展 `nav-root--mobile` 高度 |
| 汉堡面板定位 | ✅ `top: var(--mobile-chrome-top)`（修复 safe-top 双计） |
| 桌面（>768px） | ✅ 无 `--mobile-chrome-*` 泄漏；底栏 `display:none` |

## 目录结构

```
frontend/
├── src/
│   ├── components/
│   │   └── AuthGate.tsx
│   ├── lib/
│   │   └── api.ts          # 所有后端调用封装
│   ├── App.tsx             # 主仪表盘 + 状态管理
│   └── index.css           # 完整设计系统 + Tailwind
├── tailwind.config.js
├── vite.config.ts          # 含开发代理
└── ...
```

---

**Phase X · 2026-05-29**  
Reverie 的新暗色玻璃时代正式开始。
