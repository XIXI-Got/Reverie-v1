// ============================================================
// DSH Desktop Widget — 透明置顶桌面组件
// 把 DeepSeek Harness GUI (http://127.0.0.1:3080) 以
// 无边框 + 透明 + 置顶 + 可拖动的方式搬到桌面上。
//
// 功能：
//  - 窗口整体不透明度可调（滑块 / 右键菜单 / Ctrl+Shift+T）
//  - 左侧边栏可收起（左缘小三角），只留聊天框
// ============================================================
const { app, BrowserWindow, Menu, ipcMain, globalShortcut } = require('electron');
const path = require('path');
const fs = require('fs');

app.disableHardwareAcceleration(); // 透明窗口 + 部分 GPU 驱动合成异常，禁用硬件加速更稳

const GUI_URL = 'http://127.0.0.1:3080';
const DEFAULT_SIZE = { width: 1280, height: 800 };

let win = null;
let pinned = true;
let opacity = 0.8;      // 窗口整体不透明度 (0.15..1)
let sidebarOff = false; // 侧边栏是否收起
let topbarOff = false;   // 聊天区顶部标题栏是否收起

// ---------- 注入样式 ----------
// 地基：让 html/body/root 透明（避免画布白底导致"看起来全白"）
const FRAMEWORK_CSS = `
  html, body, #root { background: transparent !important; }
  body { background: transparent !important; }
`;

// 半透明玻璃：覆盖 DSH 设计变量（容器级半透明；若 GPU 不支持容器 alpha 则自然退化为纯透明）
const FROSTED_CSS = `
  body[data-ds-dark-theme] {
    --dsw-alias-bg-base: rgba(21,21,23,0.62) !important;
    --dsw-alias-bg-layer-1: rgba(27,27,28,0.45) !important;
    --dsw-alias-bg-layer-2: rgba(35,35,36,0.55) !important;
    --dsw-alias-bg-layer-3: rgba(44,44,46,0.60) !important;
    --dsw-specific-sidebar-fill: rgba(21,21,23,0.62) !important;
    --dsw-specific-sidebar-nav-item-active: rgba(44,44,46,0.55) !important;
    --dsw-specific-sidebar-nav-item-hover: rgba(44,44,46,0.40) !important;
    --dsw-alias-markdown-code-block: rgba(15,15,15,0.55) !important;
    --dsw-alias-markdown-code-block-banner: rgba(15,15,15,0.50) !important;
    --dsw-alias-markdown-inline-code: rgba(255,255,255,0.08) !important;
    --dsw-alias-bg-overlay: rgba(44,44,46,0.60) !important;
    --dsw-specific-input-major: rgba(35,35,36,0.55) !important;
    --dsw-specific-selector: rgba(35,35,36,0.55) !important;
  }
  body:not([data-ds-dark-theme]) {
    --dsw-alias-bg-base: rgba(249,250,251,0.62) !important;
    --dsw-alias-bg-layer-1: rgba(255,255,255,0.45) !important;
    --dsw-alias-bg-layer-2: rgba(255,255,255,0.55) !important;
    --dsw-alias-bg-layer-3: rgba(255,255,255,0.60) !important;
    --dsw-specific-sidebar-fill: rgba(249,250,251,0.62) !important;
    --dsw-alias-markdown-code-block: rgba(244,245,246,0.55) !important;
    --dsw-alias-markdown-code-block-banner: rgba(244,245,246,0.50) !important;
    --dsw-alias-markdown-inline-code: rgba(0,0,0,0.06) !important;
    --dsw-specific-input-major: rgba(255,255,255,0.55) !important;
    --dsw-specific-selector: rgba(255,255,255,0.55) !important;
  }
  body[data-ds-dark-theme] #root [class$="_card"] { background-color: rgba(35,35,36,0.55) !important; }
  body:not([data-ds-dark-theme]) #root [class$="_card"] { background-color: rgba(255,255,255,0.55) !important; }
`;

