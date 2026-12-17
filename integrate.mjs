import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import {createRequire} from 'node:module'
const require=createRequire(import.meta.url)
const yaml=require('D:/Deepseek_dsh/resources/app/dsh/node_modules/yaml')
const home=path.join(os.homedir(),'.dsh')
const file=path.join(home,'profiles/desktop/cordis.patch.yml')
const skill=path.join(home,'skills/freefall')
const src='.dsh/skills/freefall/SKILL.md'
const config=JSON.parse(fs.readFileSync('freefall.json','utf8'))
if(!fs.existsSync(config.command)||!fs.existsSync(config.args.at(-1)))throw Error('Missing runtime')
const old=fs.readFileSync(file,'utf8')
const items=yaml.parse(old)
const id='mcp-freefall'
const entry={id,name:'@deepseek-ai/dsh-mcp-client',config}

let foundIndex=-1
let current=null
for(let i=0;i<items.length;i++){
  const block=items[i]
  const list=Array.isArray(block?.insert)?block.insert:[block]
  const hit=list.find(p=>p?.id===id||p?.config?.serverName==='freefall')
  if(hit){foundIndex=i;current=hit;break}
}

let updated=old
let changedMcp=false
if(!current){
  updated=old.trimEnd()+'\n'+yaml.stringify([{insert:[entry]}])
  changedMcp=true
}else if(JSON.stringify(current)!==JSON.stringify(entry)){
  if(current.id!==id)throw Error('Conflicting MCP entry: '+current.id)
  const block=items[foundIndex]
  if(Array.isArray(block.insert)){
    block.insert=block.insert.map(p=>p?.id===id?entry:p)
  }else{
    items[foundIndex]=entry
  }
  updated=yaml.stringify(items)
  changedMcp=true
}

if(yaml.parse(updated).length!==items.length+(current?0:1))throw Error('Patch parse error')
const marker=path.join(skill,'.dhs-freefall')
if(fs.existsSync(skill)&&!fs.existsSync(marker))throw Error('Existing unmanaged skill')

if(process.argv.includes('--apply')){
  if(changedMcp){
    const backup=file+'.bak-freefall-'+Date.now()
    fs.copyFileSync(file,backup,fs.constants.COPYFILE_EXCL)
    console.log('Backup',backup)
    if(fs.readFileSync(file,'utf8')!==old)throw Error('Profile changed')
    fs.writeFileSync(file,updated)
  }
  fs.mkdirSync(skill,{recursive:true})
  fs.writeFileSync(marker,'DHS_freefall')
  for(const name of ['SKILL.md','bridge.mjs'])fs.copyFileSync(path.join(path.dirname(src),name),path.join(skill,name))
  console.log(changedMcp?'Updated desktop MCP and user skill':'Installed desktop MCP and user skill')
}else console.log(changedMcp?(current?'Ready to update MCP':'Ready to install'):'MCP configured')

