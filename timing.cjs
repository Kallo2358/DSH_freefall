const fs=require('fs'),z=require('zlib')
const s=z.zstdDecompressSync(fs.readFileSync(process.argv[2])).toString()
if(!s.includes('操控电脑桌面创建文本文件'))process.exit()
for(const {time,type,data} of s.trim().split('\n').map(JSON.parse).slice(-32))console.log(new Date(time).toISOString().slice(11,23),type,data.name||'',data.message?.isError||'',data.message?.stopReason||'')
for(const r of s.trim().split("\n").map(JSON.parse).slice(-24))if(r.type==="tool/call"&&r.data.name==="pwsh")console.log(JSON.parse(r.data.arguments).description?.slice(0,120))
for(const r of s.trim().split("\n").map(JSON.parse).slice(-24))if(r.type==="tool/result"&&r.data.message?.isError)console.log(r.data.message.content[0].text.slice(0,100))
for(const r of s.trim().split("\n").map(JSON.parse).slice(-28))if(r.type==="tool/result"){try{const {injected,reason,error}=JSON.parse(r.data.message.content[0].text);console.log(r.seq,injected,reason,error)}catch{}}
