// preload：把最小化的控制面暴露给页面
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('dshWidget', {
  minimize: () => ipcRenderer.send('widget:minimize'),
  close: () => ipcRenderer.send('widget:close'),
  retry: () => ipcRenderer.send('widget:retry'),
  setOpacity: (v) => ipcRenderer.send('widget:set-opacity', v),
  togglePin: () => ipcRenderer.invoke('widget:toggle-pin'),
  toggleSidebar: () => ipcRenderer.invoke('widget:toggle-sidebar'),
  toggleTopbar: () => ipcRenderer.invoke('widget:toggle-topbar'),
  getState: () => ipcRenderer.invoke('widget:get-state'),
});