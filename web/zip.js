const natural=(a,b)=>a.localeCompare(b,'vi',{numeric:true,sensitivity:'base'})
const isPic=n=>/\.(jpe?g|png|webp|avif|gif|bmp)$/i.test(n)
async function archive(file){
 const view=async (i,n)=>new DataView(await file.slice(i,i+n).arrayBuffer())
 const tail=await view(Math.max(0,file.size-65557),65557)
 let i=tail.byteLength-22
 while(i>=0&&(tail.getUint32(i,true)!=0x06054b50||i+22+tail.getUint16(i+20,true)!=tail.byteLength))i--
 if(i<0)throw Error('Tệp ZIP không hợp lệ.')
 const size=tail.getUint32(i+12,true),start=tail.getUint32(i+16,true)
 if(size>33554432||start===4294967295)throw Error('Chưa hỗ trợ ZIP64 hoặc danh mục quá lớn.')
 const d=await view(start,size),u=(j)=>d.getUint16(j,true),v=j=>d.getUint32(j,true),out=[],dec=new TextDecoder()
 for(let p=0;p<size;){
  if(v(p)!==0x02014b50)throw Error('Danh mục ZIP bị lỗi.')
  const name=dec.decode(new Uint8Array(d.buffer,p+46,u(p+28))),method=u(p+10),flags=u(p+8),len=v(p+20),raw=v(p+24),pos=v(p+42)
  p+=46+u(p+28)+u(p+30)+u(p+32)
  if(!isPic(name)||/(^|\/)(__MACOSX\/|\.)/.test(name))continue
  out.push({name,async get(){
   if(flags&1)throw Error('Tệp có mật khẩu.')
   if(raw>67108864||len>67108864)throw Error('Ảnh vượt 64 MiB.')
   const h=await view(pos,30),a=pos+30+h.getUint16(26,true)+h.getUint16(28,true)
   const b=file.slice(a,a+len)
   if(!method)return b
   if(method!==8)throw Error('Kiểu nén chưa hỗ trợ.')
   const reader=b.stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader(),parts=[]
   let total=0
   for(;;){const {value,done}=await reader.read();if(done)break
    if((total+=value.length)>raw){await reader.cancel();throw Error('Ảnh lỗi.')}parts.push(value)}
   if(total!==raw)throw Error('Ảnh bị thiếu dữ liệu.')
   return new Blob(parts)
  }})
 }
 if(!out.length)throw Error('Không tìm thấy ảnh trong ZIP/CBZ.')
 return out.sort((a,b)=>natural(a.name,b.name))
}
