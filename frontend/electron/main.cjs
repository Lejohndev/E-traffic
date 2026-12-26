const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const { spawn, execSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");

const PREFERRED_PORT = 8000;
const HEALTH_TIMEOUT_MS = 60000;
const HEALTH_POLL_MS = 400;

let mainWindow = null;
let splashWindow = null;
let backendProcess = null;
let activePort = PREFERRED_PORT;
let activeCoreDir = null;
let isQuitting = false;
let backendStderrTail = [];

// Đảm bảo chỉ chạy 1 phiên bản ứng dụng (tránh mở 2 Backend AI chiếm GPU)
const gotTheLock = app.requestSingleInstanceLock();
if (!gotTheLock) {
  app.quit();
}

function getConfigPath() {
  return path.join(app.getPath("userData"), "etraffic-config.json");
}

function loadSavedConfig() {
  try {
    const raw = fs.readFileSync(getConfigPath(), "utf-8");
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

function saveConfig(patch) {
  try {
    const current = loadSavedConfig();
    const next = { ...current, ...patch };
    fs.mkdirSync(path.dirname(getConfigPath()), { recursive: true });
    fs.writeFileSync(getConfigPath(), JSON.stringify(next, null, 2), "utf-8");
  } catch {
    // ignore config write errors
  }
}

function isValidCoreDir(dir) {
  if (!dir) return false;
  return fs.existsSync(path.join(dir, "backend", "main_api.py"));
}

function findCoreDirSync() {
  // 1. Biến môi trường
  if (isValidCoreDir(process.env.ETRAFFIC_CORE_DIR)) {
    return path.resolve(process.env.ETRAFFIC_CORE_DIR);
  }

  // 2. Khi chạy dev (`electron .` từ thư mục frontend/)
  if (!app.isPackaged) {
    const devCore = path.resolve(app.getAppPath(), "..");
    if (isValidCoreDir(devCore)) return devCore;
  }

  // 3. Dò ngược từ vị trí file .exe (hỗ trợ chạy trong frontend/release/win-unpacked/)
  let probe = app.isPackaged ? path.dirname(process.execPath) : process.cwd();
  for (let i = 0; i < 6; i++) {
    if (isValidCoreDir(probe)) return probe;
    const parent = path.dirname(probe);
    if (parent === probe) break;
    probe = parent;
  }

  // 4. Đường dẫn đã lưu trước đó trong userData
  const saved = loadSavedConfig();
  if (isValidCoreDir(saved.coreDir)) {
    return saved.coreDir;
  }

  return null;
}

async function resolveCoreDir() {
  const found = findCoreDirSync();
  if (found) return found;

  const result = await dialog.showOpenDialog({
    title: "Chọn thư mục gốc dự án Core (chứa backend/main_api.py)",
    properties: ["openDirectory"],
  });

  if (result.canceled || !result.filePaths.length) {
    return null;
  }

  const chosen = result.filePaths[0];
  if (!isValidCoreDir(chosen)) {
    dialog.showErrorBox(
      "Thư mục không hợp lệ",
      `Không tìm thấy tệp backend/main_api.py trong:\n${chosen}`
    );
    return null;
  }

  saveConfig({ coreDir: chosen });
  return chosen;
}

function resolveFrontendDist(coreDir) {
  if (app.isPackaged) {
    const bundledDist = path.join(process.resourcesPath, "frontend-dist");
    if (fs.existsSync(path.join(bundledDist, "index.html"))) {
      return bundledDist;
    }
  }
  return path.join(coreDir, "frontend", "dist");
}

function resolvePythonCommand(coreDir) {
  if (process.env.ETRAFFIC_PYTHON && fs.existsSync(process.env.ETRAFFIC_PYTHON)) {
    return process.env.ETRAFFIC_PYTHON;
  }

  const saved = loadSavedConfig();
  if (saved.pythonPath && fs.existsSync(saved.pythonPath)) {
    return saved.pythonPath;
  }

  // Ưu tiên virtualenv cục bộ nếu dự án có
  const venvCandidates = [
    path.join(coreDir, ".venv", "Scripts", "python.exe"),
    path.join(coreDir, "venv", "Scripts", "python.exe"),
    path.join(coreDir, ".venv", "bin", "python"),
    path.join(coreDir, "venv", "bin", "python"),
  ];
  for (const candidate of venvCandidates) {
    if (fs.existsSync(candidate)) return candidate;
  }

  return process.platform === "win32" ? "python" : "python3";
}

function checkPortFree(port) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.on("error", () => resolve(false));
    server.listen(port, "127.0.0.1", () => {
      server.close(() => resolve(true));
    });
  });
}

async function pickAvailablePort() {
  if (await checkPortFree(PREFERRED_PORT)) {
    return PREFERRED_PORT;
  }
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      const port = typeof addr === "object" && addr ? addr.port : PREFERRED_PORT;
      server.close(() => resolve(port));
    });
  });
}

