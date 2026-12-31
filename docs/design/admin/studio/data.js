Object.assign(paths,{
  eye:"M2 12Q12 -3 22 12Q12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  hide:"M3 3l18 18M9 5Q17 2 22 12l-3 4m-3 2Q8 23 2 12l3-4m4 2a3.5 3.5 0 0 0 5 5",
  transfer:"M3 7h17l-4-4M21 17H4l4 4",
  person:"M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21q0-7 8-7t8 7",
  undo:"M9 4 3 10l6 6M3 10h11q7 0 7 6t-7 5"
})
formats.film="История"
const details=post=>formats[post.kind]+" · "+post.time+" с"
const posts=postSamples.map(([image,title,time,origin,description,kind="photo"],id)=>
  ({id,image,title,time,origin,description,kind,edition:id,author:id===1?2:0,hidden:false}))
const defaults={mode:"TV",volume:75,language:"ru",theme:""}
const dataGroups=[
  ["Офис Москва","office",[0,1,2,3]],["Склад Север","box",[5,7,1]],
  ["Столовая","coffee",[4,2,9]],["Офис Казань","map",[6,8,3]]
].map(([name,symbol,ids],id)=>({name,symbol,ids,id,...defaults}))
let data={items:[0,4,5,2,6,7,1,8,3,9].map(id=>posts[id]),groups:dataGroups,screens,people}
const ui={
  page:"home",group:0,role:0,side:"local",tab:"posts",catalog:"all",query:"",source:-1,
  offline:false,find:false,grid:false,descriptions:false,selecting:"",selection:new Set(),anchor:null
}
const unassigned=data.groups.length
data.groups.push({id:unassigned,name:"Нераспределённые",ids:[],symbol:"inbox",...defaults})
data.idle=10
data.screens.forEach(s=>Object.assign(s,{inherit:s.mode===data.groups[s.group].mode,theme:"",language:"ru",volume:75,error:s.id===2?"Недостаточно места":""}))
data.nextGroup=data.groups.length
data.nextItem=data.items.length
data.people.push({name:"Алексей Белов",role:2,group:1},{name:"Дина Соколова",role:2,group:3})
data.nextPerson=data.people.length
data.people.forEach((p,i)=>p.id=i)
const allGroups=()=>data.groups.filter(Boolean)
const isAdmin=()=>ui.role!==2
const currentUser=()=>data.people.find(p=>p.role===ui.role&&!p.blocked)
const team=gid=>data.people.filter(p=>p.group===gid)
const isContent=()=>ui.page==="home"
const inScope=post=>isAdmin()||currentUser().group===post.origin
const canControl=post=>isAdmin()||inScope(post)&&post.author===currentUser().id
const placed=post=>group(post.origin).ids.includes(post.id)
const published=post=>placed(post)&&!post.hidden
const canRead=post=>published(post)||canControl(post)
const canEdit=post=>inScope(post)&&canRead(post)
const copyIn=(post,gid)=>group(gid).ids.map(item).find(x=>x.edition===post.edition)
const accessibleGroups=()=>isAdmin()?allGroups():[group(currentUser().group)]
const canAdd=(post,gid)=>!copyIn(post,gid)&&(!post.hidden||post.origin===gid&&canControl(post))
const copyTargets=records=>accessibleGroups().filter(g=>records.some(p=>canAdd(p,g.id)))
const contentOf=gid=>data.items.filter(p=>p.origin===gid)
function feedSummary(){
  const live=group().ids.map(item).filter(p=>!p.hidden)
  const unique=new Map(live.map(p=>[p.edition,p.time]))
  const seconds=[...unique.values()].reduce((sum,time)=>sum+time,0)
  const minutes=Math.floor(seconds/60)
  const duration=[minutes&&minutes+" мин",seconds%60&&seconds%60+" с"].filter(Boolean).join(" ")
  return {count:unique.size,duration}
}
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
const entityType=record=>record.kind?"posts":record.mode?"screens":"people"
const recordKey=record=>entityType(record)+"-"+record.id
const recordTitle=record=>record.title||record.name
const originOf=record=>record.kind?record.origin:record.group
const identity=name=>name.split(/\s+/).slice(0,2).map(part=>part[0]).join("").toUpperCase()
const countText=n=>n+" "+(n%10===1 && n%100!==11?"человек":n%10>=2 && n%10<=4 && (n%100<12 || n%100>14)?"человека":"человек")
const recordByKey=key=>{
  const [type,id]=key.split("-")
  return type==="screens"?data.screens.find(s=>s.id===+id):type==="people"?data.people.find(p=>p.id===+id):item(+id)
}
const categories=()=>isContent()?[["posts","Посты","photo"]]:[["screens","Экраны","screen"],["people","Пользователи","users"]]
const matchesType=(record,type)=>type==="all"||entityType(record)===type
const mayEditMember=record=>entityType(record)!=="people"||record.role>ui.role
const mayMove=record=>mayEditMember(record)&&accessibleGroups().length>1
const isSelectable=record=>!!record.kind||mayMove(record)
const hasFilters=()=>!!ui.query||ui.source!==-1||ui.offline||ui.catalog!=="all"
function localRecords() {
  return isContent()?group().ids.map(item).filter(canRead):[...assigned(ui.group),...team(ui.group)]
}
function catalogRecords() {
  const records=isContent()?data.items.filter(canRead):[...data.screens,...data.people]
  const words=ui.query.toLowerCase().trim().split(/\s+/)
  return records.filter(record=>{
    if(ui.source!==-1 && originOf(record)!==ui.source) return false
    if(ui.offline && record.online!==false) return false
    const text=[recordTitle(record),record.description,group(originOf(record)).name,record.mode,record.mode==="TV"?"ТВ":"",roles[record.role]].join(" ").toLowerCase()
    return words.every(word=>text.includes(word))
  })
}
const visibleRecords=side=>side==="local"?localRecords().filter(x=>matchesType(x,ui.tab)):catalogRecords().filter(x=>matchesType(x,ui.catalog))
const selectableRecords=side=>visibleRecords(side).filter(isSelectable)
const selectedRecords=()=>visibleRecords(ui.selecting).filter(x=>ui.selection.has(recordKey(x)))
function deselect(){
  ui.selecting=""
  ui.selection.clear()
  ui.anchor=null
}
function resetFilters(){
  Object.assign(ui,{catalog:"all",query:"",source:-1,offline:false,find:false})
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
  if(fromGroup){
    group().ids=group().ids.filter(id=>!ids.has(id))
    return
  }
  for(const g of allGroups())g.ids=g.ids.filter(id=>!ids.has(id))
  data.items=data.items.filter(p=>!ids.has(p.id))
}
function removeGroup(gid,target) {
  const removed=group(gid)
  for(const record of [...assigned(gid),...team(gid)]) transferMember(record,target)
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
  commitChange("Порядок изменён",()=>group().ids=ids.map(id=>current.includes(id)?rest.shift():id),ui.selecting==="local")
}
