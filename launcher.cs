// Ollama LAN Manager launcher: starts the panel server (hidden) and opens the UI.
// If the panel is already running, just opens the UI again.
using System;
using System.Diagnostics;
using System.Net;
using System.Threading;

class Launcher
{
    const string PanelUrl = "http://127.0.0.1:8787/";

    [STAThread]
    static void Main()
    {
        if (PanelUp()) { OpenPanel(); return; }

        string baseDir = AppDomain.CurrentDomain.BaseDirectory;
        ProcessStartInfo psi = new ProcessStartInfo();
        psi.FileName = System.IO.Path.Combine(baseDir, "runtime", "Scripts", "pythonw.exe");
        psi.Arguments = "\"" + System.IO.Path.Combine(baseDir, "app", "app.py") + "\"";
        psi.WorkingDirectory = System.IO.Path.Combine(baseDir, "app");
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        Process app = Process.Start(psi);

        bool up = false;
        for (int i = 0; i < 60; i++)
        {
            Thread.Sleep(500);
            if (app.HasExited) break;
            if (PanelUp()) { up = true; break; }
        }
        if (up) OpenPanel();
        else try { if (!app.HasExited) app.Kill(); } catch { }
    }

    static bool PanelUp()
    {
        try
        {
            WebClient c = new WebClient();
            c.Proxy = null;
            c.DownloadString(PanelUrl);
            return true;
        }
        catch { return false; }
    }

    static void OpenPanel()
    {
        try
        {
            Process.Start(new ProcessStartInfo { FileName = PanelUrl, UseShellExecute = true });
        }
        catch { }
    }
}