function checkBackendHealth(port) {
  return new Promise((resolve) => {
    const req = http.get(
      {
        hostname: "127.0.0.1",
        port,
        path: "/api/health",
        timeout: 1500,
      },
      (res) => {
        res.resume();
        resolve(res.statusCode === 200);
      }
    );
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

function updateSplashStatus(text, errorText = null) {
  if (!splashWindow || splashWindow.isDestroyed()) return;
  const safeText = JSON.stringify(text);
  const safeErr = JSON.stringify(errorText);
  splashWindow.webContents
    .executeJavaScript(
      `
      (function() {
        const st = document.getElementById("status");
        if (st) st.textContent = ${safeText};
        const err = document.getElementById("error-box");
        const sp = document.getElementById("spinner");
        if (${safeErr}) {
          if (err) { err.style.display = "block"; err.textContent = ${safeErr}; }
          if (sp) sp.style.display = "none";
        }
      })();
      `
    )
    .catch(() => {});
}

function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 480,
    height: 300,
    resizable: false,
    frame: false,
    center: true,
    backgroundColor: "#09090b",
    show: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  splashWindow.loadFile(path.join(__dirname, "splash.html"));
}

function startBackend(coreDir, frontendDist, port) {
  const pythonCmd = resolvePythonCommand(coreDir);
  backendStderrTail = [];

  const env = {
    ...process.env,
    PYTHONUNBUFFERED: "1",
    PYTHONIOENCODING: "utf-8",
    ETRAFFIC_FRONTEND_DIST: frontendDist,
  };

  const args = [
    "-m",
    "uvicorn",
    "backend.main_api:app",
    "--host",
    "127.0.0.1",
    "--port",
    String(port),
  ];

  backendProcess = spawn(pythonCmd, args, {
    cwd: coreDir,
    env,
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });

  backendProcess.stdout.on("data", (chunk) => {
    process.stdout.write(`[backend] ${chunk}`);
  });

  backendProcess.stderr.on("data", (chunk) => {
    const text = chunk.toString("utf-8");
    process.stderr.write(`[backend] ${text}`);
    backendStderrTail.push(text);
    if (backendStderrTail.length > 30) {
      backendStderrTail.shift();
    }
  });

  backendProcess.on("exit", (code) => {
    backendProcess = null;
    if (!isQuitting && code !== 0 && code !== null) {
      const logTail = backendStderrTail.join("").slice(-800);
      updateSplashStatus(`Backend dừng đột ngột (mã lỗi ${code})`, logTail || "Không có chi tiết log.");
    }
  });

  backendProcess.on("error", (err) => {
    backendProcess = null;
    updateSplashStatus("Không thể khởi chạy Python", err.message);
  });
}

function stopBackend() {
  if (!backendProcess || !backendProcess.pid) return;
  const pid = backendProcess.pid;
  backendProcess = null;

  try {
    if (process.platform === "win32") {
      // Kill toàn bộ cây tiến trình trên Windows để không sót uvicorn/worker
      execSync(`taskkill /pid ${pid} /T /F`, { stdio: "ignore", windowsHide: true });
    } else {
      process.kill(-pid, "SIGTERM");
    }
  } catch {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      // already exited
    }
  }
}

async function waitForBackendReady(port, timeoutMs) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (!backendProcess) {
      return false;
    }
    if (await checkBackendHealth(port)) {
      return true;
    }
    await new Promise((r) => setTimeout(r, HEALTH_POLL_MS));
  }
  return false;
}

function createMainWindow(port, frontendDist) {
  const iconCandidate = path.join(frontendDist, "logo.png");
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1120,
    minHeight: 700,
    title: "e-Traffic AI — Hệ thống Giám sát Giao thông Thông minh",
    backgroundColor: "#09090b",
    autoHideMenuBar: true,
    icon: fs.existsSync(iconCandidate) ? iconCandidate : undefined,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.loadURL(`http://127.0.0.1:${port}/`);

  mainWindow.once("ready-to-show", () => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    mainWindow.maximize();
    mainWindow.show();
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://") || url.startsWith("https://")) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

// IPC handlers
ipcMain.handle("app:get-info", () => ({
  port: activePort,
  coreDir: activeCoreDir,
  isPackaged: app.isPackaged,
  version: app.getVersion(),
}));

ipcMain.handle("dialog:select-video", async () => {
  const res = await dialog.showOpenDialog(mainWindow || undefined, {
    title: "Chọn tệp video giao thông",
    properties: ["openFile"],
    filters: [{ name: "Video Files", extensions: ["mp4", "avi", "mkv", "mov", "webm"] }],
  });
  return res.canceled ? null : res.filePaths[0];
});

ipcMain.handle("shell:open-external", (_event, url) => {
  if (typeof url === "string" && (url.startsWith("http://") || url.startsWith("https://"))) {
    return shell.openExternal(url);
  }
  return null;
});

app.on("second-instance", () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

app.whenReady().then(async () => {
  createSplashWindow();

  updateSplashStatus("Đang định vị thư mục Backend AI...");
  const coreDir = await resolveCoreDir();
  if (!coreDir) {
    app.quit();
    return;
  }
  activeCoreDir = coreDir;

  const frontendDist = resolveFrontendDist(coreDir);
  if (!fs.existsSync(path.join(frontendDist, "index.html"))) {
    dialog.showErrorBox(
      "Thiếu bản build Frontend",
      `Không tìm thấy index.html trong:\n${frontendDist}\n\nHãy chạy "npm run build" trong thư mục frontend.`
    );
    app.quit();
    return;
  }

  activePort = await pickAvailablePort();
  updateSplashStatus(`Đang khởi động FastAPI trên cổng ${activePort}...`);
  startBackend(coreDir, frontendDist, activePort);

  const ready = await waitForBackendReady(activePort, HEALTH_TIMEOUT_MS);
  if (!ready) {
    const logTail = backendStderrTail.join("").slice(-1000);
    dialog.showErrorBox(
      "Không thể khởi động Backend AI",
      `FastAPI không phản hồi tại http://127.0.0.1:${activePort}/api/health.\n\nChi tiết log:\n${
        logTail || "Kiểm tra lại Python và các thư viện trong requirements.txt."
      }`
    );
    stopBackend();
    app.quit();
    return;
  }

  updateSplashStatus("Kết nối thành công! Đang mở giao diện...");
  createMainWindow(activePort, frontendDist);
});

app.on("before-quit", () => {
  isQuitting = true;
  stopBackend();
});

app.on("window-all-closed", () => {
  isQuitting = true;
  stopBackend();
  app.quit();
});