// ---------- 注入页面：工具栏 + 不透明度滑块 + 侧边栏小三角 ----------
const TOOLBAR_JS = `
(function () {
  if (document.getElementById('dsh-widget-bar')) return;

  function mkBtn(t, title, extra) {
    var b = document.createElement('button');
    b.textContent = t; b.title = title;
    b.style.cssText = 'border:none;background:transparent;color:rgba(255,255,255,0.85);width:24px;height:24px;border-radius:7px;cursor:pointer;font-size:13px;line-height:24px;text-align:center;' + (extra || '');
    b.onmouseenter = function(){ b.style.background='rgba(255,255,255,0.14)'; };
    b.onmouseleave = function(){ b.style.background='transparent'; };
    return b;
  }

  // ---- 右上角工具栏 ----
  var bar = document.createElement('div');
  bar.id = 'dsh-widget-bar';
  bar.style.cssText = [
    'position:fixed','top:10px','right:10px','z-index:2147483647',
    'display:flex','align-items:center','gap:2px',
    'padding:3px 5px','border-radius:10px',
    'background:rgba(18,20,24,0.55)','backdrop-filter:blur(8px)','-webkit-backdrop-filter:blur(8px)',
    'box-shadow:0 1px 8px rgba(0,0,0,0.3)',
    'user-select:none','font-family:system-ui,sans-serif'
  ].join(';') + ';';

  var grip = document.createElement('div');
  grip.title = '拖动窗口';
  grip.style.cssText = '-webkit-app-region:drag;width:38px;height:24px;display:flex;align-items:center;justify-content:center;gap:3px;cursor:grab;';
  for (var i = 0; i < 3; i++) {
    var d = document.createElement('span');
    d.style.cssText = 'width:3px;height:3px;border-radius:50%;background:rgba(255,255,255,0.75);';
    grip.appendChild(d);
  }

  var pinBtn = mkBtn('\u25CE', '切换置顶 (Ctrl+Shift+P)', '');
  pinBtn.onclick = function(){ window.dshWidget.togglePin(); };

  var opacityBtn = mkBtn('\u25D0', '调整不透明度', '');
  var minBtn = mkBtn('\u2013', '最小化', '');
  minBtn.onclick = function(){ window.dshWidget.minimize(); };
  var closeBtn = mkBtn('\u00D7', '关闭组件', 'color:rgba(255,130,130,0.95)');
  closeBtn.onclick = function(){ window.dshWidget.close(); };

  bar.appendChild(grip);
  bar.appendChild(pinBtn);
  bar.appendChild(opacityBtn);
  bar.appendChild(minBtn);
  bar.appendChild(closeBtn);
  document.body.appendChild(bar);

  // ---- 不透明度滑块弹层 ----
  var pop = document.createElement('div');
  pop.id = 'dsh-widget-opacity-pop';
  pop.style.cssText = 'position:fixed;top:44px;right:10px;z-index:2147483646;display:none;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;background:rgba(18,20,24,0.85);box-shadow:0 2px 12px rgba(0,0,0,0.35);font:12px/16px system-ui,sans-serif;color:rgba(255,255,255,0.9);user-select:none;';
  pop.innerHTML = '<span>透明度</span><input id="dsh-widget-opacity-range" type="range" min="15" max="100" step="5" value="80" style="width:110px;accent-color:#3964fe;cursor:pointer;"><span id="dsh-widget-opacity-pct" style="min-width:34px;text-align:right;">80%</span>';
  document.body.appendChild(pop);

  var range = pop.querySelector('#dsh-widget-opacity-range');
  var pct = pop.querySelector('#dsh-widget-opacity-pct');
  var lastSend = 0;
  range.addEventListener('input', function(){
    pct.textContent = range.value + '%';
    var now = Date.now();
    if (now - lastSend > 80) { lastSend = now; window.dshWidget.setOpacity(parseInt(range.value, 10) / 100); }
  });
  range.addEventListener('change', function(){ window.dshWidget.setOpacity(parseInt(range.value, 10) / 100); });
  opacityBtn.onclick = function(){
    window.dshWidget.getState().then(function(s){
      if (s && typeof s.opacity === 'number') { var v = Math.round(s.opacity * 100); range.value = v; pct.textContent = v + '%'; }
    });
    pop.style.display = (pop.style.display === 'flex') ? 'none' : 'flex';
  };

  // ---- 左侧边栏小三角 ----
  var sbBtn = document.createElement('button');
  sbBtn.id = 'dsh-widget-sidebar-toggle';
  sbBtn.textContent = '\u25C0';
  sbBtn.title = '收起/展开侧边栏';
  sbBtn.style.cssText = [
    'position:fixed','left:0','top:50%','transform:translateY(-50%)','z-index:2147483646',
    'width:18px','height:60px','padding:0','border:none','border-radius:0 8px 8px 0',
    'background:rgba(18,20,24,0.45)','color:rgba(255,255,255,0.9)','cursor:pointer',
    'font-size:10px','line-height:60px','text-align:center','-webkit-app-region:no-drag',
    'box-shadow:1px 0 6px rgba(0,0,0,0.2)','transition:background .15s'
  ].join(';') + ';';
  sbBtn.onmouseenter = function(){ sbBtn.style.background = 'rgba(18,20,24,0.7)'; };
  sbBtn.onmouseleave = function(){ sbBtn.style.background = 'rgba(18,20,24,0.45)'; };
  sbBtn.onclick = function(){
    window.dshWidget.toggleSidebar().then(function(off){ sbBtn.textContent = off ? '\u25B6' : '\u25C0'; });
  };
  document.body.appendChild(sbBtn);

  // ---- 聊天区顶部标题栏收起小三角 ----
  var tbBtn = document.createElement('button');
  tbBtn.id = 'dsh-widget-topbar-toggle';
  tbBtn.textContent = '\u25B2';
  tbBtn.title = '收起/展开顶部标题栏';
  tbBtn.style.cssText = [
    'position:fixed','top:10px','left:292px','z-index:2147483646',
    'width:20px','height:20px','padding:0','border:none','border-radius:6px',
    'background:rgba(18,20,24,0.45)','color:rgba(255,255,255,0.9)','cursor:pointer',
    'font-size:9px','line-height:20px','text-align:center','-webkit-app-region:no-drag',
    'transition:background .15s'
  ].join(';') + ';';
  tbBtn.onmouseenter = function(){ tbBtn.style.background = 'rgba(18,20,24,0.7)'; };
  tbBtn.onmouseleave = function(){ tbBtn.style.background = 'rgba(18,20,24,0.45)'; };
  tbBtn.onclick = function(){
    window.dshWidget.toggleTopbar().then(function(off){ tbBtn.textContent = off ? '\u25BC' : '\u25B2'; });
  };
  document.body.appendChild(tbBtn);

  // ---- 初始状态同步 ----
  window.dshWidget.getState().then(function(s){
    if (!s) return;
    if (typeof s.opacity === 'number') { var v = Math.round(s.opacity * 100); range.value = v; pct.textContent = v + '%'; }
    sbBtn.textContent = s.sidebarOff ? '\u25B6' : '\u25C0';
    if (tbBtn) tbBtn.textContent = s.topbarOff ? '\u25BC' : '\u25B2';
  });
})();
`;

