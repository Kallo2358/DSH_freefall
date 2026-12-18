import {resolve} from 'node:path'
import {tmpdir} from 'node:os'
import {pathToFileURL} from 'node:url'
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
const load = name => import(pathToFileURL(resolve(process.argv.slice(2).find(x=>x!=="--live") || 'D:/Deepseek_dsh/resources/app/dsh/node_modules/@deepseek-ai', 'dsh-'+name,'lib/index.js')))
const {FileSystemSkillProvider} = await load('skill-filesystem')
const globalSkill=process.env.TEST_USER_SKILL==='1'
const cwd = globalSkill?tmpdir():process.cwd()
const p = new FileSystemSkillProvider({get(){}}, {signal:new AbortController().signal,invalidate(){}}, {watch:false,dshHome:globalSkill?resolve(process.env.USERPROFILE,'.dsh'):resolve('.dsh-test-home'),agentsHome:resolve('.agents-test-home')})
const list = await p.list({cwd})
const candidate = (list.candidates ?? list).find(x=>x.name==='freefall' && (globalSkill||x.source==='project-dsh'))
assert.ok(candidate)
const skill = await p.get(candidate,{})
assert.equal(skill.invocation.userInvocable,true); assert.equal(skill.invocation.modelInvocable,false)
assert.equal(skill.path,resolve(globalSkill?process.env.USERPROFILE:cwd,'.dsh/skills/freefall/SKILL.md'))
const expectedTools = 'observe run_task task_status tasks act decide point stop set_mode computer desktop_task window input'.split(' ')
for(const tool of expectedTools) assert.ok(skill.content.includes('freefall_'+tool), 'missing in skill: '+tool)
console.log(skill.source,skill.name,skill.invocation,expectedTools.length+' tools referenced')
await p.dispose()
const {Config} = await load('mcp-client')
const config = Config(JSON.parse(readFileSync('freefall.json','utf8')))
console.log(config.transport,config.serverName,config.command,config.args)

if(process.argv.includes('--live')){
  const {apply} = await load('mcp-client')
  const disposers=[], registered=[]
  const ctx={root:{},logger:console,get(){},on(){},inject(){},effect(fn){disposers.push(fn())},
    tools:{register(def){registered.push(def.name);return ()=>{}}}}
  try {
    await apply(ctx,{...config,failOnStartupError:true})
    console.log(registered); assert.equal(registered.length,13)
    for(const name of expectedTools)
      assert.ok(registered.includes('mcp__freefall__freefall_'+name),name)
  } finally {for(const dispose of disposers.reverse()) await dispose?.()}
}
