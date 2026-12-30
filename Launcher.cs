using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Sona")]
[assembly: AssemblyProduct("Sona")]
[assembly: AssemblyDescription("Sona")]
[assembly: AssemblyVersion("0.3.1.0")]
[assembly: AssemblyFileVersion("0.3.1.0")]

static class SonaDeskLauncher
{
    static string FindPythonW()
    {
        string env = Environment.GetEnvironmentVariable("SONADESK_PYTHONW");
        if (!string.IsNullOrWhiteSpace(env) && File.Exists(env))
            return env;

        string pathVar = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (string rawDir in pathVar.Split(';'))
        {
            string dir = rawDir.Trim().Trim('"');
            if (string.IsNullOrEmpty(dir)) continue;
            try
            {
                string cand = Path.Combine(dir, "pythonw.exe");
                if (File.Exists(cand)) return cand;
            }
            catch { }
        }

        string[] fallbacks = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "pyw.exe"),
        };
        foreach (string f in fallbacks)
        {
            if (File.Exists(f)) return f;
        }
        return null;
    }

    static string FindAppPy(string baseDir)
    {
        string[] candidates = new[]
        {
            Path.Combine(baseDir, "ui", "app.py"),
            Path.Combine(baseDir, "app.py"),
            Path.Combine(baseDir, "runtime", "app.py"),
        };
        foreach (string c in candidates)
        {
            if (File.Exists(c)) return c;
        }
        return null;
    }

    [STAThread]
    static int Main(string[] args)
    {
        string baseDir = AppDomain.CurrentDomain.BaseDirectory;
        string appPy = FindAppPy(baseDir);
        if (appPy == null)
        {
            MessageBox.Show(
                "未找到 Sona 主程序 ui\\app.py。\n当前目录：" + baseDir,
                "Sona",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        string embedded = Path.Combine(baseDir, "runtime", "python", "pythonw.exe");
        string pythonw = File.Exists(embedded) ? embedded : FindPythonW();
        if (pythonw == null)
        {
            MessageBox.Show(
                "未找到 pythonw.exe，请重新安装 Sona，或将 SONADESK_PYTHONW 指向 Python 3.11 及以上版本的 pythonw.exe。",
                "Sona",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        string extra = args.Length > 0 ? " " + string.Join(" ", args) : "";
        var psi = new ProcessStartInfo
        {
            FileName = pythonw,
            Arguments = (pythonw == embedded ? "-I " : "") + "-B -X utf8 \"" + appPy + "\"" + extra,
            WorkingDirectory = Path.GetDirectoryName(appPy),
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        try
        {
            if (pythonw == embedded)
                psi.EnvironmentVariables["SONADESK_RUNTIME"] = Path.Combine(baseDir, "runtime");
            Process.Start(psi);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "启动 Sona 失败：\n" + ex.Message,
                "Sona",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }
    }
}
