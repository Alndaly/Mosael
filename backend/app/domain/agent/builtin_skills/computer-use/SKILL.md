---
name: computer-use
description: "操作这台电脑(点别的 App、看屏幕、在桌面上做事)的做法:只用 computer_desktop_* 工具,按目标挑无障碍树、OCR 文字框还是截图像素,每一步都确认结果。用户让你操作别的 App 或看屏幕时,先读它。"
metadata:
  mosael-title: "操作这台电脑"
---

# 操作这台电脑

## 只用桌面工具

用 `computer_desktop_*` 工具(按需加载,先 `capability_search` 找)。**绝不**拿 `run_host_code`、AppleScript、
`screencapture` 之类代替 —— 它们绕过了确认卡、急停(⌘⇧Esc)和「正在操作这台电脑」的提示,用户既看不到你在做什么,
也停不下来。

## 先找窗口,再挑感知通道

先 `computer_desktop_windows` 找到目标窗口,再按目标挑:

1. **有语义的控件**(按钮、菜单、输入框、列表项)走 `computer_desktop_accessibility`(无障碍树),用它给的元素去点。
   元素令牌是一次性的,点完要再看一次才有新的。
2. 树里**没有目标**(画布、游戏、投屏 / 镜像的手机、网页里画出来的东西、自绘界面)就**立刻**换路子,别在树里反复翻:
   - `computer_desktop_ocr` 给文字框:每个框是这张截图里的像素(左上角原点,x / y / width / height)。
     点**框的中心**,并把同一个 `capture_id` 交给 `computer_desktop_click`(scale 1)。
   - 没有字的目标(图标、拖动条)看截图像素,同样带上那张截图的 `capture_id`。
3. 看不见图的模型(系统提示里会写明)只能用 1 和 2 里的文字通道,不要靠截图判断画面。

## 每一步都确认

做完一步用 `computer_desktop_verify`,或再看一眼(树 / 文字框 / 截图),确认界面真的变了。
没变化就换一条路(换通道、换目标、先聚焦窗口),**不要原样重试**同一个动作。
