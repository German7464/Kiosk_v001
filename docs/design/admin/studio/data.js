Object.assign(paths,{
  eye:"M2 12Q12 -3 22 12Q12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  hide:"M3 3l18 18M9 5Q17 2 22 12l-3 4m-3 2Q8 23 2 12l3-4m4 2a3.5 3.5 0 0 0 5 5",
  transfer:"M3 7h17l-4-4M21 17H4l4 4",
  chevrons:"m7 9 5-5 5 5m-10 6 5 5 5-5",
  minus:"M5 12h14",
  person:"M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21q0-7 8-7t8 7",
  undo:"M9 4 3 10l6 6M3 10h11q7 0 7 6t-7 5"
})
formats.film="История"
const unassigned=data.groups.length
data.groups.push({id:unassigned,name:"Нераспределённые",ids:[],symbol:"group",shared:false,mode:"TV"})
data.nextGroup=data.groups.length
data.nextItem=data.items.length
data.people.push({name:"Алексей Белов",role:2,group:1},{name:"Дина Соколова",role:2,group:3})
data.people.forEach((p,i)=>p.id=i)
data.items.forEach(post=>Object.assign(post,{edition:post.id,author:post.origin===0 && post.id===1?2:0,hidden:false}))
const allGroups=()=>data.groups.filter(Boolean)
const inGroup=(id,kind)=>group(id).ids.map(item).filter(p=>(p.kind==="game")===kind)
const isAdmin=()=>ui.role!==2
const currentUser=()=>data.people[ui.role]
const team=gid=>data.people.filter(p=>p.group===gid)
const isContent=()=>ui.page==="home"
const noun=post=>post.kind==="game"?"игру":"пост"
const inScope=post=>isAdmin()||audience(currentUser().group).some(g=>g.id===post.origin)
const canControl=post=>isAdmin()||inScope(post)&&post.author===currentUser().id
const canEdit=post=>inScope(post)&&(!post.hidden||canControl(post))
const placed=post=>group(post.origin).ids.includes(post.id)
const copyIn=(post,gid)=>group(gid).ids.map(item).find(x=>x.edition===post.edition)
const accessibleGroups=()=>isAdmin()?allGroups():[group(currentUser().group)]
function duplicate(post,gid,hidden=false,before=null) {
  const copy={...post,id:data.nextItem++,origin:gid,author:currentUser().id,hidden}
  data.items.push(copy)
  const ids=group(gid).ids
  const at=ids.indexOf(before)
  ids.splice(at<0?ids.length:at,0,copy.id)
  return copy
}
for(const g of allGroups()){
  for(const id of [...g.ids]){
    const post=item(id)
    if(post.origin===g.id) continue
    const copy=duplicate(post,g.id)
    g.ids.pop()
    g.ids[g.ids.indexOf(id)]=copy.id
  }
}
Object.assign(ui,{side:"local",tab:"posts",catalog:"all",query:"",source:-1,offline:false,grid:false,descriptions:false})
const entityType=record=>record.kind?record.kind==="game"?"games":"posts":record.mode?"screens":"people"
const recordKey=record=>entityType(record)+"-"+record.id
const recordTitle=record=>record.title||record.name
const originOf=record=>record.kind?record.origin:record.group
const identity=name=>name.split(/\s+/).slice(0,2).map(part=>part[0]).join("").toUpperCase()
const countText=n=>n+" "+(n%10===1 && n%100!==11?"человек":n%10>=2 && n%10<=4 && (n%100<12 || n%100>14)?"человека":"человек")
const recordByKey=key=>{
  const [type,id]=key.split("-")
  return type==="screens"?data.screens[+id]:type==="people"?data.people[+id]:item(+id)
}
const categories=()=>isContent()?[["posts","Посты","photo"],["games","Игры","game"]]:[["screens","Экраны","screen"],["people","Пользователи","users"]]
const matchesType=(record,type)=>type==="all"||entityType(record)===type
const mayMove=record=>entityType(record)!=="people"||record.role>ui.role
function localRecords() {
  return isContent()?group().ids.map(item).filter(p=>!p.hidden||canControl(p)):[...assigned(ui.group),...team(ui.group)]
}
function catalogRecords() {
  const records=isContent()?data.items.filter(p=>!p.hidden||canControl(p)):[...data.screens,...data.people]
  const words=ui.query.toLowerCase().trim().split(/\s+/)
  return records.filter(record=>{
    if(ui.source!==-1 && originOf(record)!==ui.source) return false
    if(ui.offline && record.online!==false) return false
    const text=[recordTitle(record),record.description,group(originOf(record)).name,record.mode,roles[record.role]].join(" ").toLowerCase()
    return words.every(word=>text.includes(word))
  })
}
const visibleRecords=side=>side==="local"?localRecords().filter(x=>matchesType(x,ui.tab)):catalogRecords().filter(x=>matchesType(x,ui.catalog))
const selectedRecords=()=>visibleRecords(ui.selecting).filter(x=>ui.selection.has(recordKey(x)))
function deselect(){
  ui.selecting=""
  ui.selection.clear()
  ui.anchor=null
}
function resetFilters(){
  Object.assign(ui,{catalog:"all",query:"",source:-1,offline:false})
  deselect()
}
function switchGroup(id) {
  ui.group=id
  deselect()
}
function openSection(page,tab) {
  ui.page=page
  ui.side="local"
  ui.tab=tab||categories()[0][0]
  ui.grid=false
  resetFilters()
}
function deletePosts(posts,fromGroup){
  const ids=new Set(posts.map(p=>p.id))
  for(const g of allGroups())g.ids=g.ids.filter(id=>!ids.has(id))
  if(!fromGroup)data.items=data.items.filter(p=>!ids.has(p.id))
}
function removeGroup(gid,target) {
  const removed=group(gid)
  for(const record of [...assigned(gid),...team(gid)]) record.group=target
  for(const post of data.items)if(post.origin===gid)post.origin=target
  group(target).ids.push(...removed.ids)
  data.groups[gid]=null
  if(ui.source===gid)resetFilters()
  if(ui.group===gid)switchGroup(target)
}
function changeOrder(records,offset,before) {
  const ids=group().ids
  const current=visibleRecords("local").map(p=>p.id)
  const selected=new Set(records.map(p=>p.id))
  const moving=current.filter(id=>selected.has(id))
  const rest=current.filter(id=>!selected.has(id))
  if(offset){
    const reversed=offset>0
    const next=reversed?[...current].reverse():[...current]
    for(let i=1;i<next.length;i++){
      if(selected.has(next[i])&&!selected.has(next[i-1]))[next[i],next[i-1]]=[next[i-1],next[i]]
    }
    rest.splice(0,rest.length,...(reversed?next.reverse():next))
  }else{
    const index=before==null?rest.length:rest.indexOf(before)
    if(index<0)return
    rest.splice(index,0,...moving)
  }
  if(rest.every((id,i)=>id===current[i]))return notify("Порядок не изменился")
  commitChange("Порядок изменён",()=>group().ids=ids.map(id=>current.includes(id)?rest.shift():id))
}
