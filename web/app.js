const $=s=>document.getElementById(s),el=(s,t)=>{let a=document.createElement(s);if(t)a.textContent=t;return a}
const books=new Map(),list=$('list'),pages=$('pages'),seek=$('seek'),ch=$('chapter')
let recent=[],hist=false,active,observer,timer,rev=0,homeY=0
try{recent=JSON.parse(localStorage.lx49||'[]')}catch{}
function label(n){
 const t=n.replace(/^(chương|chapter|chap|ch)(?=[\s._\d-])[\s._-]*/i,'')
 return /^oneshot$/i.test(t)?'Oneshot':/^gallery$/i.test(t)?'Gallery':/^side\s*story/i.test(t)?t:/^\d/.test(t)?'Chương '+t:t
}
function release(a){if(a.url)URL.revokeObjectURL(a.url);a.url=null}
const covers=new IntersectionObserver(entries=>{for(const e of entries){
 let a=e.target;if(!e.isIntersecting||!a.isConnected)continue
 covers.unobserve(a);a.load()
}})
let fav=false,stars=new Set()
try{stars=new Set(JSON.parse(localStorage.lxStars||'[]'))}catch{}
$('fav').onclick=()=>{hist=false;fav=!fav;draw()}
function draw(){
 covers.disconnect();list.querySelectorAll('img').forEach(release);list.replaceChildren()
 $('title').textContent=hist?'Lịch sử đọc':fav?'Đang theo dõi':'Tủ truyện'
 $('history').classList.toggle('active',hist)
 $('history').lastChild.textContent=hist?'Tủ truyện':'Lịch sử'
 $('fav').textContent=fav?'Tất cả':'Theo dõi'
 const q=$('query').value.trim().toLowerCase(),groups=new Map()
 for(const b of hist?recent.map(r=>books.get(r.id)||r):books.values()){
  const series=b.series||b.folder||b.title
  const key=hist?b.id:(b.series?'web/':'local/')+series
  if(fav&&!stars.has(key))continue
  if(!groups.has(key))groups.set(key,{title:series.split('/').pop(),key,items:[]})
  groups.get(key).items.push(b)
 }
 const rows=[...groups.values()]
 if(!hist)rows.sort(byName)
 for(const group of rows){
 const {items,key,title}=group
 if(![title,...items.map(x=>x.title)].some(t=>t.toLowerCase().includes(q)))continue
 items.sort(byName)
 const r=recent.find(x=>items.some(y=>y.id===x.id)),b=items.find(x=>x.id===r?.id)||items[0]
 const card=el('article'),thumb=el('button'),img=el('img')
 card.className='card';thumb.className='card-thumb';img.alt=title;img.loading='lazy';img.src=b.cover||'icon.webp'
 if(b.get){img.load=async()=>{try{let blob=await b.get();if(img.isConnected)img.src=img.url=URL.createObjectURL(blob)}catch{}};covers.observe(img)}
 const open=x=>x.load?read(x):$('files').click()
 thumb.onclick=()=>open(b);thumb.append(img)
 const badge=el('span',b.series?'Online':'Trên máy');badge.className='badge '+(b.series?'badge-end':'badge-ongoing');thumb.append(badge)
 card.append(thumb)
 if(!hist){
 const star=el('button',stars.has(key)?'♥':'♡');star.className='star';star.setAttribute('aria-label','Theo dõi '+title)
 star.onclick=()=>{if(stars.has(key))stars.delete(key);else stars.add(key);try{localStorage.lxStars=JSON.stringify([...stars])}catch{}draw()}
 card.append(star)
 }
 const head=el('button',title);head.className='bookTitle';head.onclick=()=>open(b);card.append(head)
 if(r){const resume=el('button',(b.load?'Đọc tiếp':'Chọn lại tệp')+' · '+b.title+' · Trang '+r.page);resume.className='resume';resume.onclick=()=>open(b);card.append(resume)}
 if(items.length>1){
 const sel=el('select');sel.setAttribute('aria-label','Danh sách chương '+title);sel.add(new Option(items.length+' chương',''))
 items.forEach(x=>sel.add(new Option(x.title,x.id)))
 sel.onchange=()=>{if(sel.value)open(books.get(sel.value));sel.value=''};card.append(sel)
 }
 for(const x of items.slice(-2).reverse()){
 const btn=el('button',items.length===1&&title===x.title?'Đọc ngay':x.title);btn.className='chap';btn.onclick=()=>open(x);card.append(btn)
 }
 list.append(card)
 }
 if(!list.childElementCount){
 let box=el('div');box.className='empty'
 box.append(el('b',q?'Không tìm thấy truyện':hist?'Chưa có lịch sử':fav?'Chưa theo dõi truyện nào':'Tủ truyện đang trống'),el('p',fav?'Nhấn ♡ trên bìa để theo dõi.':'Với truyện trên máy, chọn lại tệp sau khi đóng tab để đọc tiếp.'));list.append(box)
 }
}
$('query').oninput=draw
$('history').onclick=()=>{fav=false;hist=!hist;$('query').value='';draw()}
$('folder').onclick=()=>$('dir').click()
$('open').onclick=()=>$('files').click()
if(!('webkitdirectory' in $('dir')))$('folder').hidden=true
for(const key of ['files','dir'])$(key).onchange=e=>{
 const all=Array.from(e.target.files),added=[],groups=new Map(),art=new Map()
 e.target.value=''
 for(let f of all){
 let path=f.webkitRelativePath||f.name,folder=path.split('/').slice(0,-1).join('/')
 if(/\.(zip|cbz)$/i.test(path)){
 const title=label(f.name.replace(/\.[^.]+$/,''))
 added.push({id:path+'|'+f.size,title,folder,load:()=>archive(f)})
 }else if(isPic(path)){
 if(/^cover\./i.test(f.name)&&folder){art.set(folder,f);continue}
 if(!groups.has(folder))groups.set(folder,[])
 groups.get(folder).push({name:f.name,get:async()=>f})
 }
 }
 for(let [folder,arr] of groups){
 arr.sort((a,b)=>natural(a.name,b.name))
 added.push({id:folder+'|'+arr[0].name+arr.length,title:folder||arr[0].name,folder,load:async()=>arr})
 }
 if(!added.length){$('notice').textContent='Chọn ZIP, CBZ hoặc thư mục có ảnh.';return}
 for(let b of added){
 b.get=async()=>art.get(b.folder)||(await b.load())[0].get()
 books.set(b.id,b)
 }
 fav=false;hist=false;$('notice').textContent='';$('query').value='';draw()
 if(added.length===1)read(added[0])
}
function stop(){clearInterval(timer);timer=null;$('auto').textContent='Tự cuộn'}
function clearPages(){
 stop();observer?.disconnect();for(let f of pages.children)release(f)
 pages.replaceChildren();$('reader').classList.remove('hide')
}
async function read(b){
 const token=++rev
 $('notice').textContent='Đang mở…'
 let arr
 try{arr=await b.load()}catch(e){if(token===rev){if(active)closeReader();$('notice').textContent=e.message}return}
 if(token!==rev)return
 if(!active){homeY=scrollY;history.pushState({reader:true},'','#doc')}
 active=b;clearPages();$('notice').textContent='';$('home').hidden=true;$('reader').hidden=false
 const order=[...books.values()].filter(x=>x.series===b.series&&x.folder===b.folder).sort(byName)
 ch.replaceChildren(...order.map(x=>new Option(x.title,x.id)));ch.value=b.id
 $('prev').disabled=ch.selectedIndex===0;$('next').disabled=ch.selectedIndex===order.length-1
 seek.max=arr.length
 observer=new IntersectionObserver(entries=>{for(let {target:f,isIntersecting:on} of entries){
 if(!f.isConnected||rev!==token)continue
 if(on){f.show()}else if(f.url&&f.firstChild?.naturalHeight){
 f.style.aspectRatio=f.firstChild.naturalWidth+'/'+f.firstChild.naturalHeight
 release(f);f.replaceChildren()
 }
 }},{rootMargin:'700px 0px'})
 arr.forEach((item,i)=>{
 const f=el('figure');f.style.aspectRatio='2/3';f.dataset.page=i+1
 f.show=async()=>{
 if(f.url||f.busy)return
 f.busy=true
 try{
 let blob=await item.get();if(!f.isConnected||token!==rev)return
 const img=new Image();img.alt='Trang '+(i+1)
 img.onload=()=>{f.style.aspectRatio=img.naturalWidth+'/'+img.naturalHeight}
 img.onerror=()=>{f.textContent='Lỗi ảnh trang '+(i+1)}
 img.src=f.url=URL.createObjectURL(blob);f.replaceChildren(img)
 }catch(e){f.textContent=e.message}finally{f.busy=false}
 }
 pages.append(f);observer.observe(f)
 })
 jump(Math.min(arr.length,recent.find(r=>r.id===b.id)?.page||1))
}
function jump(n){let f=pages.children[n-1];if(f){scrollTo(0,f.offsetTop-62);remember(n)}}
function remember(page){
 seek.value=page;$('count').textContent=page+' / '+seek.max
 if(recent[0]?.id===active.id&&recent[0].page===page)return
 recent=[{id:active.id,title:active.title,series:active.series,folder:active.folder,page},...recent.filter(x=>x.id!==active.id)].slice(0,200)
 try{localStorage.lx49=JSON.stringify(recent)}catch{}
}
addEventListener('scroll',()=>{
 if(!active)return
 const f=document.elementFromPoint(innerWidth/2,Math.min(innerHeight*.38,250))?.closest('figure')
 if(f)remember(+f.dataset.page)
},{passive:true})
seek.oninput=()=>jump(+seek.value)
ch.onchange=()=>read(books.get(ch.value))
$('prev').onclick=()=>read(books.get(ch.options[ch.selectedIndex-1].value))
$('next').onclick=()=>read(books.get(ch.options[ch.selectedIndex+1].value))
$('auto').onclick=()=>{if(timer)return stop();$('auto').textContent='Dừng';timer=setInterval(()=>{scrollBy(0,1);if(innerHeight+scrollY>=document.documentElement.scrollHeight-1)stop()},28)}
pages.onclick=()=>$('reader').classList.toggle('hide')
function closeReader(){rev++;clearPages();active=null;$('reader').hidden=true;$('home').hidden=false;draw();scrollTo(0,homeY)}
$('back').onclick=()=>history.back()
onpopstate=()=>{if(active)closeReader()}
draw()
sync()