// ---------- GUI 未启动时的兜底页 ----------
const FALLBACK_HTML = `<!doctype html><html><head><meta charset="utf-8"><style>
html,body{height:100%;margin:0;background:rgba(21,21,23,0.86);color:#e8eaed;font-family:system-ui,sans-serif;display:grid;place-items:center}
.wrap{text-align:center;padding:24px}h1{font-size:16px;margin:0 0 8px}p{font-size:13px;color:#9aa0a6;margin:0 0 20px}
button{background:#3964fe;border:none;color:#fff;border-radius:8px;padding:8px 18px;font-size:13px;cursor:pointer}
</style></head><body><div class="wrap"><h1>DeepSeek Harness 服务未启动</h1><p>无法连接 http://127.0.0.1:3080 ，每 5 秒自动重试。</p><button onclick="window.dshWidget.retry()">立即重试</button></div>
<script>setInterval(function(){window.dshWidget.retry()},5000);</script></body></html>`;

// ---------- 状态持久化 ----------
function stateFile() { return path.join(app.getPath('userData'), 'widget-state.json'); }
function loadState() {
  try {
    const s = JSON.parse(fs.readFileSync(stateFile(), 'utf8'));
    if (typeof s.opacity === 'number') opacity = Math.max(0.15, Math.min(1, s.opacity));
    if (typeof s.sidebarOff === 'boolean') sidebarOff = s.sidebarOff;
    if (typeof s.topbarOff === 'boolean') topbarOff = s.topbarOff;
    if (typeof s.pinned === 'boolean') pinned = s.pinned;
    return s;
  } catch { return {}; }
}
function saveState() {
  try {
    fs.writeFileSync(stateFile(), JSON.stringify({ ...win.getBounds(), opacity, sidebarOff, pinned }));
  } catch {}
}

