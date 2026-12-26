const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("electronAPI", {
  isElectron: true,
  getAppInfo: () => ipcRenderer.invoke("app:get-info"),
  selectVideoFile: () => ipcRenderer.invoke("dialog:select-video"),
  openExternal: (url) => ipcRenderer.invoke("shell:open-external", url),
});
