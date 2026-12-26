# 键鼠辅助与文本拖放使用指南

本次检查中，Xfce 的五项键鼠辅助开关均未勾选，FLTK 的文本拖放沿用默认设置。检查只切换了页面，未更改设置。

## Xfce 的键盘和鼠标辅助

打开 **Accessibility**，根据遇到的操作困难查看相应页面。建议一次只试一项，方便判断效果。

| 遇到的问题 | 页面 | 英文选项 | 实测状态 |
| --- | --- | --- | --- |
| 难以同时按住组合键 | Keyboard | Use sticky keys | 未勾选 |
| 容易误触按键，想按住一段时间才生效 | Keyboard | Use slow keys | 未勾选 |
| 一次按键经常被识别成多次 | Keyboard | Use bounce keys | 未勾选 |
| 想用数字小键盘移动指针 | Mouse | Use mouse emulation | 未勾选 |
| 经常找不到指针，希望按键时提示位置 | Mouse | Show location of pointer on keypress | 未勾选 |

## FLTK 的文本拖放

在 **FLTK Options → Drag And Drop Options** 查看 **Allow dragging Text**。其标识为 `OPTION_DND_TEXT`。

本次看到 System 和 User 均为 `default`，页面注明默认开启。该项控制能否从 FLTK 文本框拖出选中的文字。即使关闭，从其他应用拖入文本仍可能可用。
