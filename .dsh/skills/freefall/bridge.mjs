import {spawn} from 'node:child_process'
import {createInterface} from 'node:readline'
import {setTimeout as sleep} from 'node:timers/promises'
import {existsSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
const local=fileURLToPath(new URL('./venv/Scripts/freefall.exe',import.meta.url))
const [op='check',arg,json='{}']=process.argv.slice(2)
const child=spawn(process.env.FREEFALL_BIN || (existsSync(local)?local:'freefall'),['mcp'],{stdio:['pipe','pipe','inherit']})
const pending=new Map()
let seq=0, failure
function fail(error){
  failure=error
  for(const cb of pending.values()) cb({error})
}
child.on('error',fail)
child.stdin.on('error',fail)
child.on('close',code=>fail(new Error('MCP closed '+code)))
createInterface({input:child.stdout}).on('line',line=>{
  try {const msg=JSON.parse(line);pending.get(msg.id)?.(msg)}
  catch {fail(new Error('Invalid MCP stdout'))}
})
function send(msg){child.stdin.write(JSON.stringify({jsonrpc:'2.0',...msg})+'\n')}
function rpc(method,params){
  if(failure) throw failure
  return new Promise((resolve,reject)=>{
    const id=++seq
    const timer=setTimeout(()=>pending.get(id)?.({error:{message:method+' timeout'}}),60000)
    pending.set(id,({error,result})=>{
      clearTimeout(timer);pending.delete(id)
      if(error) reject(new Error(error.message));else resolve(result)
    })
    send({method,id,params})
  })
}
const print=x=>console.log(JSON.stringify(x))
async function call(name,args){
  if(!/^freefall_\w+$/.test(name)) throw Error('Expected freefall_* tool')
  const r=await rpc('tools/call',{name,arguments:args})
  if(r.isError) throw Error(JSON.stringify(r.content))
  let data=r.structuredContent??r.content?.[0]?.text??r
  if(typeof data==='string'){try{data=JSON.parse(data)}catch{}}
  print(data)
  return data
}
try{
  await rpc('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'dsh-freefall',version:'1.0'}})
  send({method:'notifications/initialized'})
  if(op==='stop') await call('freefall_stop',{})
  else if(op==='call') await call(arg,JSON.parse(json))
  else {
    const {tools}=await rpc('tools/list',{})
    if(op==='check') print(tools)
    else {
      if(!['run','drive'].includes(op)||!arg?.trim()) throw Error('Expected run or drive and a goal')
      const status=tools.find(t=>t.name==='freefall_task_status')
      if(!status) throw Error('Missing freefall_task_status')
      const key=status.inputSchema.required?.[0]??'task_id'
      const task=await call('freefall_run_task',{text:arg,mode:op==='run'?'dry-run':'drive',decider:process.env.FREEFALL_DECIDER||undefined,provider:process.env.FREEFALL_PROVIDER||undefined})
      const id=task.task_id??task.id??task.task?.id
      if(id==null) throw Error('Task id unavailable. Check printed result before retrying')
      for(let i=0;i<120;i++){
        await sleep(1000)
        const s=await call(status.name,{[key]:id})
        const state=s.task??s
        if(state.outcome==="needs_input"||state.outcome==="completed"||state.outcome==="stopped"||state.done===true||/^(done|complete|completed|success|succeeded|failed|error|cancelled|canceled|stopped|finished)$/i.test(state.status??state.state)) break
        if(i===119) throw Error('Polling ended without confirmed completion')
      }
    }
  }
}catch(e){console.error(e.message);process.exitCode=1}
finally{child.stdin.end();setTimeout(()=>child.kill(),1500).unref()}

