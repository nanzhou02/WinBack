using System;
using System.Globalization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

// All records belong to this demonstration. Nothing is loaded or saved.
internal static class Demo
{
    // Custom-drawn visual with no UI Automation button or InvokePattern.
    private sealed class VisualTarget : FrameworkElement
    {
        protected override void OnRender(DrawingContext dc)
        {
            base.OnRender(dc);
            dc.DrawRoundedRectangle(Ink("#DBEAFE"), new Pen(Ink("#225CAA"), 2),
                new Rect(1, 1, ActualWidth - 2, ActualHeight - 2), 7, 7);
            FormattedText text = new FormattedText("BLUE", CultureInfo.InvariantCulture,
                FlowDirection.LeftToRight, new Typeface("Segoe UI Bold"), 31, Ink("#062E70"),
                VisualTreeHelper.GetDpi(this).PixelsPerDip);
            dc.DrawText(text, new Point((ActualWidth - text.Width) / 2, (ActualHeight - text.Height) / 2));
        }
    }

    private static Brush Ink(string hex)
    {
        return (Brush)new BrushConverter().ConvertFromString(hex);
    }

    private static TextBlock Line(string text, double size, string color, bool bold)
    {
        return new TextBlock {
            Text = text, FontSize = size, Foreground = Ink(color),
            FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal,
            TextWrapping = TextWrapping.Wrap, LineHeight = Math.Ceiling(size * 1.55)
        };
    }

    private static Button ActionButton(string id, string label, bool primary)
    {
        Button button = new Button {
            Content = label, MinWidth = 82, Height = primary ? 40 : 32,
            FontSize = 14, FontWeight = FontWeights.SemiBold,
            Foreground = Ink(primary ? "#064C46" : "#354963"),
            Background = Ink(primary ? "#B9EFE1" : "#F3F6FA"),
            BorderBrush = Ink(primary ? "#6ABEA9" : "#CBD5E1")
        };
        AutomationProperties.SetAutomationId(button, id);
        AutomationProperties.SetName(button, label);
        return button;
    }

    [STAThread]
    public static void Main()
    {
        Application app = new Application();
        Window window = new Window {
            Title = "WinBack Demo", Width = 598, SizeToContent = SizeToContent.Height,
            ResizeMode = ResizeMode.CanMinimize, Background = Ink("#F2F5F9"),
            FontFamily = new FontFamily("Microsoft YaHei UI, Segoe UI"),
            WindowStartupLocation = WindowStartupLocation.CenterScreen,
            UseLayoutRounding = true
        };
        StackPanel body = new StackPanel { Margin = new Thickness(26, 18, 26, 18) };
        window.Content = body;
        body.Children.Add(Line("WinBack   /   本地演示", 13, "#08685C", true));
        body.Children.Add(Line("后台查询测试", 25, "#152A42", true));
        body.Children.Add(Line("只使用虚构记录，关闭窗口后清空。", 14, "#52637A", false));

        StackPanel form = new StackPanel();
        body.Children.Add(new Border {
            Background = Brushes.White, BorderBrush = Ink("#D6DFE9"),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(10),
            Padding = new Thickness(18), Margin = new Thickness(0, 14, 0, 14),
            Child = form
        });
        form.Children.Add(Line("记录编号", 14, "#203754", true));
        DockPanel row = new DockPanel { Margin = new Thickness(0, 7, 0, 8) };
        Button search = ActionButton("Search", "查询", true);
        search.Margin = new Thickness(10, 0, 0, 0);
        DockPanel.SetDock(search, Dock.Right);
        row.Children.Add(search);
        TextBox query = new TextBox {
            Height = 40, MaxLength = 32, FontSize = 16, Padding = new Thickness(9, 0, 9, 0),
            VerticalContentAlignment = VerticalAlignment.Center,
            Foreground = Ink("#12263E"), BorderBrush = Ink("#96A7BA")
        };
        AutomationProperties.SetAutomationId(query, "Query");
        AutomationProperties.SetName(query, "记录编号");
        row.Children.Add(query);
        form.Children.Add(row);
        form.Children.Add(Line("已有记录为 WB-001 和 WB-002。可用 WB-099 测试查无记录。", 13, "#52637A", false));

        DockPanel footer = new DockPanel { Margin = new Thickness(0, 13, 0, 0) };
        Button reset = ActionButton("Reset", "重置", false);
        DockPanel.SetDock(reset, Dock.Right);
        footer.Children.Add(reset);
        TextBlock result = Line("", 17, "#52637A", true);
        result.VerticalAlignment = VerticalAlignment.Center;
        AutomationProperties.SetAutomationId(result, "Result");
        footer.Children.Add(result);
        form.Children.Add(footer);

        Action<string, string> report = delegate(string message, string color) {
            result.Text = message;
            result.Foreground = Ink(color);
            AutomationProperties.SetName(result, message);
        };
        report("等待查询", "#52637A");
        search.Click += delegate {
            string key = query.Text.Trim().ToUpperInvariant();
            if (key == "WB-001" || key == "WB-002")
                report("已找到 " + key, "#096856");
            else
                report(key.Length == 0 ? "请输入记录编号" : "未找到记录", "#944513");
        };
        reset.Click += delegate {
            query.Clear();
            report("等待查询", "#52637A");
        };

        DockPanel visual = new DockPanel { Margin = new Thickness(0, 0, 0, 14) };
        VisualTarget target = new VisualTarget {
            Width = 152, Height = 64, Cursor = System.Windows.Input.Cursors.Hand,
            Margin = new Thickness(0, 0, 16, 0)
        };
        target.MouseLeftButtonUp += delegate { report("BLUE OK", "#096856"); };
        DockPanel.SetDock(target, Dock.Left);
        visual.Children.Add(target);
        StackPanel instructions = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
        instructions.Children.Add(Line("图像识别测试", 15, "#152A42", true));
        instructions.Children.Add(Line("左侧是自绘区域。可在主会话识别文字，在单独授权的子会话测试点击。结果显示在上方。", 13, "#52637A", false));
        visual.Children.Add(instructions);
        body.Children.Add(visual);

        body.Children.Add(Line("如何验证后台操作", 15, "#152A42", true));
        body.Children.Add(Line("1.  保持本窗口打开，切到主会话的 Codex，在工具包目录中发出指令。", 14, "#354963", false));
        TextBlock instruction = Line(
            "只用 WinBack 在后台为 WinBack Demo 的 Query 填入 WB-001，调用 Search，读取 Result。不要切换窗口或模拟键鼠。",
            14, "#12544D", false);
        body.Children.Add(new Border {
            Background = Ink("#DEEFEA"), CornerRadius = new CornerRadius(6),
            Margin = new Thickness(0, 8, 0, 8), Padding = new Thickness(12, 8, 12, 8),
            Child = instruction
        });
        body.Children.Add(Line("2.  在其他应用里继续打字。确认输入未中断，再回来查看“已找到 WB-001”。", 14, "#354963", false));
        app.Run(window);
    }
}
