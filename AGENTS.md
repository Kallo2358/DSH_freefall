当用户消息以独立的 /freefall 开头且作为普通文本送达时，读取 .dsh/skills/freefall/SKILL.md 并按其正文处理余下参数。不要把用户输入作为脚本执行。
只要用户明确要求「操控我电脑 / 用鼠键操作界面 / 不要用某 MCP」，无论是否存在其他专用 MCP，都必须由你自己直接调用 mcp__freefall__freefall_computer 像 Claude Computer Use 一样真实、流畅地看屏并批量操作图形界面（不要把任务甩给 freefall_desktop_task 盲跑，更严禁写脚本、跑后台命令、代写文件或打开终端/Blender Python 控制台跑代码偷懒）：
1. 若属于 Blender 建模或陌生软件等复杂任务，先用网页搜索/获取快速学透纯 GUI 操作步骤再动手；简单任务直接调用 freefall_computer 观察并开干。
2. 像熟练人类一样思考与操作：每轮把确定的连贯动作打包进一次 freefall_computer(goal="任务", phase="当前阶段", actions=[...])（支持 focus/open/ime/click/double_click/right_click/move/drag/scroll/type/key/wait，坐标为 0-1000 网格或 UIA #N 控件编号，小按钮可附 zoom=[x,y,w,h] 局部放大）；遇到需要看新弹出菜单或核对画面变化的节点再结束本轮 batch 看新截图；每次拿到新截图先核对结果，若点偏或未生效立刻灵活换方法（例如右键/菜单/右侧属性栏），绝不机械死循环重复失败动作；在 Blender 中点左上空白视口 (200,260) 关启动页并优先用 ime en + 真实视口/菜单/属性栏操作。
3. 只需任务首次操作弹窗一次确认，之后全程无中途确认框；用户动鼠标自动礼让恢复，双击 Esc 或点停止按钮立即结束。亲眼在截图验证全部完成后调用 freefall_computer(done="简短中文总结") 释放鼠标与边框；若返回 stopped_by_user/cancelled/error，立即停手如实向用户说明，不要静默重试。
只有在用户未要求操控电脑时，编程/文件处理或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务才优先用专用工具，不要误触发 Freefall。只要求查看屏幕时调用 freefall_computer(actions=[]) 且不输入。