// ---------- CSS 注入 ----------
const cssKeys = { frame: null, mode: null };
async function applyCss() {
  const wc = win.webContents;
  if (cssKeys.frame) { try { await wc.removeInsertedCSS(cssKeys.frame); } catch {} }
  if (cssKeys.mode) { try { await wc.removeInsertedCSS(cssKeys.mode); } catch {} }
  cssKeys.frame = await wc.insertCSS(FRAMEWORK_CSS);
  cssKeys.mode = await wc.insertCSS(FROSTED_CSS);
}

// 侧边栏收起/展开（内联样式，最稳）
async function applySidebarClass() {
  const js = `(function(){
    var on = ${sidebarOff};
    var sb = document.querySelector('.pI_x6G_sidebarCol');
    var hd = document.querySelector('.pI_x6G_handle');
    var ct = document.querySelector('.pI_x6G_centerCol');
    var dt = document.querySelector('.pI_x6G_detailsCol');
    if (sb) sb.style.display = on ? 'none' : '';
    if (hd) hd.style.display = on ? 'none' : '';
    if (ct) ct.style.gridColumn = on ? '1 / -1' : '';
    if (dt) dt.style.display = on ? 'none' : '';
  })()`;
  try { await win.webContents.executeJavaScript(js); } catch {}
}

// 聊天区顶部标题栏收起/展开
async function applyTopbarClass() {
  const js = `(function(){
    var on = ${topbarOff};
    var h = document.querySelector('header.wSkVaW_header');
    if (h) h.style.display = on ? 'none' : '';
  })()`;
  try { await win.webContents.executeJavaScript(js); } catch {}
}

async function toggleTopbar() {
  topbarOff = !topbarOff;
  await applyTopbarClass();
  saveState();
  return topbarOff;
}

async function togglePin() {
  pinned = !pinned;
  win.setAlwaysOnTop(pinned, 'screen-saver');
  saveState();
  return pinned;
}
async function toggleSidebar() {
  sidebarOff = !sidebarOff;
  await applySidebarClass();
  saveState();
  return sidebarOff;
}
function setOpacityValue(v) {
  opacity = Math.max(0.15, Math.min(1, Number(v) || 1));
  if (win) win.setOpacity(opacity);
  saveState();
  return opacity;
}

