using System;
using System.IO;
using System.Text;
using System.Diagnostics;

// Keep Unicode argv and the persisted root out of the console's OEM code page.
class WopCli {
    static int Main(string[] args) {
        try {
            string dir = AppDomain.CurrentDomain.BaseDirectory;
            string rel = File.ReadAllText(Path.Combine(dir, "wop-root.txt"), Encoding.UTF8).Trim();
            if (rel.Length == 0 || Path.IsPathRooted(rel)) throw new IOException("Invalid relative WOP directory");
            string root = Path.GetFullPath(Path.Combine(dir, rel));
            if (!File.Exists(Path.Combine(root, "data", "client-build.json"))) throw new IOException("Invalid WOP directory");
            StringBuilder command = new StringBuilder("-B -X utf8 \"").Append(Path.Combine(dir, "wop_patch.py")).Append('"');
            foreach (string value in args) {
                command.Append(" \"");
                int slashes = 0;
                foreach (char c in value) {
                    if (c == '\\') { slashes++; continue; }
                    command.Append('\\', c == '"' ? 2 * slashes + 1 : slashes).Append(c);
                    slashes = 0;
                }
                command.Append('\\', 2 * slashes).Append('"');
            }
            ProcessStartInfo info = new ProcessStartInfo(Path.Combine(root, "runtime", "python", "python.exe"), command.ToString());
            info.UseShellExecute = false;
            using (Process child = Process.Start(info)) { child.WaitForExit(); return child.ExitCode; }
        } catch (Exception ex) { Console.Error.WriteLine(ex.Message); return 2; }
    }
}
