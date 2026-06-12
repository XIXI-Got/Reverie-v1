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

**前提**：后端 Reverie 服务必须已经运行在 `http://localhost:8000`（默认端口）。

```bash
cd frontend
npm install          # 仅第一次需要
npm run dev
```

打开 http://localhost:5173

Vite 代理已配置，所有 `/api/*`、`/auth/*` 请求会自动转发到后端，无需处理 CORS。

首次访问会弹出优雅的密码设置/登录界面（完全对接后端 `/auth/status`、`/auth/setup`、`/auth/login`）。

## 生产构建

```bash
npm run build
```

产物位于 `dist/`，可由后端静态托管（未来将更新 `server.py` 的 `/dashboard` 路由以直接服务新前端）。

## 已实现功能

- 完整密码认证流（首次设置 + 登录 + 退出）
- 实时加载 `/api/buckets` 并渲染记忆卡片
- 全局搜索 + 固定/最近筛选（纯前端过滤，响应极快）
- 加载骨架屏、Sonner 优雅 Toast、悬停/过渡微交互
- 所有核心视觉组件（glass-card、btn-amber、input-glass、tab 等）

## 待完成（欢迎继续）

- 记忆详情 Modal（点击卡片调用 `/api/bucket/{id}`）
- 关系网络可视化（`/api/network`）
- Breath 调试面板（`/api/breath-debug`）
- 配置热更新界面
- 导入审查流程
- 移动端响应式完善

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