// ---------- 窗口 ----------
function createWindow() {
  const saved = loadState();
  const bounds = {
    width: saved.width || DEFAULT_SIZE.width,
    height: saved.height || DEFAULT_SIZE.height,
    ...(saved.x !== undefined ? { x: saved.x, y: saved.y } : {}),
  };

  win = new BrowserWindow({
    ...bounds,
    minWidth: 480,
    minHeight: 320,
    transparent: true,
    frame: false,
    hasShadow: false,
    maximizable: false,
    backgroundColor: '#00000000',
    alwaysOnTop: pinned,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  win.setOpacity(opacity);
  win.setAlwaysOnTop(true, 'screen-saver');
  win.loadURL(GUI_URL);

  win.webContents.on('did-finish-load', async () => {
    await applyCss();
    win.webContents.executeJavaScript(TOOLBAR_JS);
    await applySidebarClass(); // 恢复上次的收起状态
    await applyTopbarClass();   // 恢复上次的顶栏收起状态
  });

  win.webContents.on('did-fail-load', (_e, _code, _desc, url, isMainFrame) => {
    if (!isMainFrame || url !== GUI_URL) return;
    win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(FALLBACK_HTML));
  });

  win.webContents.on('context-menu', (_e, params) => {
    const menu = Menu.buildFromTemplate([
      { role: 'cut', enabled: params.editFlags.canCut },
      { role: 'copy', enabled: params.editFlags.canCopy },
      { role: 'paste', enabled: params.editFlags.canPaste },
      { role: 'selectAll' },
      { type: 'separator' },
      { label: '置顶显示', type: 'checkbox', checked: pinned, click: () => togglePin() },
      { label: '收起侧边栏', type: 'checkbox', checked: sidebarOff, click: () => toggleSidebar() },
      { label: '收起顶部栏', type: 'checkbox', checked: topbarOff, click: () => toggleTopbar() },
      { label: '不透明度', submenu: [
        { label: '15%', type: 'radio', checked: Math.abs(opacity - 0.15) < 0.01, click: () => setOpacityValue(0.15) },
        { label: '35%', type: 'radio', checked: Math.abs(opacity - 0.35) < 0.01, click: () => setOpacityValue(0.35) },
        { label: '55%', type: 'radio', checked: Math.abs(opacity - 0.55) < 0.01, click: () => setOpacityValue(0.55) },
        { label: '75%', type: 'radio', checked: Math.abs(opacity - 0.75) < 0.01, click: () => setOpacityValue(0.75) },
        { label: '100%', type: 'radio', checked: Math.abs(opacity - 1) < 0.01, click: () => setOpacityValue(1) },
      ]},
      { type: 'separator' },
      { label: '重新加载', click: () => win.reload() },
      { label: '开发者工具', click: () => win.webContents.openDevTools({ mode: 'detach' }) },
      { type: 'separator' },
      { label: '退出组件', click: () => app.quit() },
    ]);
    menu.popup({ window: win });
  });

  let saveTimer = null;
  const scheduleSave = () => { clearTimeout(saveTimer); saveTimer = setTimeout(saveState, 500); };
  win.on('resize', scheduleSave);
  win.on('move', scheduleSave);
  win.on('closed', () => { win = null; });
}

// ---------- IPC ----------
ipcMain.on('widget:minimize', () => win && win.minimize());
ipcMain.on('widget:close', () => app.quit());
ipcMain.on('widget:retry', () => { if (win) win.loadURL(GUI_URL); });
ipcMain.on('widget:set-opacity', (_e, v) => setOpacityValue(v));
ipcMain.handle('widget:toggle-pin', () => togglePin());
ipcMain.handle('widget:toggle-sidebar', () => toggleSidebar());
ipcMain.handle('widget:toggle-topbar', () => toggleTopbar());
ipcMain.handle('widget:get-state', () => ({ pinned, opacity, sidebarOff, topbarOff }));

// ---------- 单实例 + 快捷键 ----------
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
  });
  app.whenReady().then(() => {
    createWindow();
    globalShortcut.register('CommandOrControl+Shift+P', () => togglePin());
    // Ctrl+Shift+T：在 100% 与 50% 之间切换整体不透明度
    globalShortcut.register('CommandOrControl+Shift+T', () => {
      setOpacityValue(opacity > 0.75 ? 0.5 : 1);
    });
  });
  app.on('window-all-closed', () => app.quit());
}