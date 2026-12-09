using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static void Main()
    {
        var root = AppDomain.CurrentDomain.BaseDirectory;
        var python = Path.Combine(root, "runtime", "pythonw.exe");
        var script = Path.Combine(root, "app", "app.py");
        if (!File.Exists(python) || !File.Exists(script))
        {
            MessageBox.Show("请先解压整个 ZIP 文件，再从解压后的文件夹打开译文工作台。", "译文工作台");
            return;
        }

        try
        {
            var info = new ProcessStartInfo(python, "-E -s -B \"" + script + "\"");
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(root, "runtime", "tcl", "tcl8.6");
            info.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(root, "runtime", "tcl", "tk8.6");
            Process.Start(info);
        }
        catch (Exception error)
        {
            MessageBox.Show("启动失败：" + error.Message, "译文工作台");
        }
    }
}