const instructions=path.join(home,'AGENTS.md')
const rule=fs.readFileSync('desktop-rule.md','utf8').trim()
const previous=fs.existsSync(instructions)?fs.readFileSync(instructions,'utf8'):''
const legacy=[
  '用户直接要求操控电脑、控制桌面、查看指定窗口、点击界面或在应用中输入时，自动使用 freefall 技能，无需用户说出技能名称或命令。仅说“操控我电脑”时，先问要在哪个窗口做什么，不截图、不输入。明确的实际操作请求按 Windows 直接控制流程处理，查看只截图，预演只模拟。单纯咨询、引用示例或编程任务不触发桌面操作。保留每步本机确认。',
  '明确要求可见的电脑操控时，先用 mcp__freefall__freefall_window(title="") 观察主屏，再用 mcp__freefall__freefall_input(token,line) 实际点击、输入，每步重新观察。通过任务栏或开始菜单切换应用。禁止用 shell、脚本、文件工具或后台命令代替界面操作及窗口查找。若用户限定仅查看某窗口则只用其标题，失败时请用户将其置前，不扩大截图范围。无法读图时停止并说明。',
  '“操控我电脑”默认要求真实可见的鼠标键盘操作。即使只需创建文本，也先调用 freefall_window，再逐步用 freefall_input 点击开始菜单、打开记事本、新建空白标签页、点击编辑区、输入正文、通过另存为窗口选择桌面并保存。保护现有标签和文件，遇到覆盖提示停止。不直接写文件，不模拟进度，不查源码。主屏输入已返回新画面和令牌，直接据此继续。两次失败后停止并说明。',
  '用户明确要求操控电脑且任务清楚时，第一步直接调用 mcp__freefall__freefall_window(title="")，不加载技能、不列计划。限定单窗口时只传该窗口标题。按图用 mcp__freefall__freefall_input(token,line,then) 真实操作，line 如 click 100 80。同一前台窗口可用 then 连续点击后输入或输入后按键，切换窗口则逐步操作。每步保留确认，主屏输入返回下一帧和新令牌。按 completed 数量判断进度。用开始菜单、记事本新标签和另存为创建文本。禁止代写文件、裁图、执行命令或搜源码。看不清、取消、同名冲突或连续两次失败时停止说明。只要求查看则不输入，目标不清先询问。',
  '编程、代码/文件处理，或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务，优先用专用工具，不要调用 Freefall。只有用户明确要求操控电脑桌面或通过图形界面键鼠操作软件且目标清楚时，直接调用一次 mcp__freefall__freefall_desktop_task(task="完整任务要求")，不加载技能、不列长计划，由 Freefall 一次中文确认后开启整屏提示边框在本机连续完成（仅高风险操作二次确认，随时动鼠标或双击 Esc 接管），禁止改用命令或代写文件。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/error 时直接向用户说明。',
  '编程、代码/文件处理，或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务，优先用专用工具，不要调用 Freefall。只有用户明确要求操控电脑桌面或通过图形界面键鼠操作软件且目标清楚时，直接调用一次 mcp__freefall__freefall_desktop_task(task="完整任务要求")，不加载技能、不列长计划，由 Freefall 一次中文确认后开启整屏提示边框在本机连续完成（仅高风险操作二次确认；用户动鼠标/键盘时自动礼让，停手后自动继续；双击 Esc 或点停止按钮彻底终止），禁止改用命令或代写文件。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/error 时直接向用户说明。',
  '编程、代码/文件处理，或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务，优先用专用工具，不要调用 Freefall。只有用户明确要求操控电脑桌面或通过图形界面键鼠操作软件且目标清楚时，直接调用一次 mcp__freefall__freefall_desktop_task(task="完整任务要求")，不加载技能、不列长计划，由 Freefall 一次中文确认后开启整屏提示边框在本机连续完成（仅高风险操作二次确认；用户动鼠标/键盘时自动礼让，停手后自动继续；双击 Esc 或点停止按钮彻底终止），禁止改用命令或代写文件。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/stuck/error 时直接向用户说明，不要静默重复重试。',
]
const cleanedLines=previous
  .split(/\r?\n/)
  .map(l=>l.trimEnd())
  .filter(line=>line.trim()!==''&&!legacy.includes(line.trim())&&!/^桌面新建文本并写入内容的任务优先直接调用 mcp__freefall__freefall_desktop_text\(text,name\)/.test(line.trim()))
const missing=rule.split(/\r?\n/).filter(l=>l.trim()&&!cleanedLines.includes(l.trim()))
const nextAgents=[...cleanedLines,...missing].join('\n')+(cleanedLines.length||missing.length?'\n':'')
if(process.argv.includes('--apply')&&nextAgents!==previous){
  if(previous) fs.copyFileSync(instructions,instructions+'.bak-freefall-'+Date.now(),fs.constants.COPYFILE_EXCL)
  fs.writeFileSync(instructions,nextAgents)
  console.log('Updated user AGENTS.md')
}
