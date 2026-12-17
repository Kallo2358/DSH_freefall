import cp from 'node:child_process'
import {syncBuiltinESMExports} from 'node:module'
import {EventEmitter} from 'node:events'
import {PassThrough} from 'node:stream'
import assert from 'node:assert/strict'
const child=Object.assign(new EventEmitter(),{stdin:new PassThrough(),stdout:new PassThrough(),kill(){}})
cp.spawn=()=>child
syncBuiltinESMExports()
let polled=false
child.stdin.on('data',line=>{
 const {id,method,params}=JSON.parse(line)
 if(!id)return
 let result={}
 if(method==='tools/list')result={tools:[{name:'freefall_task_status',inputSchema:{required:['id']}}]}
 if(method==='tools/call'){
   const start=params.name==='freefall_run_task'
   if(start){assert.equal(params.arguments.mode,'dry-run');assert.equal(params.arguments.text,'hello')}
   else {assert.equal(params.arguments.id,'demo');polled=true}
   result={content:[{type:'text',text:JSON.stringify(start?{task_id:'demo'}:{status:'done'})}]}
 }
 child.stdout.write(JSON.stringify({id,result})+'\n')
})
process.argv=[process.execPath,'bridge','run','hello']
await import('./.dsh/skills/freefall/bridge.mjs')
assert.ok(polled)
