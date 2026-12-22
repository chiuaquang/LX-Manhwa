const repo='chiuaquang/LX-Manhwa'
const byName=(a,b)=>natural(a.title,b.title)
function online(tree,sha){
 const root='https://raw.githubusercontent.com/'+repo+'/'+sha+'/'
 const url=p=>root+p.split('/').map(encodeURIComponent).join('/')
 const covers=new Map(),pics=new Map(),out=[]
 for(const entry of tree){
  const p=entry.path
  if(entry.type!=='blob'||!p.startsWith('comics/')||p.split('/').some(n=>n.startsWith('.')))continue
  const parts=p.split('/'),file=parts.pop(),series=parts[1]||file.replace(/\.[^.]+$/,'')
  if(/^cover\./i.test(file)&&isPic(file)){covers.set(series,url(p));continue}
  const get=async()=>{const res=await fetch(url(p));if(!res.ok)throw Error('Không tải được '+file);return res.blob()}
  if(/\.(zip|cbz)$/i.test(file)){
    out.push({id:'web/'+p,series,title:label(file.replace(/\.[^.]+$/,'')),load:async()=>archive(await get())})
  }else if(isPic(file)){
    const key=parts.join('/')
    if(!pics.has(key))pics.set(key,{series,pages:[],title:parts.length>2?label(parts.at(-1)):'Oneshot'})
    pics.get(key).pages.push({name:file,get,url:url(p)})
  }
 }
 for(const [key,b] of pics){
  const pages=b.pages.sort((a,b)=>natural(a.name,b.name))
  out.push({id:'web/'+key,series:b.series,title:b.title,cover:pages[0].url,load:async()=>pages})
 }
 return out.map(b=>({...b,cover:covers.get(b.series)||b.cover}))
}
async function sync(){
 const note=$('sync')
 try{
  const res=await fetch('https://api.github.com/repos/'+repo+'/git/trees/main?recursive=1')
  if(!res.ok)throw Error()
  const data=await res.json()
  const added=online(data.tree,data.sha)
  for(const b of added)books.set(b.id,b)
  note.textContent=data.truncated?'Danh sách GitHub bị giới hạn.':added.length?'Đã tải '+added.length+' chương từ GitHub.':'Kho công khai chưa có chương. Bạn có thể mở truyện trên máy.'
  if(!active)draw()
 }catch{note.textContent='Không tải được kho GitHub. Bạn vẫn có thể mở truyện trên máy.'}
}
