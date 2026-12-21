using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace WopPatchGui
{
    internal static class Program
    {
        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if (args.Length > 0 && args[0] == "--smoke-gui")
            {
                using (MainForm form = new MainForm())
                {
                    IntPtr handle = form.Handle;
                    File.WriteAllText(
                        Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "gui-smoke.txt"),
                        "ok handle=0x" + handle.ToInt64().ToString("x")
                        + " size=" + form.ClientSize.Width + "x" + form.ClientSize.Height + form.SmokeStatus(),
                        new UTF8Encoding(false));
                }
                return;
            }
            Application.Run(new MainForm());
        }
    }

    internal sealed class MainForm : Form
    {
        private readonly string _toolDir;
        private string _projectRoot;
        private string _profileKind;
        private string _baseAcesPath;

        private TextBox _projectBox;
        private TextBox _baseBox;
        private TextBox _outputBox;
        private CheckedListBox _patchList;
        private TextBox _logBox;
        private Button _verifyButton;
        private Button _checkButton;
        private Button _mergeButton;
        private Button _installButton;
        private Button _setBaselineButton;
        private Button _useBaselineButton;
        private Button _restoreAllButton;
        private Button _adoptButton;
        private Button _readmeButton;
        private Label _progressLabel;
        private ProgressBar _progressBar;
        private Button _pauseButton;
        private Timer _progressTimer;
        private ToolTip _toolTip;
        private readonly HashSet<string> _builtinPaths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        private bool _loadingPatchState;
        private Process _activeProcess;
        private bool _isPaused;
        private bool _progressRunning;
        private bool _progressSucceeded;
        private Stopwatch _progressWatch;
        private TimeSpan _pausedDuration;
        private DateTime _pausedAt;

        public MainForm()
        {
            _toolDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
            _projectRoot = FindProjectRoot(_toolDir);
            BuildUi();
            FormClosing += delegate(object sender, FormClosingEventArgs e)
            {
                if (_activeProcess != null)
                {
                    e.Cancel = true;
                    MessageBox.Show(this,
                        "构建/恢复操作仍在进行中，请等待完成后再关闭窗口。",
                        "操作进行中", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            };
            AutoDetect();
            AppendLog("WOP-PatchLoader GUI 已就绪。");
            AppendLog("工具目录: " + _toolDir);
            if (!string.IsNullOrEmpty(_projectRoot))
                AppendLog("项目目录: " + _projectRoot);
            else
                AppendLog("未自动找到项目目录，请手动选择。");
        }

        internal string SmokeStatus()
        {
            int resolved = 0;
            foreach (string path in GetPatchPaths()) if (Path.IsPathRooted(path) && File.Exists(path)) resolved++;
            return " profile=" + _profileKind + " patches=" + _patchList.Items.Count + " resolved=" + resolved;
        }

        private void BuildUi()
        {
            Text = "WOP-PatchLoader 3.0.0-26309 — 补丁校验与合并";
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(940, 720);
            MinimumSize = new Size(820, 620);
            Font = new Font("Microsoft YaHei UI", 9F);
            AutoScaleMode = AutoScaleMode.Dpi;
            Padding = new Padding(12);

            TableLayoutPanel root = new TableLayoutPanel();
            root.Dock = DockStyle.Fill;
            root.ColumnCount = 1;
            root.RowCount = 6;
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.Percent, 36F));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.Percent, 64F));

            Label title = new Label();
            title.AutoSize = true;
            title.Font = new Font("Microsoft YaHei UI", 13F, FontStyle.Bold);
            title.Text = "WOP-PatchLoader 3.0.0-26309  |  WOP 2.63.0.9";
            title.Margin = new Padding(0, 0, 0, 8);
            root.Controls.Add(title, 0, 0);

            TableLayoutPanel body = new TableLayoutPanel();
            body.Dock = DockStyle.Fill;
            body.Margin = new Padding(0);
            body.ColumnCount = 1;
            body.RowCount = 2;
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
            root.Controls.Add(body, 0, 1);

            TableLayoutPanel paths = new TableLayoutPanel();
            paths.Dock = DockStyle.Top;
            paths.AutoSize = true;
            paths.ColumnCount = 3;
            paths.RowCount = 3;
            paths.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            paths.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
            paths.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            paths.Padding = new Padding(0, 0, 0, 8);

            _projectBox = new TextBox();
            AddPathRow(paths, 0, "项目目录:", _projectBox, BrowseProject);
            _baseBox = new TextBox();
            AddPathRow(paths, 1, "基准归档:", _baseBox, BrowseBase);
            _outputBox = new TextBox();
            AddPathRow(paths, 2, "输出归档:", _outputBox, BrowseOutput);
            body.Controls.Add(paths, 0, 0);

            GroupBox patchGroup = new GroupBox();
            patchGroup.Text = "补丁文件（.woppatch，可多选；同归档内上方先应用）";
            patchGroup.Dock = DockStyle.Fill;
            patchGroup.Padding = new Padding(8);
            body.Controls.Add(patchGroup, 0, 1);

            Panel patchInner = new Panel();
            patchInner.Dock = DockStyle.Fill;
            patchGroup.Controls.Add(patchInner);

            _patchList = new CheckedListBox();
            _patchList.Dock = DockStyle.Fill;
            _patchList.HorizontalScrollbar = true;
            _patchList.CheckOnClick = true;
            _patchList.ItemCheck += OnPatchItemCheck;
            _patchList.SelectedIndexChanged += delegate { SetBaseForSelectedPatch(); };
            patchInner.Controls.Add(_patchList);

            FlowLayoutPanel patchButtons = new FlowLayoutPanel();
            patchButtons.Dock = DockStyle.Right;
            patchButtons.Width = 150;
            patchButtons.FlowDirection = FlowDirection.TopDown;
            patchButtons.WrapContents = false;
            patchButtons.Padding = new Padding(8, 0, 0, 0);
            Button addButton = MakeButton("添加补丁...", 130);
            addButton.Click += delegate { AddPatches(); };
            patchButtons.Controls.Add(addButton);
            Button removeButton = MakeButton("移除选中", 130);
            removeButton.Click += delegate { RemoveSelectedPatch(); };
            patchButtons.Controls.Add(removeButton);
            Button clearButton = MakeButton("清空列表", 130);
            clearButton.Click += delegate { ClearPatches(); };
            patchButtons.Controls.Add(clearButton);
            patchInner.Controls.Add(patchButtons);
            patchInner.Controls.SetChildIndex(_patchList, 0);
            patchInner.Controls.SetChildIndex(patchButtons, 1);

            FlowLayoutPanel actions = new FlowLayoutPanel();
            actions.AutoSize = true;
            actions.Dock = DockStyle.Fill;
            actions.WrapContents = true;
            actions.Margin = new Padding(0, 8, 0, 8);

            _toolTip = new ToolTip();
            _toolTip.AutoPopDelay = 12000;
            _toolTip.InitialDelay = 350;
            _toolTip.ReshowDelay = 100;
            _toolTip.ShowAlways = true;

            _verifyButton = MakeButton("校验补丁包", 120);
            _verifyButton.Click += delegate { RunOperation("校验补丁", VerifyPatches); };
            actions.Controls.Add(_verifyButton);

            _checkButton = MakeButton("检查兼容性", 130);
            _checkButton.Click += delegate { RunOperation("检查兼容性", CheckCompatibility); };
            actions.Controls.Add(_checkButton);

            Button moveUpButton = MakeButton("上移", 70);
            moveUpButton.Click += delegate { MoveSelectedPatch(-1); };
            actions.Controls.Add(moveUpButton);
            Button moveDownButton = MakeButton("下移", 70);
            moveDownButton.Click += delegate { MoveSelectedPatch(1); };
            actions.Controls.Add(moveDownButton);

            _mergeButton = MakeButton("仅生成文件（不安装）...", 180);
            _mergeButton.Click += async (sender, e) => { await RunOperationAsync("仅生成文件", () => SyncSelectedAsync(false)); };
            actions.Controls.Add(_mergeButton);

            _installButton = MakeButton("生成并安装到游戏", 160);
            _installButton.Click += async (sender, e) => { await RunOperationAsync("生成并安装", () => SyncSelectedAsync(true)); };
            actions.Controls.Add(_installButton);

            _setBaselineButton = MakeButton("设为基线", 110);
            _setBaselineButton.Click += delegate { RunOperation("设置基线", SetBaseline); };
            actions.Controls.Add(_setBaselineButton);

            _useBaselineButton = MakeButton("使用基线", 110);
            _useBaselineButton.Click += delegate { RunOperation("使用基线", UseBaseline); };
            actions.Controls.Add(_useBaselineButton);

            Button baselineListButton = MakeButton("基线列表", 110);
            baselineListButton.Click += delegate { RunOperation("基线列表", ShowBaselines); };
            _toolTip.SetToolTip(baselineListButton, "列出已经捕获的各归档基线（gui/game/aces/char/lang）。");
            actions.Controls.Add(baselineListButton);

            _restoreAllButton = MakeButton("全部恢复基线", 130);
            _restoreAllButton.Click += async (sender, e) => { await RunOperationAsync("全部恢复基线", RestoreAllBaselinesAsync); };
            _toolTip.SetToolTip(_restoreAllButton, "清空全部补丁，并把 GUI/game/ACES 等所有已捕获基线的归档直接恢复到原始基线；ACES 会执行官方重建。需要管理员权限，游戏必须关闭。");
            actions.Controls.Add(_restoreAllButton);

            _adoptButton = MakeButton("登记当前归档", 130);
            _adoptButton.Click += delegate { RunOperation("登记当前归档", AdoptCurrent); };
            actions.Controls.Add(_adoptButton);

            _readmeButton = MakeButton("查看说明", 100);
            _readmeButton.Click += delegate { RunOperation("查看说明", ViewReadme); };
            actions.Controls.Add(_readmeButton);

            Button helpButton = MakeButton("操作说明", 100);
            helpButton.Click += delegate { ShowHelp(); };
            _toolTip.SetToolTip(helpButton, "显示按钮含义和推荐操作顺序。");
            actions.Controls.Add(helpButton);

            Button clearLogButton = MakeButton("清空日志", 100);
            clearLogButton.Click += delegate { _logBox.Clear(); };
            actions.Controls.Add(clearLogButton);

            Button exitButton = MakeButton("退出", 80);
            exitButton.Click += delegate { Close(); };
            actions.Controls.Add(exitButton);
            root.Controls.Add(actions, 0, 2);

            FlowLayoutPanel progressPanel = new FlowLayoutPanel();
            progressPanel.AutoSize = true;
            progressPanel.Dock = DockStyle.Fill;
            progressPanel.WrapContents = false;
            progressPanel.Height = 30;
            progressPanel.Margin = new Padding(0, 0, 0, 6);

            _progressLabel = new Label();
            _progressLabel.AutoSize = true;
            _progressLabel.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold);
            _progressLabel.Text = "空闲";
            _progressLabel.Margin = new Padding(0, 4, 12, 4);
            progressPanel.Controls.Add(_progressLabel);

            _progressBar = new ProgressBar();
            _progressBar.Style = ProgressBarStyle.Marquee;
            _progressBar.MarqueeAnimationSpeed = 24;
            _progressBar.Width = 220;
            _progressBar.Height = 16;
            _progressBar.Margin = new Padding(0, 5, 12, 4);
            _progressBar.Visible = false;
            progressPanel.Controls.Add(_progressBar);

            _pauseButton = MakeButton("暂停", 80);
            _pauseButton.Enabled = false;
            _pauseButton.Click += delegate { TogglePause(); };
            _toolTip.SetToolTip(_pauseButton,
                "暂停/继续当前构建。使用操作系统挂起整个构建进程树，恢复后从原位置无损继续。");
            progressPanel.Controls.Add(_pauseButton);
            root.Controls.Add(progressPanel, 0, 3);

            _progressTimer = new Timer();
            _progressTimer.Interval = 250;
            _progressTimer.Tick += delegate { UpdateProgressDisplay(); };

            Label hint = new Label();
            hint.AutoSize = true;
            hint.ForeColor = Color.DimGray;
            hint.Margin = new Padding(0, 0, 0, 6);
            hint.Text = "勾选 = 启用补丁；“上移/下移”调整同归档内的应用顺序（上方先应用）；“仅生成文件”不会改游戏；“生成并安装”会替换 client 归档并更新 client-build.json；“全部恢复基线”会清空所有补丁并把各归档恢复到原始基线；“生成/恢复”期间窗口保持响应，可暂停/继续（需要管理员、游戏关闭）。";
            root.Controls.Add(hint, 0, 4);

            _logBox = new TextBox();
            _logBox.Dock = DockStyle.Fill;
            _logBox.Multiline = true;
            _logBox.ReadOnly = true;
            _logBox.ScrollBars = ScrollBars.Both;
            _logBox.WordWrap = false;
            _logBox.Font = new Font("Consolas", 9F);
            _logBox.BackColor = Color.FromArgb(250, 250, 250);
            _logBox.Margin = new Padding(0);
            root.Controls.Add(_logBox, 0, 5);

            _toolTip.SetToolTip(_verifyButton, "只校验补丁包结构、manifest 与 payload 哈希；不读取游戏归档，不写入。");
            _toolTip.SetToolTip(_checkButton, "从各归档基线做 dry-run，检查 preimage/成员冲突/依赖；不生成文件、不安装。");
            _toolTip.SetToolTip(moveUpButton, "把选中的补丁在列表中上移一位；同一归档内越靠上越先应用。");
            _toolTip.SetToolTip(moveDownButton, "把选中的补丁在列表中下移一位；同一归档内越靠上越先应用。");
            _toolTip.SetToolTip(_mergeButton, "从基线重建勾选的补丁，只写到“输出归档”；不会替换 client 文件，不需要管理员。");
            _toolTip.SetToolTip(_installButton, "从基线重建并替换 client/<archive>.vromfs.bin，更新 client-build.json；需要管理员，游戏必须关闭。");
            _toolTip.SetToolTip(_setBaselineButton, "把当前“基准归档”捕获为不可变基线；已有不同基线时会提示强制替换。");
            _toolTip.SetToolTip(_useBaselineButton, "把“基准归档”输入框切换到已经捕获的基线文件。");
            _toolTip.SetToolTip(_adoptButton, "你手动替换了归档后，只把它的当前哈希登记到 client-build.json；不复制归档。");
            _toolTip.SetToolTip(_readmeButton, "读取选中补丁内嵌的 README.md。");

            Controls.Add(root);
        }

        private static void AddPathRow(TableLayoutPanel table, int row, string labelText,
            TextBox box, EventHandler browse)
        {
            Label label = new Label();
            label.Text = labelText;
            label.AutoSize = true;
            label.TextAlign = ContentAlignment.MiddleLeft;
            label.Margin = new Padding(0, 0, 8, 6);
            table.Controls.Add(label, 0, row);

            box.Dock = DockStyle.Fill;
            box.Margin = new Padding(0, 0, 6, 6);
            table.Controls.Add(box, 1, row);

            Button button = new Button();
            button.Text = "浏览...";
            button.Width = 80;
            button.Height = 26;
            button.Margin = new Padding(0, 0, 0, 6);
            button.Click += browse;
            table.Controls.Add(button, 2, row);
        }

        private static Button MakeButton(string text, int width)
        {
            Button button = new Button();
            button.Text = text;
            button.Width = width;
            button.Height = 30;
            button.Margin = new Padding(0, 0, 8, 0);
            return button;
        }

        private void AutoDetect()
        {
            _projectBox.Text = _projectRoot ?? "";
            if (!string.IsNullOrEmpty(_projectRoot))
            {
                _baseBox.Text = Path.Combine(_projectRoot, "client", "gui.vromfs.bin");
                _outputBox.Text = Path.Combine(_toolDir, "out", "gui-merged.vromfs.bin");
            }
            if (LoadProfile()) LoadEnabledState();
        }

        private bool LoadProfile(bool remember = false)
        {
            _baseAcesPath = null;
            _profileKind = null;
            if (string.IsNullOrEmpty(_projectRoot) || !Directory.Exists(_projectRoot))
                return false;
            try
            {
                ProcessResult result = RunLoader(remember ? new string[] { "profile", "--remember" } : new string[] { "profile" });
                if (result.ExitCode != 0)
                {
                    AppendLog("读取 WOP 版本信息失败: " + result.Stderr.Trim());
                    return false;
                }
                Dictionary<string, object> data = ParseJson(result.Stdout);
                if (data == null)
                    return false;
                _profileKind = JsonString(data, "kind");
                _baseAcesPath = JsonString(data, "baseAcesPath");
                if (string.Equals(_profileKind, "wop-095p", StringComparison.OrdinalIgnoreCase))
                {
                    AppendLog("已识别 WOP " + JsonString(data, "clientVersion") + "；ACES 使用基础归档和官方重建。");
                    AppendLog("ACES 基础归档: " + _baseAcesPath);
                    return true;
                }
            }
            catch (Exception ex)
            {
                AppendLog("读取 WOP 版本信息失败: " + ex.Message);
            }
            return false;
        }
        private void AddPatch(string path, bool isChecked)
        {
            for (int i = 0; i < _patchList.Items.Count; i++)
            {
                if (string.Equals(Convert.ToString(_patchList.Items[i]), path,
                        StringComparison.OrdinalIgnoreCase))
                {
                    _patchList.SetItemChecked(i, isChecked);
                    return;
                }
            }
            _patchList.Items.Add(path, isChecked);
        }

        private void SetBaseForSelectedPatch()
        {
            if (string.IsNullOrEmpty(_projectRoot) || !Directory.Exists(_projectRoot))
                return;
            string patch = _patchList.SelectedItem == null
                ? null : Convert.ToString(_patchList.SelectedItem);
            if (string.IsNullOrEmpty(patch))
                return;
            try
            {
                string archive = GetPatchArchive(patch);
                string next;
                if (string.Equals(archive, "aces", StringComparison.OrdinalIgnoreCase)
                    && string.Equals(_profileKind, "wop-095p", StringComparison.OrdinalIgnoreCase)
                    && !string.IsNullOrEmpty(_baseAcesPath))
                    next = _baseAcesPath;
                else
                    next = Path.Combine(_projectRoot, "client", archive + ".vromfs.bin");
                if (File.Exists(next))
                    _baseBox.Text = next;
            }
            catch
            {
            }
        }
        private void LoadEnabledState()
        {
            if (string.IsNullOrEmpty(_projectRoot))
                return;
            _loadingPatchState = true;
            _builtinPaths.Clear();
            try
            {
                ProcessResult result = RunLoader(new string[] { "state", "list" });
                if (result.ExitCode != 0)
                {
                    AppendLog("读取启用列表失败: " + result.Stderr.Trim());
                    return;
                }
                Dictionary<string, object> data = ParseJson(result.Stdout);
                if (data == null)
                {
                    AppendLog("无法解析 state list 输出。");
                    return;
                }
                int total = 0;
                IEnumerable archives = data.ContainsKey("archives")
                    ? data["archives"] as IEnumerable : null;
                if (archives != null)
                {
                    foreach (object item in archives)
                    {
                        Dictionary<string, object> entry = item as Dictionary<string, object>;
                        if (entry == null)
                            continue;
                        string archive = JsonString(entry, "archive");
                        List<string> enabled = GetStateEnabledPaths(entry);
                        foreach (string path in enabled)
                            AddPatch(path, true);
                        total += enabled.Count;
                        IEnumerable builtins = entry.ContainsKey("builtins")
                            ? entry["builtins"] as IEnumerable : null;
                        int builtinCount = 0;
                        if (builtins != null)
                        {
                            foreach (object builtinItem in builtins)
                            {
                                Dictionary<string, object> record =
                                    builtinItem as Dictionary<string, object>;
                                if (record == null)
                                    continue;
                                string path = JsonString(record, "path");
                                if (string.IsNullOrEmpty(path))
                                    continue;
                                path = StatePath(path);
                                _builtinPaths.Add(path);
                                AddPatch(path, JsonBool(record, "enabled"));
                                builtinCount++;
                            }
                        }
                        if (enabled.Count > 0 || builtinCount > 0)
                            AppendLog("已加载 " + enabled.Count + " 个启用补丁（" + archive
                                + "），内置 " + builtinCount + " 个。");
                    }
                }
                if (total == 0)
                    AppendLog("当前没有启用补丁。请添加适用于 2.63.0.9 的补丁。");
            }
            catch (Exception ex)
            {
                AppendLog("加载启用列表失败: " + ex.Message);
            }
            finally
            {
                _loadingPatchState = false;
            }
        }

        private static string StatePath(string path)
        {
            return Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", path));
        }

        private static List<string> GetStateEnabledPaths(Dictionary<string, object> data)
        {
            List<string> paths = new List<string>();
            if (data == null || !data.ContainsKey("enabled"))
                return paths;
            IEnumerable sequence = data["enabled"] as IEnumerable;
            if (sequence == null)
                return paths;
            foreach (object item in sequence)
            {
                Dictionary<string, object> record = item as Dictionary<string, object>;
                if (record != null)
                {
                    string path = JsonString(record, "path");
                    if (!string.IsNullOrEmpty(path))
                        paths.Add(StatePath(path));
                }
            }
            return paths;
        }

        private static string FindProjectRoot(string start)
        {
            try
            {
                string setting = Path.Combine(start, "wop-root.txt");
                if (File.Exists(setting))
                {
                    string relative = File.ReadAllText(setting, Encoding.UTF8).Trim();
                    if (relative.Length == 0 || Path.IsPathRooted(relative)) return null;
                    string configured = Path.GetFullPath(Path.Combine(start, relative));
                    return File.Exists(Path.Combine(configured, "data", "client-build.json")) ? configured : null;
                }
                DirectoryInfo dir = new DirectoryInfo(start);
                for (int i = 0; i < 8 && dir != null; i++, dir = dir.Parent)
                {
                    if (File.Exists(Path.Combine(dir.FullName, "runtime", "python", "python.exe"))
                        && File.Exists(Path.Combine(dir.FullName, "tools", "extract_resources.py"))
                        && File.Exists(Path.Combine(dir.FullName, "client", "gui.vromfs.bin")))
                        return dir.FullName;
                }
            }
            catch
            {
            }
            return null;
        }

        private bool ValidateProject()
        {
            string root = _projectBox.Text.Trim();
            if (string.IsNullOrEmpty(root) || !Directory.Exists(root))
            {
                MessageBox.Show(this, "项目目录不存在。", "WOP-PatchLoader",
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
            string python = Path.Combine(root, "runtime", "python", "python.exe");
            string script = Path.Combine(_toolDir, "wop_patch.py");
            if (!File.Exists(python))
            {
                MessageBox.Show(this, "找不到项目 Python: " + python, "WOP-PatchLoader",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                return false;
            }
            if (!File.Exists(script))
            {
                MessageBox.Show(this, "找不到 wop_patch.py: " + script, "WOP-PatchLoader",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                return false;
            }
            if (!String.Equals(_projectRoot, root, StringComparison.OrdinalIgnoreCase) || _profileKind == null)
            {
                _projectRoot = root;
                bool sameDrive = String.Equals(Path.GetPathRoot(root), Path.GetPathRoot(_toolDir), StringComparison.OrdinalIgnoreCase);
                if (!LoadProfile(sameDrive)) return false;
                if (!sameDrive) AppendLog("跨盘符运行：无法保存相对根目录，本次选择仅在当前会话生效。");
                _baseBox.Text = Path.Combine(root, "client", "gui.vromfs.bin");
                _outputBox.Text = Path.Combine(_toolDir, "out", "gui-merged.vromfs.bin");
                LoadEnabledState();
            }
            return true;
        }

        private List<string> GetPatchPaths()
        {
            List<string> paths = new List<string>();
            for (int i = 0; i < _patchList.Items.Count; i++)
            {
                if (!_patchList.GetItemChecked(i))
                    continue;
                string path = Convert.ToString(_patchList.Items[i]);
                if (!string.IsNullOrEmpty(path))
                    paths.Add(path);
            }
            return paths;
        }

        private List<string> GetAllPatchPaths()
        {
            List<string> paths = new List<string>();
            foreach (object item in _patchList.Items)
            {
                string path = Convert.ToString(item);
                if (!string.IsNullOrEmpty(path))
                    paths.Add(path);
            }
            return paths;
        }

        private string GetPatchArchive(string patch)
        {
            ProcessResult result = RunLoader(new string[] {
                "verify", "--patch", patch
            });
            if (result.ExitCode != 0)
                throw new Exception("读取补丁目标归档失败: " + patch + "\r\n" + result.Stderr.Trim());
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析 verify 输出: " + patch);
            string archive = JsonString(data, "archive");
            if (string.IsNullOrEmpty(archive))
                throw new Exception("补丁缺少 archive 信息: " + patch);
            return archive;
        }

        private List<string> GetStateArchives()
        {
            List<string> archives = new List<string>();
            ProcessResult result = RunLoader(new string[] { "state", "list" });
            if (result.ExitCode != 0)
                return archives;
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null || !data.ContainsKey("archives"))
                return archives;
            IEnumerable sequence = data["archives"] as IEnumerable;
            if (sequence == null)
                return archives;
            foreach (object item in sequence)
            {
                Dictionary<string, object> entry = item as Dictionary<string, object>;
                if (entry != null)
                {
                    string archive = JsonString(entry, "archive");
                    if (!string.IsNullOrEmpty(archive)
                        && GetStateEnabledPaths(entry).Count > 0)
                        archives.Add(archive);
                }
            }
            return archives;
        }

        private Dictionary<string, List<string>> GroupPatchesByArchive(List<string> patches)
        {
            Dictionary<string, List<string>> groups =
                new Dictionary<string, List<string>>(StringComparer.OrdinalIgnoreCase);
            foreach (string patch in patches)
            {
                string archive = GetPatchArchive(patch);
                List<string> list;
                if (!groups.TryGetValue(archive, out list))
                {
                    list = new List<string>();
                    groups[archive] = list;
                }
                list.Add(patch);
            }
            return groups;
        }

        private string GetBasePath()
        {
            string path = _baseBox.Text.Trim();
            if (string.IsNullOrEmpty(path) || !File.Exists(path))
                throw new Exception("基准归档不存在: " + path);
            return path;
        }

        private string BrowseStartDirectory(string currentPath)
        {
            try
            {
                string path = (currentPath ?? "").Trim();
                if (!string.IsNullOrEmpty(path))
                {
                    if (Directory.Exists(path))
                        return path;
                    string parent = Path.GetDirectoryName(path);
                    if (!string.IsNullOrEmpty(parent) && Directory.Exists(parent))
                        return parent;
                }
            }
            catch
            {
            }
            if (!string.IsNullOrEmpty(_projectRoot) && Directory.Exists(_projectRoot))
                return _projectRoot;
            if (_projectBox != null && Directory.Exists(_projectBox.Text.Trim()))
                return _projectBox.Text.Trim();
            if (Directory.Exists(_toolDir))
                return _toolDir;
            return Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        }

        private void BrowseProject(object sender, EventArgs e)
        {
            using (FolderBrowserDialog dialog = new FolderBrowserDialog())
            {
                dialog.Description = "选择包含 client、data、tools 和 runtime 的 WOP 根目录，不是 War Thunder 子目录。";
                dialog.SelectedPath = BrowseStartDirectory(_projectBox.Text);
                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    _projectBox.Text = dialog.SelectedPath;
                    _profileKind = null;
                    ValidateProject();
                }
            }
        }

        private void BrowseBase(object sender, EventArgs e)
        {
            using (OpenFileDialog dialog = new OpenFileDialog())
            {
                dialog.Title = "选择基准 VROMFS 归档";
                dialog.Filter = "VROMFS (*.vromfs.bin)|*.vromfs.bin|所有文件 (*.*)|*.*";
                dialog.InitialDirectory = BrowseStartDirectory(_baseBox.Text);
                dialog.RestoreDirectory = true;
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    _baseBox.Text = dialog.FileName;
            }
        }

        private void BrowseOutput(object sender, EventArgs e)
        {
            using (SaveFileDialog dialog = new SaveFileDialog())
            {
                dialog.Title = "选择合并输出归档";
                dialog.Filter = "VROMFS (*.vromfs.bin)|*.vromfs.bin|所有文件 (*.*)|*.*";
                dialog.InitialDirectory = BrowseStartDirectory(_outputBox.Text);
                dialog.RestoreDirectory = true;
                dialog.FileName = string.IsNullOrEmpty(_outputBox.Text)
                    ? "gui-merged.vromfs.bin" : Path.GetFileName(_outputBox.Text);
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    _outputBox.Text = dialog.FileName;
            }
        }

        private void AddPatches()
        {
            using (OpenFileDialog dialog = new OpenFileDialog())
            {
                dialog.Title = "选择 .woppatch 补丁";
                dialog.Filter = "WOP Patch (*.woppatch)|*.woppatch|ZIP (*.zip)|*.zip|所有文件 (*.*)|*.*";
                dialog.InitialDirectory = BrowseStartDirectory(
                    _patchList.SelectedItem == null ? "" : Convert.ToString(_patchList.SelectedItem));
                dialog.RestoreDirectory = true;
                dialog.Multiselect = true;
                if (dialog.ShowDialog(this) != DialogResult.OK)
                    return;
                foreach (string file in dialog.FileNames)
                    AddPatch(file, true);
                AppendLog("已添加 " + dialog.FileNames.Length + " 个补丁。");
            }
        }

    private void RemoveSelectedPatch()
    {
            List<object> selected = new List<object>();
            foreach (object item in _patchList.SelectedItems)
                selected.Add(item);
            foreach (object item in selected)
            {
                string path = Convert.ToString(item);
                if (_builtinPaths.Contains(path))
                {
                    AppendLog("内置补丁不能移除，只能禁用：" + path);
                    MessageBox.Show(this,
                        "这是加载器内置补丁，不能从列表移除。\r\n"
                        + "如需关闭，请取消勾选；会要求二次确认。",
                        "内置补丁", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    continue;
                }
                _patchList.Items.Remove(item);
        }
    }

    private void MoveSelectedPatch(int delta)
    {
        int index = _patchList.SelectedIndex;
        if (index < 0)
        {
            AppendLog("请先在补丁列表中选择一个补丁，再使用“上移/下移”。");
            return;
        }
        int target = index + delta;
        if (target < 0 || target >= _patchList.Items.Count)
            return;
        bool isChecked = _patchList.GetItemChecked(index);
        object item = _patchList.Items[index];
        bool oldLoading = _loadingPatchState;
        _loadingPatchState = true;
        try
        {
            _patchList.Items.RemoveAt(index);
            _patchList.Items.Insert(target, item);
            _patchList.SetItemChecked(target, isChecked);
            _patchList.SelectedIndex = target;
        }
        finally
        {
            _loadingPatchState = oldLoading;
        }
        AppendLog("已调整补丁顺序: " + Path.GetFileName(Convert.ToString(item)) + " -> 第 " + (target + 1) + " 位");
    }

    private void ClearPatches()
        {
            for (int i = _patchList.Items.Count - 1; i >= 0; i--)
            {
                string path = Convert.ToString(_patchList.Items[i]);
                if (!_builtinPaths.Contains(path))
                    _patchList.Items.RemoveAt(i);
            }
            AppendLog("已清空普通补丁；内置补丁保留。");
        }

        private void OnPatchItemCheck(object sender, ItemCheckEventArgs e)
        {
            if (_loadingPatchState || e.NewValue != CheckState.Unchecked)
                return;
            string path = Convert.ToString(_patchList.Items[e.Index]);
            if (!_builtinPaths.Contains(path))
                return;
            if (!ConfirmBuiltinDisable(path))
                e.NewValue = CheckState.Checked;
        }

        private bool ConfirmBuiltinDisable(string path)
        {
            if (DialogResult.Yes != MessageBox.Show(this,
                "这是加载器内置补丁，不能从列表移除，只能禁用。\r\n\r\n"
                + "禁用后，游戏内“补丁信息”页面会在下一次应用/安装时消失；\r\n"
                + "要重新启用，只能通过外部 PatchLoader。\r\n\r\n继续？",
                "禁用内置补丁", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return false;
            if (DialogResult.Yes != MessageBox.Show(this,
                "再次确认：禁用内置补丁并让它从归档中移除？\r\n\r\n" + path,
                "再次确认", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return false;
            AppendLog("内置补丁已标记为禁用（应用后生效）：" + path);
            return true;
        }

        private void RunOperation(string name, Action action)
        {
            SetBusy(true);
            AppendLog("== " + name + " ==");
            try
            {
                action();
            }
            catch (Exception ex)
            {
                AppendLog("失败: " + ex.Message);
                MessageBox.Show(this, ex.Message, name + "失败",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                SetBusy(false);
            }
        }

        private async Task RunOperationAsync(string name, Func<Task> action)
        {
            SetBusy(true);
            AppendLog("== " + name + " ==");
            try
            {
                await action();
            }
            catch (Exception ex)
            {
                AppendLog("失败: " + ex.Message);
                MessageBox.Show(this, ex.Message, name + "失败",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                SetBusy(false);
            }
        }

        private void SetBusy(bool busy)
        {
            _verifyButton.Enabled = !busy;
            _checkButton.Enabled = !busy;
            _mergeButton.Enabled = !busy;
            _installButton.Enabled = !busy;
            _setBaselineButton.Enabled = !busy;
            _useBaselineButton.Enabled = !busy;
            _restoreAllButton.Enabled = !busy;
            _adoptButton.Enabled = !busy;
            _readmeButton.Enabled = !busy;
            Cursor = busy ? Cursors.WaitCursor : Cursors.Default;
        }

        private void VerifyPatches()
        {
            if (!ValidateProject())
                return;
            List<string> patches = GetPatchPaths();
            if (patches.Count == 0)
                throw new Exception("请先添加至少一个 .woppatch。");
            bool allOk = true;
            foreach (string patch in patches)
            {
                AppendLog("-- verify: " + patch);
                ProcessResult result = RunLoader(new string[] { "verify", "--patch", patch });
                if (result.ExitCode != 0)
                {
                    allOk = false;
                    AppendLog(result.Stderr.Trim());
                    AppendLog(result.Stdout.Trim());
                    continue;
                }
                Dictionary<string, object> data = ParseJson(result.Stdout);
                if (data == null)
                {
                    allOk = false;
                    AppendLog("无法解析 verify 输出。");
                    continue;
                }
                AppendLog("   id=" + JsonString(data, "id")
                    + " archive=" + JsonString(data, "archive")
                    + " readme=" + JsonString(data, "readme")
                    + " operations=" + JsonString(data, "operations")
                    + " changed=" + JsonArray(data, "changed"));
            }
            MessageBox.Show(this, allOk ? "所有补丁包校验通过。" : "有补丁包校验失败，见日志。",
                "校验补丁", MessageBoxButtons.OK,
                allOk ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
        }

        private void ShowHelp()
        {
            MessageBox.Show(this,
                "推荐顺序：\n"
                + "1. 勾选要启用的补丁（取消勾选 = 不启用）\n"
                + "2. 校验补丁包（只读，不碰游戏）\n"
                + "3. 检查兼容性（从基线 dry-run，不写入）\n"
                + "4. 仅生成文件，或生成并安装\n\n"
                + "• 生成/恢复期间窗口保持响应，状态行显示“构造中....已用时 XX s”；可点“暂停/继续”无损暂停，\n"
                + "  暂停会挂起包括 ACES 官方重建子进程在内的整个构建进程树。\n\n"
                + "按钮含义：\n"
            + "• 校验补丁包：只检查 .woppatch 的结构和 payload 哈希，不读取游戏归档。\n"
            + "• 检查兼容性：从每个归档自己的基线检查 preimage/冲突/依赖，不生成文件。\n"
            + "• 上移 / 下移：调整补丁在列表中的顺序；同一归档内越靠上越先应用。\n"
            + "  例如步兵 GUI 补丁必须排在依赖它的核战 GUI 合集前面。顺序会在生成/安装时保存。\n"
            + "• 仅生成文件（不安装）：从基线重建勾选的补丁，只写到“输出归档”；client 文件完全不变，不需要管理员。\n"
                + "• 生成并安装到游戏：先重建，再备份并替换 client/<archive>.vromfs.bin，同时更新 client-build.json；需要管理员，游戏必须关闭。\n"
                + "• 设为基线：把“基准归档”当前文件保存为不可变基线；已有不同基线会询问是否强制替换。\n"
                + "• 使用基线：把“基准归档”输入框切换到已保存的基线文件。\n"
                + "• 登记当前归档：你手动换了归档、但清单哈希没更新时，只更新 client-build.json；不复制归档。\n"
                + "• 查看说明：读取补丁内嵌的 README.md。\n\n"
                + "注意：勾选列表可以同时包含 gui/game 等不同归档的补丁；应用时按补丁 manifest 的 archive 分组，每个归档使用自己的基线。\n"
                + "WOP 0.9.5+：ACES 的基准/输出是 data/client-base/<版本>/aces.vromfs.bin，安装时会调用官方 rebuild_mod_resources.py；不要用 client/aces.vromfs.bin 当基线。",
                "操作说明", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private string GetSelectedPatch()
        {
            if (_patchList.SelectedItem != null)
                return Convert.ToString(_patchList.SelectedItem);
            List<string> checkedPatches = GetPatchPaths();
            return checkedPatches.Count > 0 ? checkedPatches[0] : null;
        }

        private void ViewReadme()
        {
            if (!ValidateProject())
                return;
            string patch = GetSelectedPatch();
            if (string.IsNullOrEmpty(patch))
                throw new Exception("请先在列表中选择一个补丁。");
            ProcessResult result = RunLoader(new string[] {
                "readme", "--patch", patch
            });
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stderr.Trim());
                MessageBox.Show(this,
                    "该补丁没有可读取的说明文件，或说明文件格式不合法。\r\n详见日志。",
                    "查看说明", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            ShowTextDialog("补丁说明 — " + Path.GetFileName(patch), result.Stdout);
        }

        private void ShowTextDialog(string title, string text)
        {
            using (Form dialog = new Form())
            {
                dialog.Text = title;
                dialog.StartPosition = FormStartPosition.CenterParent;
                dialog.ClientSize = new Size(760, 560);
                dialog.MinimumSize = new Size(500, 360);
                dialog.Font = new Font("Microsoft YaHei UI", 9F);

                TableLayoutPanel layout = new TableLayoutPanel();
                layout.Dock = DockStyle.Fill;
                layout.ColumnCount = 1;
                layout.RowCount = 2;
                layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

                TextBox box = new TextBox();
                box.Multiline = true;
                box.ReadOnly = true;
                box.ScrollBars = ScrollBars.Both;
                box.WordWrap = false;
                box.Dock = DockStyle.Fill;
                box.Font = new Font("Consolas", 9F);
                box.Text = text ?? "";
                layout.Controls.Add(box, 0, 0);

                Panel buttons = new Panel();
                buttons.Dock = DockStyle.Fill;
                buttons.Height = 42;
                Button close = new Button();
                close.Text = "关闭";
                close.Width = 90;
                close.Height = 28;
                close.Anchor = AnchorStyles.Right | AnchorStyles.Top;
                close.Left = dialog.ClientSize.Width - 104;
                close.Top = 7;
                close.Click += delegate { dialog.Close(); };
                buttons.Controls.Add(close);
                layout.Controls.Add(buttons, 0, 1);
                dialog.Controls.Add(layout);
                dialog.ShowDialog(this);
            }
        }

        private void CheckCompatibility()
        {
            if (!ValidateProject())
                return;
            List<string> patches = GetPatchPaths();
            if (patches.Count == 0)
            {
                MessageBox.Show(this, "没有勾选补丁。\r\n“应用所选”会把各归档基线原样恢复。",
                    "检查兼容性", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            Dictionary<string, List<string>> groups = GroupPatchesByArchive(patches);
            List<string> missing = new List<string>();
            foreach (KeyValuePair<string, List<string>> group in groups)
            {
                if (string.IsNullOrEmpty(GetBaselinePath(group.Key)))
                    missing.Add(group.Key);
            }
            if (missing.Count > 0)
                throw new Exception("以下归档尚未设置基线: " + string.Join(", ", missing.ToArray())
                    + "\r\n请把基准归档切换到对应 client\\<archive>.vromfs.bin 后点“设为基线”。");

            StringBuilder summary = new StringBuilder();
            foreach (KeyValuePair<string, List<string>> group in groups)
            {
                string baseline = GetBaselinePath(group.Key);
                List<string> args = new List<string>();
                args.Add("apply");
                args.Add("--base");
                args.Add(baseline);
                foreach (string patch in group.Value)
                {
                    args.Add("--patch");
                    args.Add(patch);
                }
                args.Add("--dry-run");
                AppendLog("-- dry-run " + group.Key + ": baseline=" + baseline
                    + " patches=" + group.Value.Count);
                ProcessResult result = RunLoader(args.ToArray());
                AppendLog(result.Stderr.Trim());
                if (result.ExitCode != 0)
                {
                    AppendLog(result.Stdout.Trim());
                    throw new Exception(group.Key + " 兼容性检查失败，见日志。");
                }
                Dictionary<string, object> data = ParseJson(result.Stdout);
                if (data == null)
                    throw new Exception("无法解析 " + group.Key + " dry-run 输出。");
                string line = group.Key + " patches=" + group.Value.Count
                    + " changed=[" + JsonArray(data, "changed") + "]";
                AppendLog("   " + line);
                summary.AppendLine(line);
            }
            MessageBox.Show(this,
                "兼容性检查通过。\r\n\r\n" + summary.ToString() + "\r\n详见日志。",
                "检查兼容性", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void ShowBaselines()
        {
            if (!ValidateProject())
                return;
            ProcessResult result = RunLoader(new string[] { "baseline", "list" });
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("读取基线列表失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null || !data.ContainsKey("archives"))
                throw new Exception("无法解析 baseline list 输出。");
            StringBuilder text = new StringBuilder();
            IEnumerable archives = data["archives"] as IEnumerable;
            if (archives != null)
            {
                foreach (object item in archives)
                {
                    Dictionary<string, object> entry = item as Dictionary<string, object>;
                    if (entry == null)
                        continue;
                    string archive = JsonString(entry, "archive");
                    bool exists = JsonBool(entry, "exists");
                    if (!exists)
                    {
                        text.AppendLine(archive + "：未捕获");
                        continue;
                    }
                    text.AppendLine(archive + "：");
                    text.AppendLine("  sha256      = " + JsonString(entry, "sha256"));
                    text.AppendLine("  targetKind  = " + JsonString(entry, "targetKind"));
                    text.AppendLine("  members     = " + JsonString(entry, "members"));
                    text.AppendLine("  capturedUTC = " + JsonString(entry, "capturedUTC"));
                    text.AppendLine("  source      = " + JsonString(entry, "source"));
                    text.AppendLine("  file        = " + JsonString(entry, "path"));
                    text.AppendLine();
                }
            }
            ShowTextDialog("已捕获的基线", text.ToString());
        }
        private string GetBaselinePath(string archive)
        {
            ProcessResult result = RunLoader(new string[] {
                "baseline", "status", "--archive", archive
            });
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stderr.Trim());
                throw new Exception("读取基线失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析 baseline status 输出。");
            if (!string.Equals(JsonString(data, "exists"), "True", StringComparison.OrdinalIgnoreCase))
                return null;
            return JsonString(data, "path");
        }

        private void SaveSelectionToState(string archive, List<string> patches)
        {
            List<string> args = new List<string>();
            args.Add("state");
            args.Add("set");
            args.Add("--archive");
            args.Add(archive);
            foreach (string patch in patches)
            {
                args.Add("--patch");
                args.Add(patch);
            }
            ProcessResult result = RunLoader(args.ToArray());
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("保存启用列表失败，见日志。");
            }
            AppendLog("启用列表已保存: " + patches.Count + " 个补丁。");
        }

        private async Task SyncSelectedAsync(bool install)
        {
            if (!ValidateProject())
                return;
            List<string> checkedPatches = GetPatchPaths();
            Dictionary<string, List<string>> groups = GroupPatchesByArchive(checkedPatches);
            List<string> knownArchives = GetStateArchives();

            HashSet<string> archives = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string archive in groups.Keys)
                archives.Add(archive);
            foreach (string archive in knownArchives)
                archives.Add(archive);
            if (archives.Count == 0)
                archives.Add(InferArchive());

            List<string> missingBaseline = new List<string>();
            foreach (string archive in archives)
            {
                if (string.IsNullOrEmpty(GetBaselinePath(archive)))
                    missingBaseline.Add(archive);
            }
            if (missingBaseline.Count > 0)
                throw new Exception("以下归档尚未设置基线: "
                    + string.Join(", ", missingBaseline.ToArray())
                    + "\r\n请把基准归档切换到对应 client\\<archive>.vromfs.bin 后点“设为基线”。");

            if (install && !IsAdministrator())
            {
                MessageBox.Show(this,
                    "安装需要管理员权限。\r\n请关闭本窗口，右键 WOP-PatchLoader.exe →“以管理员身份运行”。",
                    "需要管理员权限", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            if (install && DialogResult.Yes != MessageBox.Show(this,
                "将从各归档基线重建并安装到:\r\n" + Path.Combine(_projectRoot, "client")
                + "\r\n\r\n归档: " + string.Join(", ", new List<string>(archives).ToArray())
                + "\r\n游戏必须已完全退出。继续？",
                "确认安装", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return;

            string outputBase = _outputBox.Text.Trim();
            string outputDir = string.IsNullOrEmpty(outputBase)
                ? Path.Combine(_toolDir, "out")
                : Path.GetDirectoryName(Path.GetFullPath(outputBase));
            StringBuilder summary = new StringBuilder();
            BeginProgress();
            bool succeeded = false;
            try
            {
                foreach (string archive in archives)
                {
                    List<string> patches;
                    if (!groups.TryGetValue(archive, out patches))
                        patches = new List<string>();
                    string baseline = GetBaselinePath(archive);
                    string output;
                    if (archives.Count == 1)
                    {
                        output = string.IsNullOrEmpty(outputBase)
                            ? Path.Combine(outputDir, archive + "-stack.vromfs.bin")
                            : outputBase;
                    }
                    else
                    {
                        output = Path.Combine(outputDir, archive + "-stack.vromfs.bin");
                    }
                    if (string.Equals(Path.GetFullPath(output), Path.GetFullPath(baseline),
                            StringComparison.OrdinalIgnoreCase))
                        throw new Exception(archive + " 输出路径不能等于基线文件。");

                    SaveSelectionToState(archive, patches);
                    List<string> args = new List<string>();
                    args.Add("sync");
                    args.Add("--archive");
                    args.Add(archive);
                    args.Add("--out");
                    args.Add(output);
                    if (install)
                    {
                        args.Add("--install");
                        args.Add("--game-root");
                        args.Add(_projectRoot);
                    }
                    AppendLog("-- sync " + archive + " patches=" + patches.Count
                        + " install=" + (install ? "yes" : "no"));
                    ProcessResult result = await RunLoaderAsync(args.ToArray());
                    AppendLog(result.Stderr.Trim());
                    if (result.ExitCode != 0)
                    {
                        AppendLog(result.Stdout.Trim());
                        throw new Exception(archive + " 同步失败，见日志。");
                    }
                    Dictionary<string, object> data = ParseJson(result.Stdout);
                    if (data == null)
                        throw new Exception("无法解析 " + archive + " sync 输出。");
                    string line = archive + ": output=" + JsonString(data, "output")
                        + " sha256=" + JsonString(data, "outputSHA256")
                        + " enabled=[" + JsonArray(data, "enabled") + "]";
                    AppendLog("   " + line);
                    summary.AppendLine(line);
                }
                succeeded = true;
            }
            finally
            {
                EndProgress(succeeded);
            }

            string message = "同步完成。\r\n\r\n" + summary.ToString();
            if (install)
                message += "\r\n已安装到游戏，请重启游戏验证。";
            else
                message += "\r\n本次仅生成文件；游戏目录未改变。";
            MessageBox.Show(this, message, install ? "生成并安装" : "仅生成文件",
                MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void MergeToFile()
        {
            if (!ValidateProject())
                return;
            List<string> patches = GetPatchPaths();
            if (patches.Count == 0)
                throw new Exception("请先添加至少一个 .woppatch。");
            string basePath = GetBasePath();
            string output = _outputBox.Text.Trim();
            if (string.IsNullOrEmpty(output))
            {
                BrowseOutput(null, EventArgs.Empty);
                output = _outputBox.Text.Trim();
            }
            if (string.IsNullOrEmpty(output))
                throw new Exception("请选择输出归档路径。");
            if (string.Equals(Path.GetFullPath(output), Path.GetFullPath(basePath),
                    StringComparison.OrdinalIgnoreCase))
                throw new Exception("输出路径不能等于基准归档；要替换游戏归档请用“合并并安装”。");

            List<string> args = new List<string>();
            args.Add("apply");
            args.Add("--base");
            args.Add(basePath);
            foreach (string patch in patches)
            {
                args.Add("--patch");
                args.Add(patch);
            }
            args.Add("--out");
            args.Add(output);
            AppendLog("-- merge -> " + output);
            ProcessResult result = RunLoader(args.ToArray());
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("合并失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析合并输出。");
            AppendLog("   output=" + JsonString(data, "output"));
            AppendLog("   sha256=" + JsonString(data, "outputSHA256"));
            MessageBox.Show(this,
                "合并完成:\r\n" + JsonString(data, "output")
                + "\r\n\r\nSHA256:\r\n" + JsonString(data, "outputSHA256"),
                "合并完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private string InferArchive()
        {
            string name = Path.GetFileName(_baseBox.Text.Trim());
            if (name.EndsWith(".vromfs.bin", StringComparison.OrdinalIgnoreCase))
                name = name.Substring(0, name.Length - ".vromfs.bin".Length);
            if (!Regex.IsMatch(name, "^[a-z0-9_-]+$"))
                throw new Exception("无法从基准归档文件名推断归档名（例如 gui.vromfs.bin）。");
            return name;
        }

        private void SetBaseline()
        {
            if (!ValidateProject())
                return;
            string basePath = GetBasePath();
            string archive = InferArchive();
            if (string.Equals(archive, "aces", StringComparison.OrdinalIgnoreCase)
                && string.Equals(_profileKind, "wop-095p", StringComparison.OrdinalIgnoreCase)
                && !string.IsNullOrEmpty(_baseAcesPath))
            {
                basePath = _baseAcesPath;
                _baseBox.Text = _baseAcesPath;
                AppendLog("0.9.5+ ACES 基线自动使用基础归档: " + _baseAcesPath);
            }
            if (DialogResult.Yes != MessageBox.Show(this,
                "将当前基准归档设为 " + archive + " 的不可变基线：\r\n" + basePath
                + "\r\n\r\n如果当前归档已经包含你想以后卸载的补丁，它会被当成基线的一部分。"
                + "要保留卸载能力，请在安装补丁前捕获，或选择安装前备份作为基线。\r\n\r\n继续？",
                "设置基线", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return;
            List<string> args = new List<string>();
            args.Add("baseline");
            args.Add("capture");
            args.Add("--archive");
            args.Add(archive);
            args.Add("--source");
            args.Add(basePath);
            ProcessResult result = RunLoader(args.ToArray());
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                if (DialogResult.Yes == MessageBox.Show(this,
                    "设置基线失败，可能已经存在不同的基线。\r\n\r\n"
                    + "是否用当前文件强制替换基线记录？旧基线文件会保留。",
                    "替换基线", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                {
                    args.Add("--force");
                    result = RunLoader(args.ToArray());
                    AppendLog(result.Stderr.Trim());
                }
            }
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("设置基线失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析 baseline capture 输出。");
            AppendLog("   baseline=" + JsonString(data, "sha256"));
            MessageBox.Show(this,
                "基线已记录：\r\n" + JsonString(data, "sha256")
                + "\r\n\r\n文件：\r\n" + JsonString(data, "path"),
                "设置基线", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void UseBaseline()
        {
            if (!ValidateProject())
                return;
            string archive = InferArchive();
            List<string> args = new List<string>();
            args.Add("baseline");
            args.Add("status");
            args.Add("--archive");
            args.Add(archive);
            ProcessResult result = RunLoader(args.ToArray());
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("读取基线失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析 baseline status 输出。");
            if (!string.Equals(JsonString(data, "exists"), "True", StringComparison.OrdinalIgnoreCase))
            {
                MessageBox.Show(this, archive + " 尚未设置基线，请先点“设为基线”。",
                    "使用基线", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            _baseBox.Text = JsonString(data, "path");
            AppendLog("使用基线: " + _baseBox.Text);
            MessageBox.Show(this, "已切换到基线归档：\r\n" + _baseBox.Text,
                "使用基线", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private async Task RestoreAllBaselinesAsync()
        {
            if (!ValidateProject())
                return;
            if (!IsAdministrator())
            {
                MessageBox.Show(this,
                    "恢复全部归档到基线需要管理员权限。\r\n请退出后右键 WOP-PatchLoader.exe →“以管理员身份运行”。",
                    "需要管理员权限", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            if (DialogResult.Yes != MessageBox.Show(this,
                "将清空全部补丁，并把所有已捕获基线的归档（当前为 GUI / game / ACES）直接恢复到原始基线。\r\n"
                + "ACES 会执行官方重建，可能需要 1–3 分钟。\r\n\r\n"
                + "请先完全退出游戏。继续？",
                "全部恢复基线", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return;

            BeginProgress();
            bool succeeded = false;
            ProcessResult result;
            try
            {
                result = await RunLoaderAsync(new string[] {
                    "restore-baselines", "--game-root", _projectRoot
                });
                AppendLog(result.Stderr.Trim());
                if (result.ExitCode != 0)
                {
                    AppendLog(result.Stdout.Trim());
                    throw new Exception("全部恢复基线失败，见日志。");
                }
                Dictionary<string, object> data = ParseJson(result.Stdout);
                if (data == null)
                    throw new Exception("无法解析 restore-baselines 输出。");
                succeeded = true;
            }
            finally
            {
                EndProgress(succeeded);
            }
            AppendLog(result.Stdout.Trim());
            for (int i = 0; i < _patchList.Items.Count; i++)
                _patchList.SetItemChecked(i, false);
            LoadEnabledState();
            MessageBox.Show(this,
                "已清空所有补丁，并把所有已捕获基线的归档恢复到原始基线。\r\n"
                + "ACES 已通过官方重建更新。",
                "全部恢复基线", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void AdoptCurrent()
        {
            if (!ValidateProject())
                return;
            if (!IsAdministrator())
            {
                MessageBox.Show(this,
                    "登记清单哈希需要管理员权限。\r\n请关闭本窗口，右键 WOP-PatchLoader.exe →“以管理员身份运行”。",
                    "需要管理员权限", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            string archive = InferArchive();
            if (DialogResult.Yes != MessageBox.Show(this,
                "将把 client\\" + archive + ".vromfs.bin 的当前哈希写入 client-build.json。\r\n"
                + "不会复制或修改归档本身。\r\n\r\n"
                + "适用于你手动替换了归档、但清单还是旧哈希的情况。继续？",
                "登记当前归档", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return;
            List<string> args = new List<string>();
            args.Add("adopt");
            args.Add("--archive");
            args.Add(archive);
            args.Add("--game-root");
            args.Add(_projectRoot);
            ProcessResult result = RunLoader(args.ToArray());
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("登记当前归档失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析 adopt 输出。");
            AppendLog("   adopt " + archive + " " + JsonString(data, "sha256"));
            MessageBox.Show(this,
                "已登记当前归档哈希：\r\n" + JsonString(data, "sha256")
                + "\r\n\r\n清单备份：\r\n" + JsonString(data, "backup"),
                "登记完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void MergeAndInstall()
        {
            if (!ValidateProject())
                return;
            if (!IsAdministrator())
            {
                MessageBox.Show(this,
                    "安装需要管理员权限。\r\n请关闭本窗口，右键 WOP-PatchLoader.exe →“以管理员身份运行”。",
                    "需要管理员权限", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            List<string> patches = GetPatchPaths();
            if (patches.Count == 0)
                throw new Exception("请先添加至少一个 .woppatch。");
            string basePath = GetBasePath();
            string output = _outputBox.Text.Trim();
            if (string.IsNullOrEmpty(output))
                output = Path.Combine(_toolDir, "out", "gui-merged.vromfs.bin");
            if (DialogResult.Yes != MessageBox.Show(this,
                "将合并补丁并安装到:\r\n" + Path.Combine(_projectRoot, "client")
                + "\r\n\r\n安装前会自动备份。游戏必须已完全退出。继续？",
                "确认安装", MessageBoxButtons.YesNo, MessageBoxIcon.Warning))
                return;

            List<string> args = new List<string>();
            args.Add("apply");
            args.Add("--base");
            args.Add(basePath);
            foreach (string patch in patches)
            {
                args.Add("--patch");
                args.Add(patch);
            }
            args.Add("--out");
            args.Add(output);
            args.Add("--install");
            args.Add("--game-root");
            args.Add(_projectRoot);
            AppendLog("-- install patches=" + patches.Count);
            ProcessResult result = RunLoader(args.ToArray());
            AppendLog(result.Stderr.Trim());
            if (result.ExitCode != 0)
            {
                AppendLog(result.Stdout.Trim());
                throw new Exception("安装失败，见日志。");
            }
            Dictionary<string, object> data = ParseJson(result.Stdout);
            if (data == null)
                throw new Exception("无法解析安装输出。");
            AppendLog(result.Stdout.Trim());
            MessageBox.Show(this, "安装完成，已更新 client-build.json。\r\n请重启游戏验证。",
                "安装完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private ProcessResult RunLoader(string[] args)
        {
            string root = _projectBox.Text.Trim();
            string python = Path.Combine(root, "runtime", "python", "python.exe");
            string script = Path.Combine(_toolDir, "wop_patch.py");
            List<string> all = new List<string>();
            all.Add("-B");
            all.Add("-X");
            all.Add("utf8");
            all.Add(script);
            all.Add("--project-root");
            all.Add(root);
            foreach (string arg in args)
                all.Add(arg);

            StringBuilder command = new StringBuilder();
            foreach (string arg in all)
            {
                if (command.Length > 0)
                    command.Append(' ');
                command.Append(Quote(arg));
            }

            ProcessStartInfo info = new ProcessStartInfo();
            info.FileName = python;
            info.Arguments = command.ToString();
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.StandardOutputEncoding = new UTF8Encoding(false);
            info.StandardErrorEncoding = new UTF8Encoding(false);

            using (Process process = new Process())
            {
                process.StartInfo = info;
                process.Start();
                Task<string> stdout = process.StandardOutput.ReadToEndAsync();
                Task<string> stderr = process.StandardError.ReadToEndAsync();
                bool exited = process.WaitForExit(600000);
                if (!exited)
                {
                    try { process.Kill(); } catch { }
                    throw new Exception("wop_patch.py 执行超时（600 秒）。");
                }
                Task.WaitAll(new Task[] { stdout, stderr }, 5000);
                return new ProcessResult(process.ExitCode, stdout.Result, stderr.Result);
            }
        }

        private async Task<ProcessResult> RunLoaderAsync(string[] args)
        {
            string root = _projectBox.Text.Trim();
            string python = Path.Combine(root, "runtime", "python", "python.exe");
            string script = Path.Combine(_toolDir, "wop_patch.py");
            List<string> all = new List<string>();
            all.Add("-B");
            all.Add("-X");
            all.Add("utf8");
            all.Add(script);
            all.Add("--project-root");
            all.Add(root);
            foreach (string arg in args)
                all.Add(arg);

            StringBuilder command = new StringBuilder();
            foreach (string arg in all)
            {
                if (command.Length > 0)
                    command.Append(' ');
                command.Append(Quote(arg));
            }

            ProcessStartInfo info = new ProcessStartInfo();
            info.FileName = python;
            info.Arguments = command.ToString();
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.StandardOutputEncoding = new UTF8Encoding(false);
            info.StandardErrorEncoding = new UTF8Encoding(false);

            using (Process process = new Process())
            {
                process.StartInfo = info;
                process.Start();
                _activeProcess = process;
                if (_progressRunning)
                    _pauseButton.Enabled = true;
                try
                {
                    Task<string> stdout = process.StandardOutput.ReadToEndAsync();
                    Task<string> stderr = process.StandardError.ReadToEndAsync();
                    Task waitTask = Task.Run(() => process.WaitForExit());
                    double activeSeconds = 0;
                    DateTime last = DateTime.UtcNow;
                    while (true)
                    {
                        Task finished = await Task.WhenAny(waitTask, Task.Delay(500));
                        DateTime now = DateTime.UtcNow;
                        if (!_isPaused)
                            activeSeconds += Math.Max(0, (now - last).TotalSeconds);
                        last = now;
                        if (finished == waitTask)
                            break;
                        // Python owns the rebuild timeout and must finish rollback before exit.
                    }
                    await waitTask;
                    await Task.WhenAll(stdout, stderr);
                    return new ProcessResult(process.ExitCode, stdout.Result, stderr.Result);
                }
                finally
                {
                    if (ReferenceEquals(_activeProcess, process))
                        _activeProcess = null;
                    _pauseButton.Enabled = false;
                    _isPaused = false;
                    _pauseButton.Text = "暂停";
                }
            }
        }

        private static readonly IntPtr InvalidHandleValue = new IntPtr(-1);
        private const uint TH32CS_SNAPPROCESS = 0x00000002;
        private const uint PROCESS_SUSPEND_RESUME = 0x0800;

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
        private struct PROCESSENTRY32
        {
            public uint dwSize;
            public uint cntUsage;
            public uint th32ProcessID;
            public IntPtr th32DefaultHeapID;
            public uint th32ModuleID;
            public uint cntThreads;
            public uint th32ParentProcessID;
            public int pcPriClassBase;
            public uint dwFlags;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
            public string szExeFile;
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr CreateToolhelp32Snapshot(uint dwFlags, uint th32ProcessID);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Auto)]
        private static extern bool Process32First(IntPtr hSnapshot, ref PROCESSENTRY32 lppe);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Auto)]
        private static extern bool Process32Next(IntPtr hSnapshot, ref PROCESSENTRY32 lppe);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, int dwProcessId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr hObject);

        [DllImport("ntdll.dll")]
        private static extern int NtSuspendProcess(IntPtr processHandle);

        [DllImport("ntdll.dll")]
        private static extern int NtResumeProcess(IntPtr processHandle);

        private static List<int> GetProcessTree(int rootPid)
        {
            Dictionary<int, List<int>> children = new Dictionary<int, List<int>>();
            IntPtr snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
            if (snapshot == InvalidHandleValue)
                throw new Exception("无法枚举构建进程树（CreateToolhelp32Snapshot 失败）。");
            try
            {
                PROCESSENTRY32 entry = new PROCESSENTRY32();
                entry.dwSize = (uint)Marshal.SizeOf(typeof(PROCESSENTRY32));
                if (!Process32First(snapshot, ref entry))
                    throw new Exception("无法读取构建进程树（Process32First 失败）。");
                do
                {
                    int pid = unchecked((int)entry.th32ProcessID);
                    int parent = unchecked((int)entry.th32ParentProcessID);
                    List<int> list;
                    if (!children.TryGetValue(parent, out list))
                    {
                        list = new List<int>();
                        children[parent] = list;
                    }
                    list.Add(pid);
                }
                while (Process32Next(snapshot, ref entry));
            }
            finally
            {
                CloseHandle(snapshot);
            }

            List<int> result = new List<int>();
            Queue<int> queue = new Queue<int>();
            HashSet<int> seen = new HashSet<int>();
            queue.Enqueue(rootPid);
            while (queue.Count > 0)
            {
                int pid = queue.Dequeue();
                if (!seen.Add(pid))
                    continue;
                result.Add(pid);
                List<int> list;
                if (!children.TryGetValue(pid, out list))
                    continue;
                foreach (int child in list)
                    queue.Enqueue(child);
            }
            return result;
        }

        private static bool SetProcessSuspended(int pid, bool suspend)
        {
            IntPtr handle = OpenProcess(PROCESS_SUSPEND_RESUME, false, pid);
            if (handle == IntPtr.Zero)
                return false;
            try
            {
                int status = suspend ? NtSuspendProcess(handle) : NtResumeProcess(handle);
                return status == 0;
            }
            finally
            {
                CloseHandle(handle);
            }
        }

        private static void SetProcessTreePaused(int rootPid, bool paused)
        {
            if (paused)
            {
                // Suspend the root first so it cannot create new children while
                // we freeze the already-existing process tree; repeat once for
                // a child that raced with the snapshot.
                if (!SetProcessSuspended(rootPid, true))
                    throw new Exception("无法暂停构建进程（OpenProcess/NtSuspendProcess 失败）。");
                try
                {
                    List<int> pids = GetProcessTree(rootPid);
                    pids.Reverse();
                    foreach (int pid in pids)
                    {
                        if (pid != rootPid)
                            SetProcessSuspended(pid, true);
                    }
                    foreach (int pid in GetProcessTree(rootPid))
                    {
                        if (pid != rootPid)
                            SetProcessSuspended(pid, true);
                    }
                }
                catch
                {
                    try { SetProcessSuspended(rootPid, false); } catch { }
                    throw;
                }
            }
            else
            {
                // Resume children before the root: the root is the process
                // that waits for the children, so it must not run ahead.
                List<int> pids = GetProcessTree(rootPid);
                pids.Reverse();
                foreach (int pid in pids)
                {
                    if (pid != rootPid)
                        SetProcessSuspended(pid, false);
                }
                if (!SetProcessSuspended(rootPid, false))
                    throw new Exception("无法继续构建进程（OpenProcess/NtResumeProcess 失败）。");
            }
        }

        private double ActiveElapsedSeconds()
        {
            if (_progressWatch == null)
                return 0;
            TimeSpan elapsed = _progressWatch.Elapsed - _pausedDuration;
            if (_isPaused && _pausedAt != DateTime.MinValue)
                elapsed -= DateTime.Now - _pausedAt;
            return Math.Max(0, elapsed.TotalSeconds);
        }

        private void BeginProgress()
        {
            _progressRunning = true;
            _progressSucceeded = false;
            _progressWatch = Stopwatch.StartNew();
            _pausedDuration = TimeSpan.Zero;
            _pausedAt = DateTime.MinValue;
            _isPaused = false;
            _pauseButton.Text = "暂停";
            _pauseButton.Enabled = false;
            _progressBar.Visible = true;
            _progressBar.MarqueeAnimationSpeed = 24;
            _progressLabel.Text = "构造中.... 已用时 0 s";
            _progressTimer.Start();
        }

        private void EndProgress(bool succeeded)
        {
            if (!_progressRunning)
                return;
            _progressRunning = false;
            _progressSucceeded = succeeded;
            _progressTimer.Stop();
            _progressWatch.Stop();
            _progressBar.Visible = false;
            _pauseButton.Enabled = false;
            _pauseButton.Text = "暂停";
            _isPaused = false;
            _progressLabel.Text = (succeeded ? "构造完成" : "构造失败")
                + ".... 已用时 " + ((int)Math.Floor(ActiveElapsedSeconds())) + " s";
        }

        private void UpdateProgressDisplay()
        {
            if (!_progressRunning)
                return;
            string seconds = ((int)Math.Floor(ActiveElapsedSeconds())).ToString();
            _progressLabel.Text = (_isPaused ? "已暂停" : "构造中")
                + ".... 已用时 " + seconds + " s";
        }

        private void TogglePause()
        {
            if (_activeProcess == null || !_progressRunning)
                return;
            if (!_isPaused)
            {
                try
                {
                    SetProcessTreePaused(_activeProcess.Id, true);
                    _isPaused = true;
                    _pausedAt = DateTime.Now;
                    _pauseButton.Text = "继续";
                    _progressBar.MarqueeAnimationSpeed = 0;
                    AppendLog("已暂停构建进程树（PID=" + _activeProcess.Id + "），恢复后无损继续。");
                    UpdateProgressDisplay();
                }
                catch (Exception ex)
                {
                    AppendLog("暂停失败: " + ex.Message);
                }
            }
            else
            {
                try
                {
                    SetProcessTreePaused(_activeProcess.Id, false);
                    DateTime now = DateTime.Now;
                    if (_pausedAt != DateTime.MinValue)
                        _pausedDuration += now - _pausedAt;
                    _isPaused = false;
                    _pausedAt = DateTime.MinValue;
                    _pauseButton.Text = "暂停";
                    _progressBar.MarqueeAnimationSpeed = 24;
                    AppendLog("继续构建进程树（PID=" + _activeProcess.Id + "）。");
                    UpdateProgressDisplay();
                }
                catch (Exception ex)
                {
                    AppendLog("继续失败: " + ex.Message);
                }
            }
        }

        private static string Quote(string value)
        {
            return "\"" + value.Replace("\"", "\\\"") + "\"";
        }

        private static Dictionary<string, object> ParseJson(string text)
        {
            try
            {
                JavaScriptSerializer serializer = new JavaScriptSerializer();
                return serializer.DeserializeObject(text) as Dictionary<string, object>;
            }
            catch
            {
                return null;
            }
        }

        private static string JsonString(Dictionary<string, object> data, string key)
        {
            if (data == null || !data.ContainsKey(key))
                return "";
            return Convert.ToString(data[key]);
        }

        private static bool JsonBool(Dictionary<string, object> data, string key)
        {
            if (data == null || !data.ContainsKey(key))
                return false;
            bool value;
            return bool.TryParse(Convert.ToString(data[key]), out value) && value;
        }

        private static string JsonArray(Dictionary<string, object> data, string key)
        {
            if (data == null || !data.ContainsKey(key))
                return "";
            object[] values = data[key] as object[];
            if (values == null)
                return Convert.ToString(data[key]);
            List<string> items = new List<string>();
            foreach (object value in values)
                items.Add(Convert.ToString(value));
            return string.Join(", ", items.ToArray());
        }

        private static bool IsAdministrator()
        {
            try
            {
                using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
                {
                    WindowsPrincipal principal = new WindowsPrincipal(identity);
                    return principal.IsInRole(WindowsBuiltInRole.Administrator);
                }
            }
            catch
            {
                return false;
            }
        }

        private void AppendLog(string text)
        {
            if (string.IsNullOrEmpty(text))
                return;
            _logBox.AppendText("[" + DateTime.Now.ToString("HH:mm:ss") + "] "
                + text.Replace("\n", "\r\n") + "\r\n");
            _logBox.SelectionStart = _logBox.TextLength;
            _logBox.ScrollToCaret();
        }

        private sealed class ProcessResult
        {
            public int ExitCode { get; private set; }
            public string Stdout { get; private set; }
            public string Stderr { get; private set; }

            public ProcessResult(int exitCode, string stdout, string stderr)
            {
                ExitCode = exitCode;
                Stdout = stdout ?? "";
                Stderr = stderr ?? "";
            }
        }
    }
}
