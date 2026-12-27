const { app, BrowserWindow } = require("electron");
const path = require("path");

app.commandLine.appendSwitch("remote-debugging-port", "9333");
app.commandLine.appendSwitch("disable-background-timer-throttling");
app.commandLine.appendSwitch("disable-renderer-backgrounding");
app.commandLine.appendSwitch("disable-backgrounding-occluded-windows");

app.setPath("userData", path.resolve(__dirname, "..", "dist", "crd-electron-profile"));

const CHROME_USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36";

app.whenReady().then(() => {
  const win = new BrowserWindow({
    width: 1280,
    height: 900,
    show: true,
    backgroundColor: "#131314",
    webPreferences: {
      backgroundThrottling: false,
      contextIsolation: true,
    },
  });

  win.webContents.setUserAgent(CHROME_USER_AGENT);
  win.loadURL("https://gemini.google.com/app");
});

app.on("window-all-closed", () => {
  app.quit();
});
