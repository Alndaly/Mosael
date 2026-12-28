"use client"

import * as React from "react"
import * as ContextMenuPrimitive from "@radix-ui/react-context-menu"
import { Check, ChevronRight, Circle } from "lucide-react"

import { FLOATING_SURFACE, FLOATING_MOTION, MENU_ITEM, MENU_SEPARATOR, MENU_WIDTH, FLOATING_COLLISION_PADDING } from "./floating"

import { cn } from "@/lib/utils"
import { HintScopeReset, useChromeLayer } from "./tooltip"

const ContextMenu = ContextMenuPrimitive.Root

const ContextMenuTrigger = ContextMenuPrimitive.Trigger

const ContextMenuGroup = ContextMenuPrimitive.Group

const ContextMenuPortal = ContextMenuPrimitive.Portal

const ContextMenuSub = ContextMenuPrimitive.Sub

const ContextMenuRadioGroup = ContextMenuPrimitive.RadioGroup

const ContextMenuSubTrigger = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.SubTrigger>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.SubTrigger> & {
    inset?: boolean
  }
>(({ className, inset, children, ...props }, ref) => (
  <ContextMenuPrimitive.SubTrigger
    ref={ref}
    className={cn(
      MENU_ITEM, "data-[state=open]:bg-secondary",
      inset && "pl-8",
      className
    )}
    {...props}
  >
    {children}
    <ChevronRight className="ml-auto !size-3.5 text-muted-foreground" />
  </ContextMenuPrimitive.SubTrigger>
))
ContextMenuSubTrigger.displayName = ContextMenuPrimitive.SubTrigger.displayName

const ContextMenuSubContent = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.SubContent>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.SubContent>
>(({ className, children, ...props }, ref) => {
  const chromeLayer = useChromeLayer()
  return (
  // **必须和 Content 一样套 Portal**。不套的话子菜单渲染成父菜单的 DOM 子节点,落在同一个
  // dismissable layer 里 —— 点子项时那一层先把自己关了,`onSelect` 再也没机会跑:菜单收起来了,
  // 而什么都没发生。「移到分组点了没反应」就是这么来的,而同一个菜单里的「重命名」是好的,
  // 因为它不在子层里。
  <ContextMenuPrimitive.Portal>
    <ContextMenuPrimitive.SubContent
      ref={ref}
      {...chromeLayer}
      collisionPadding={FLOATING_COLLISION_PADDING}
      className={cn(
        FLOATING_SURFACE, FLOATING_MOTION, MENU_WIDTH,
        "z-50 max-h-[var(--radix-context-menu-content-available-height)] overflow-y-auto p-1.5",
        className
      )}
      {...props}
    >
      <HintScopeReset>{children}</HintScopeReset>
    </ContextMenuPrimitive.SubContent>
  </ContextMenuPrimitive.Portal>
  )
})
ContextMenuSubContent.displayName = ContextMenuPrimitive.SubContent.displayName

const ContextMenuContent = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.Content>
>(({ className, children, onCloseAutoFocus, ...props }, ref) => {
  //: 从外壳里开出来的:抬到外壳之上、也算外壳(见 useChromeLayer)
  const chromeLayer = useChromeLayer()
  return (
  <ContextMenuPrimitive.Portal>
    <ContextMenuPrimitive.Content
      ref={ref}
      {...chromeLayer}
      collisionPadding={FLOATING_COLLISION_PADDING}
      onCloseAutoFocus={(event) => {
        onCloseAutoFocus?.(event)
        //: 菜单关掉后才轮到「还焦点」(Radix 在卸载后的下一个任务里做)。这时焦点已经不在 body 上,说明点的那一项
        //: 自己把焦点放到了该去的地方(切到详情、停到某一节的标题),不再抢回打开菜单前的元素 —— 那个元素常常已经
        //: 随视图切换卸载了,抢回去只会落到弹窗的第一颗按钮上。
        if (document.activeElement && document.activeElement !== document.body) event.preventDefault()
      }}
      className={cn(
        // 宽度规则和点按钮弹出的菜单同一份(MENU_WIDTH):调用方不写宽度。
        FLOATING_SURFACE, FLOATING_MOTION, MENU_WIDTH,
        "z-50 max-h-[var(--radix-context-menu-content-available-height)] overflow-y-auto overflow-x-hidden p-1.5",
        className
      )}
      {...props}
    >
      <HintScopeReset>{children}</HintScopeReset>
    </ContextMenuPrimitive.Content>
  </ContextMenuPrimitive.Portal>
  )
})
ContextMenuContent.displayName = ContextMenuPrimitive.Content.displayName

const ContextMenuItem = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.Item>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.Item> & {
    inset?: boolean
  }
