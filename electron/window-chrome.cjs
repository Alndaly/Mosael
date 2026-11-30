"use strict";

// The traffic lights are 12pt tall. Keep their center on the toolbar centerline.
// The shared-constants contract also checks the renderer and embedded browser.
const WINDOW_CHROME_HEIGHT = 56;
const TRAFFIC_LIGHT_POSITION = { x: 14, y: (WINDOW_CHROME_HEIGHT - 12) / 2 };
//: Windows / Linux 的原生最小化 / 最大化 / 关闭是画在页面**上面**的一层,盖住多少就看不到多少。
//: 它只要 56px 就会把顶栏最底下那条 1px 分割线一起盖掉,于是右上角三颗按钮下面缺一截线。
//: 让叠层矮 1px,那条 border-b 正好从它下面露出来;控件本身只上移 0.5px。
const TITLE_BAR_OVERLAY_HEIGHT = WINDOW_CHROME_HEIGHT - 1;
module.exports = { WINDOW_CHROME_HEIGHT, TITLE_BAR_OVERLAY_HEIGHT, TRAFFIC_LIGHT_POSITION };