>(({ className, inset, ...props }, ref) => (
  <ContextMenuPrimitive.Item
    ref={ref}
    className={cn(
      // Shared menu metrics apply to regular, checked and nested actions.
      MENU_ITEM,
      inset && "pl-8",
      className
    )}
    {...props}
  />
))
ContextMenuItem.displayName = ContextMenuPrimitive.Item.displayName

const ContextMenuCheckboxItem = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.CheckboxItem>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.CheckboxItem>
>(({ className, children, checked, ...props }, ref) => (
  <ContextMenuPrimitive.CheckboxItem
    ref={ref}
    className={cn(
      MENU_ITEM, "pl-8",
      className
    )}
    checked={checked}
    {...props}
  >
    <span className="absolute left-2 flex h-3.5 w-3.5 items-center justify-center">
      <ContextMenuPrimitive.ItemIndicator>
        <Check className="h-3.5 w-3.5" />
      </ContextMenuPrimitive.ItemIndicator>
    </span>
    {children}
  </ContextMenuPrimitive.CheckboxItem>
))
ContextMenuCheckboxItem.displayName =
  ContextMenuPrimitive.CheckboxItem.displayName

const ContextMenuRadioItem = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.RadioItem>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.RadioItem>
>(({ className, children, ...props }, ref) => (
  <ContextMenuPrimitive.RadioItem
    ref={ref}
    className={cn(
      MENU_ITEM, "pl-8",
      className
    )}
    {...props}
  >
    <span className="absolute left-2 flex h-3.5 w-3.5 items-center justify-center">
      <ContextMenuPrimitive.ItemIndicator>
        <Circle className="!size-2 fill-current" />
      </ContextMenuPrimitive.ItemIndicator>
    </span>
    {children}
  </ContextMenuPrimitive.RadioItem>
))
ContextMenuRadioItem.displayName = ContextMenuPrimitive.RadioItem.displayName

const ContextMenuLabel = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.Label>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.Label> & {
    inset?: boolean
  }
>(({ className, inset, ...props }, ref) => (
  <ContextMenuPrimitive.Label
    ref={ref}
    className={cn(
      "px-2 py-1 text-ui-xs font-medium text-muted-foreground",
      inset && "pl-8",
      className
    )}
    {...props}
  />
))
ContextMenuLabel.displayName = ContextMenuPrimitive.Label.displayName

const ContextMenuSeparator = React.forwardRef<
  React.ElementRef<typeof ContextMenuPrimitive.Separator>,
  React.ComponentPropsWithoutRef<typeof ContextMenuPrimitive.Separator>
>(({ className, ...props }, ref) => (
  <ContextMenuPrimitive.Separator
    ref={ref}
    className={cn(MENU_SEPARATOR, className)}
    {...props}
  />
))
ContextMenuSeparator.displayName = ContextMenuPrimitive.Separator.displayName

const ContextMenuShortcut = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLSpanElement>) => {
  return (
    <span
      className={cn(
        "ml-auto pl-4 text-ui-xs tabular-nums tracking-wide text-muted-foreground",
        className
      )}
      {...props}
    />
  )
}
ContextMenuShortcut.displayName = "ContextMenuShortcut"

/**
 * 用键盘打开右键菜单:Shift+F10 和菜单键(`ContextMenu`)。Windows / Linux 上浏览器自己会发一个 `contextmenu`;macOS 上
 * 没有这个习惯 —— 桌面版主要跑在 macOS 上,键盘用户就打不开卡片的右键菜单。
 *
 * 挂在 `ContextMenuTrigger asChild` 的那个子元素的 `onKeyDown` 上:在它(或它里面拿着焦点的按钮)上按下这两个键,就在它
 * 身上补发一个 `contextmenu`,菜单开在它左上角往里一点的地方。拦下了按键的默认动作,浏览器不再另发一个;真发了也只是
 * 再「打开」一次(Radix 的右键菜单不是开关),不会开了又关。
 */
function openContextMenuFromKeyboard(event: React.KeyboardEvent<HTMLElement>): void {
  if (event.key !== "ContextMenu" && !(event.key === "F10" && event.shiftKey)) return
  event.preventDefault()
  const target = event.currentTarget
  const box = target.getBoundingClientRect()
  target.dispatchEvent(new MouseEvent("contextmenu", {
    bubbles: true,
    cancelable: true,
    clientX: box.left + Math.min(box.width / 2, 24),
    clientY: box.top + Math.min(box.height / 2, 24),
  }))
}

export {
  openContextMenuFromKeyboard,
  ContextMenu,
  ContextMenuTrigger,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuCheckboxItem,
  ContextMenuRadioItem,
  ContextMenuLabel,
  ContextMenuSeparator,
  ContextMenuShortcut,
  ContextMenuGroup,
  ContextMenuPortal,
  ContextMenuSub,
  ContextMenuSubContent,
  ContextMenuSubTrigger,
  ContextMenuRadioGroup,
}
