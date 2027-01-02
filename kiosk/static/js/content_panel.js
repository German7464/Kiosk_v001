const locale=document.documentElement.lang
const localize=(ru,en,de)=>locale==="de"?de:locale==="en"?en:ru
const paths = {
  group:"M3 8V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v1M3 9h18v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z",
  screen:"M4 3.5h16q2 0 2 2V15q0 2-2 2H4q-2 0-2-2V5.5q0-2 2-2ZM12 17v4m-5 0h10",
  users:"M12 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM2 20v-1a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5v1M16 5a3.5 3.5 0 0 1 0 7m1 3c3 0 5 2 5 5",
  settings:"M10 2h4l.7 2.7 1.8.8L19 4.3 21.7 8l-1.9 2.2v3.6l1.9 2.2-2.7 3.7-2.5-1.2-1.8.8L14 22h-4l-.7-2.7-1.8-.8L5 19.7 2.3 16l1.9-2.2v-3.6L2.3 8 5 4.3l2.5 1.2 1.8-.8ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
  office:"M3 21h18M5 21V4q0-1 1-1h8q1 0 1 1v17m0-14h4v14M8 7h1m2 0h1m-4 4h1m2 0h1m-4 4h1m2 0h1",
  box:"M3 7l9-5 9 5v10l-9 5-9-5ZM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5",
  coffee:"M3 9h14v6a6 6 0 0 1-6 6H9a6 6 0 0 1-6-6Zm14 1h2a3 3 0 1 1 0 6h-2M6 3v2m4-2v2m4-2v2",
  map:"M19 10q0 5-7 12Q5 15 5 10a7 7 0 1 1 14 0ZM14.5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0",
  library:"M3 4v16M7 4v16m4-16v16m4-16 6 15",
  add:"M5 12h14M12 5v14", close:"M6 6l12 12M6 18 18 6", check:"m4 12 5 5L20 6",
  search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  filter:"M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
  play:"M7 4.7v14.6q0 1.3 1.3.6l12-7q1.4-.9 0-1.8l-12-7Q7 3.4 7 4.7Z",
  photo:"M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l5-5 4 4 3-3 6 6M16 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0Z",
  film:"M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2Zm6 5 5 3-5 3Z",
  phone:"M8 2h8q2 0 2 2v16q0 2-2 2H8q-2 0-2-2V4q0-2 2-2ZM11 18.5h2",
  edit:"m4 15 12-12q1-1 2 0l3 3q1 1 0 2L9 20l-6 1Zm10-10 5 5",
  remove:"M3 6h18M9 6V3h6v3m-10 0 1 15h12l1-15m-9 5v5m4-5v5",
  up:"m6 15 6-6 6 6", down:"m6 9 6 6 6-6", right:"m9 6 6 6-6 6", left:"m15 6-6 6 6 6",
  more:"M5 12h.01M12 12h.01M19 12h.01", grip:"M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01",
  expand:"M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
  select:"M20 12v7q0 2-2 2H5q-2 0-2-2V5q0-2 2-2h11M8 11l4 4L22 4",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 0 1 6 0c0 3-3 2-3 5m0 3h.01",
  copy:"M8 9q0-1 1-1h11q1 0 1 1v11q0 1-1 1H9q-1 0-1-1ZM4 16H3V3h13v1",
  layers:"M2 7l10-5 10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5",
  grid:"M3 3h7v7H3Zm11 0h7v7h-7ZM3 14h7v7H3Zm11 0h7v7h-7Z",
  list:"M3 5h1m4 0h13M3 12h1m4 0h13M3 19h1m4 0h13",
  link:"M10 13a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-2 2m2 6a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 6 6l2-2",
  lock:"M5 10h14v11H5ZM8 10V7a4 4 0 1 1 8 0v3m-4 4v3",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2"
}
const formats = {photo:localize("Фото","Photo","Foto"), film:localize("Видео","Video","Video")}
const roles = [localize("Главный администратор","System administrator","Systemadministrator"),localize("Администратор","Administrator","Administrator"),localize("Сотрудник","Employee","Mitarbeiter")]
const menuToggle = document.querySelector(".workspace-menu-toggle")
menuToggle.addEventListener("click", () => {
  menuToggle.ariaExpanded = String(menuToggle.ariaExpanded !== "true")
})
document.querySelector("#workspace-menu").addEventListener("keydown", event => {
  if (event.key === "Escape" && menuToggle.ariaExpanded === "true") {
    menuToggle.ariaExpanded = "false"
    menuToggle.focus()
  }
})
const app = document.querySelector("#app")
const modal = document.querySelector("#sheet")
const notice = document.querySelector("#notice")
const $ = selector => document.querySelector(selector)
const escapeText = text => String(text).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))
const icon = name => name ? `<svg class="icon i-${name}" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}"/></svg>` : ""
const action = (cmd,txt,symbol="",cls="",label=txt,attrs="") =>
  `<button type="button" class="${cls} ${!txt?"square":""}" data-do="${cmd}" ${label?`aria-label="${escapeText(label)}" title="${escapeText(label)}"`:""} ${attrs}>${icon(symbol)}${txt?`<span>${escapeText(txt)}</span>`:""}</button>`
const only = (cmd,symbol,label,cls="",attrs="") => action(cmd,"",symbol,cls,label,attrs)
const asset = it => it.image?`<img src="${escapeText(it.image)}" alt="" loading="lazy" draggable="false">`:icon(it.kind)
const group = (id=ui.group) => data.groups.find(g=>g.id===id)
const item = id => data.items.find(x=>x.id===id)
const assigned = id => data.screens.filter(x=>x.group===id)
const screenCount = n => n+" "+(n%10===1 && n%100!==11?localize("экран","screen","Bildschirm"):n%10>=2 && n%10<=4 && (n%100<12 || n%100>14)?localize("экрана","screens","Bildschirme"):localize("экранов","screens","Bildschirme"))
const options = (values,selected) => values.map(([val,label])=>`<option value="${escapeText(val)}" ${val==selected?"selected":""}>${escapeText(label)}</option>`).join("")
const empty = (text,button="") => `<div class="empty">${icon("layers")}<p>${escapeText(text)}</p>${button}</div>`



Object.assign(paths,{
  eye:"M2 12Q12 -3 22 12Q12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  hide:"M3 3l18 18M9 5Q17 2 22 12l-3 4m-3 2Q8 23 2 12l3-4m4 2a3.5 3.5 0 0 0 5 5",
  transfer:"M3 7h17l-4-4M21 17H4l4 4",
  person:"M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21q0-7 8-7t8 7",
  undo:"M9 4 3 10l6 6M3 10h11q7 0 7 6t-7 5"
})
formats.film=localize("История","Story","Story")
const details=post=>formats[post.kind]+" · "+post.time+localize(" с"," s"," s")
const defaults={mode:"TV",volume:75,language:"ru",theme:""}
let data=JSON.parse(app.dataset.panel)
app.removeAttribute("data-panel")
const ui={
  page:"home",group:0,role:0,side:"local",tab:"posts",catalog:"all",query:"",source:-1,
  offline:false,find:false,grid:false,descriptions:false,selecting:"",selection:new Set(),anchor:null
}
const unassigned=0
const allGroups=()=>data.groups.filter(Boolean)
const isAdmin=()=>ui.role!==2
const currentUser=()=>data.me
const team=gid=>data.people.filter(p=>p.group===gid)
const isContent=()=>ui.page==="home"
const canControl=p=>p.control
const placed=post=>group(post.origin).ids.includes(post.id)
const published=post=>placed(post)&&!post.hidden
const canRead=p=>true
const canEdit=p=>p.edit
const copyIn=(post,gid)=>group(gid).ids.map(item).find(x=>x.edition===post.edition)
const accessibleGroups=()=>isAdmin()?allGroups():[group(currentUser().group)]
const canAdd=(post,gid)=>!copyIn(post,gid)&&(!post.hidden||post.origin===gid&&canControl(post))
const copyTargets=records=>accessibleGroups().filter(g=>records.some(p=>canAdd(p,g.id)))
const contentOf=gid=>data.items.filter(p=>p.origin===gid)
function feedSummary(){
  const live=group().ids.map(item).filter(p=>!p.hidden)
  const unique=new Map(live.map(p=>[p.edition,p.time]))
  const seconds=Math.round([...unique.values()].reduce((sum,time)=>sum+time,0))
  const minutes=Math.floor(seconds/60)
  const duration=[minutes&&minutes+localize(" мин"," min"," Min."),seconds%60&&seconds%60+localize(" с"," s"," s")].filter(Boolean).join(" ")
  return {count:unique.size,duration}
}
const entityType=record=>record.kind?"posts":record.mode?"screens":"people"
const recordKey=record=>entityType(record)+"-"+record.id
const recordTitle=record=>record.title||record.name
const originOf=record=>record.kind?record.origin:record.group
const identity=name=>name.split(/\s+/).slice(0,2).map(part=>part[0]).join("").toUpperCase()
const countText=n=>n+" "+(n%10===1 && n%100!==11?localize("человек","users","Benutzer"):n%10>=2 && n%10<=4 && (n%100<12 || n%100>14)?localize("человека","users","Benutzer"):localize("человек","users","Benutzer"))
const recordByKey=key=>{
  const [type,id]=key.split("-")
  return type==="screens"?data.screens.find(s=>s.id===id):type==="people"?data.people.find(p=>p.id===+id):item(+id)
}
const categories=()=>isContent()?[["posts",localize("Посты","Posts","Beiträge"),"photo"]]:[["screens",localize("Экраны","Screens","Bildschirme"),"screen"],["people",localize("Пользователи","Users","Benutzer"),"users"]]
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
    const text=[recordTitle(record),record.description,group(originOf(record)).name,record.mode,record.mode==="TV"?localize("ТВ","TV","TV"):"",roles[record.role]].join(" ").toLowerCase()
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
  if(rest.every((id,i)=>id===current[i]))return notify(localize("Порядок не изменился","Order unchanged","Reihenfolge unverändert"))
  save({op:"order",ids:rest},localize("Порядок изменён","Order updated","Reihenfolge geändert"),{op:"order",ids:current})
}


function masthead(){
  const profile=currentUser()
  return `<header class="mast">
    <div class="brand"><img src="/static/img/screen-axis.png" alt=""><span>SCREEN AXIS<small>${escapeText(app.dataset.title)}</small></span></div>
    ${isAdmin()?`<nav aria-label="${localize("Разделы","Sections","Bereiche")}">${[["home",localize("Контент","Content","Inhalte"),"layers"],["team",localize("Экраны и пользователи","Screens and users","Bildschirme und Benutzer"),"screen"]].map(([key,title,symbol])=>
      action("section:"+key,title,symbol,"",title,ui.page===key?'aria-current="page"':"")).join("")}</nav>`:""}
    <div class="tools">
      ${only("help","help",localize("Как пользоваться","Help","Hilfe"),"help-button")}
      <button class="profile" data-do="profile" title="${localize("Профиль","Profile","Profil")}"><b class="avatar">${escapeText(identity(profile.name))}</b>
      <span class="info"><strong>${escapeText(profile.name)}</strong><small>${roles[ui.role]}</small></span>${icon("down")}</button>
    </div>
  </header>`
}

const marker=g=>`<i class="marker tone${g.id%4}">${icon(g.symbol)}</i>`
function contextBar(){
  const g=group()
  const units=assigned(g.id)
  const offline=units.filter(x=>!x.online).length
  return `<div class="context">
    <button class="choose-group" title="${escapeText(g.name)}" ${isAdmin()?`data-do="groups" aria-haspopup="dialog" aria-label="${localize("Сменить группу","Switch group","Gruppe wechseln")}. ${escapeText(g.name)}"`:'disabled'}>
      ${marker(g)}<span class="info"><small>${localize("Группа","Group","Gruppe")}</small><strong>${escapeText(g.name)}</strong></span>
      ${isAdmin()?`<i class="drop-arrow">${icon("down")}</i>`:""}
    </button>
    ${isAdmin()?`<div class="group-tools">
      ${only("configure:"+g.id,"more",localize("Действия с группой «","Actions for «","Aktionen für «")+g.name+"»","outline",'aria-haspopup="dialog"')}
      ${action("groupForm:new",localize("Создать группу","New group","Neue Gruppe"),"add","outline create-group")}
    </div>`:""}
    <div class="context-status">
      ${isAdmin()&&isContent()?`<span>${icon("screen")}${screenCount(units.length)}</span><span>${icon("users")}${countText(team(g.id).length)}</span>`:""}
      ${offline?`<span class="offline">${icon("disconnected")}${localize("Нет связи","Offline","Offline")} · ${offline}</span>`:""}
      ${units.some(s=>s.error)?`<span class="offline">${icon("alert")}${localize("Ошибки","Errors","Fehler")} · ${units.filter(s=>s.error).length}</span>`:""}
    </div>
  </div>`
}
function mobileTabs(){
  return `<div class="switch-pane">${[["local",localize("В группе","Group","Gruppe"),"layers"],["all",isContent()?localize("Каталог","Catalog","Katalog"):localize("Общий список","Directory","Verzeichnis"),"library"]].map(([key,name,symbol])=>action("side:"+key,name,symbol,"",name,`aria-pressed="${ui.side===key}"`)).join("")}</div>`
}
function selectButton(side) {
  const active=ui.selecting===side
  const label=active?localize("Готово","Done","Fertig"):localize("Выбрать","Select","Auswählen")
  return action("select:"+side,label,active?"check":"select","select-button "+(active?"accent":"outline"),label,`aria-pressed="${active}" ${!active&&!selectableRecords(side).length?"disabled":""}`)
}
function tabs(side) {
  const local=side==="local"
  const records=local?localRecords():catalogRecords()
  const choices=local?categories():[["all",localize("Все","All","Alle"),""],...categories()]
  return `<div class="type-tabs">${choices.map(([kind,label,symbol])=>{
    const active=(local?ui.tab:ui.catalog)===kind
    const n=records.filter(x=>matchesType(x,kind)).length
    return `<button data-do="tab:${side}:${kind}" aria-pressed="${active}">${icon(symbol)}<span>${label}</span><em>${n}</em></button>`
  }).join("")}</div>`
}
function toolbar(side) {
  if(ui.selecting!==side)return ""
  const selected=selectedRecords()
  const all=selectableRecords(side)
  const none=!selected.length
  const button=(cmd,label,symbol,cls,active=true)=>action(cmd,label,symbol,cls,label,none||!active?"disabled":"")
  const local=side==="local"
  const order=local&&isContent()?all.map(r=>ui.selection.has(recordKey(r))):[]
  const movable=n=>order.some((on,i)=>on&&order[i+n]===false)
  return `<div class="bulk">
    ${action("all",selected.length===all.length&&all.length?localize("Снять выбор","Clear","Auswahl aufheben"):localize("Выбрать все","Select all","Alle auswählen"),"select","quiet")}
    <span class="bulk-total" role="status">${localize("Выбрано","Selected","Ausgewählt")} · ${selected.length}</span>
    <div class="bulk-commands">
      ${isContent()?`
        ${local && isAdmin()?[-1,1].map(n=>only("shift:"+n,n===-1?"up":"down",n===-1?localize("Выше","Up","Hoch"):localize("Ниже","Down","Runter"),"outline",movable(n)?"":"disabled")).join(""):""}
        ${button("batchCopy",localize("Копировать","Copy","Kopieren"),"copy","outline",selected.every(p=>!p.hidden)&&copyTargets(selected).length)}
        ${local?button("batchRemove",localize("Убрать","Remove","Entfernen"),"minus","outline",selected.every(canControl)):""}
        ${button("batchDelete",localize("Удалить","Delete","Löschen"),"remove","danger-text",selected.every(canControl))}`:
        button("batchMove",localize("Перенести","Move","Verschieben"),"transfer","outline",selected.every(mayMove))}
    </div>
    ${!none&&isContent()&&!selected.every(canControl)?`<small>${localize("Удалять можно только свои посты.","Only delete your own posts.","Nur eigene Beiträge löschen.")}</small>`:""}
    ${selected.some(p=>p.hidden)?`<small>${localize("Скрытые посты нельзя копировать.","Hidden posts cannot be copied.","Verborgene Beiträge können nicht kopiert werden.")}</small>`:""}
  </div>`
}

const thumb=post=>`<span class="thumbnail">${asset(post)}${post.kind==="film"?`<i>${icon("play")}</i>`:""}</span>`
const status=(active,label)=>`<span class="state ${active?"live":"paused"}"><i></i>${label}</span>`
const checkbox=on=>`<span class="tick ${on?"ticked":""}">${on?icon("check"):""}</span>`

function visual(record){
  if(isContent())return thumb(record)
  if(record.mode)return `<i class="device-icon">${icon(record.mode==="TV"?"screen":"phone")}</i>`
  return `<b class="portrait tone${record.id%4}">${escapeText(identity(record.name))}</b>`
}
function metadata(r,local){
  const origin=group(originOf(r))
  const place=icon(origin.symbol)+escapeText(origin.name)
  if(r.kind){
    return `<small class="meta-pair"><span>${icon(r.kind)}${details(r)}</span><span>${local?escapeText(r.by||localize("Удалённый пользователь","Deleted user","Gelöschter Benutzer")):place}</span></small>
      ${!local&&ui.descriptions&&r.description?`<small class="description">${escapeText(r.description)}</small>`:""}`
  }
  return `<small>${r.mode?(r.mode==="TV"?localize("ТВ","TV","TV"):localize("Киоск","Kiosk","Kiosk")):roles[r.role]}${local?"":" · "+place}</small>`
}
function indicator(r,local) {
  if(r.kind){
    if(!placed(r))return status(false,r.hidden?localize("В каталоге · скрыт","Catalog · hidden","Katalog · verborgen"):localize("Только в каталоге","Catalog only","Nur Katalog"))
    if(r.hidden)return status(false,localize("Скрыт","Hidden","Verborgen"))
    if(local)return status(!r.delivery?.selected||r.delivery.applied===r.delivery.selected,r.delivery?.selected?localize("Доставлено ","Delivered ","Zugestellt ")+r.delivery.applied+"/"+r.delivery.selected:localize("Опубликован","Published","Veröffentlicht"))
    return ""
  }
  if(r.mode){
    if(!r.online||r.error)return `<span class="state issue">${icon(r.online?"alert":"disconnected")}${r.online?localize("Ошибка","Error","Fehler"):localize("Нет связи","Offline","Offline")}</span>`
    return status(true,localize("В сети","Online","Online"))
  }
  if(r.blocked)return status(false,localize("Заблокирован","Blocked","Gesperrt"))
  return !mayEditMember(r)?`<span class="protected">${icon("lock")}${localize("Защищён","Protected","Geschützt")}</span>`:""
}
function quickAction(record) {
  const key=recordKey(record)
  const present=record.kind?copyIn(record,ui.group):originOf(record)===ui.group
  if(present)return `<span class="included" role="img" aria-label="${localize("Уже в группе","Already in group","Bereits in Gruppe")}" title="${localize("Уже в группе","Already in group","Bereits in Gruppe")}">${icon("check")}</span>`
  if(record.kind?!canAdd(record,ui.group):!mayMove(record))return ""
  const verb=record.kind?(record.origin===ui.group?localize("Вернуть в «","Restore to «","Zurück nach «"):localize("Добавить копию в «","Add copy to «","Kopie in «")):localize("Перенести в «","Move to «","Verschieben nach «")
  return only("quick:"+key,record.kind?"add":"transfer",verb+group().name+"»","quick")
}
function recordRow(record,side,index) {
  const local=side==="local"
  const key=recordKey(record)
  const picking=ui.selecting===side
  const selected=picking&&ui.selection.has(key)
  const ordered=isContent()&&local
  const drag=isContent()&&(local?isAdmin():!record.hidden&&canAdd(record,ui.group))
  const name=recordTitle(record)
  return `<article class="line-item ${selected?"chosen":""}" data-key="${key}" data-side="${side}" draggable="${drag}">
    ${ordered&&isAdmin()?`<i class="grip">${icon("grip")}</i>`:""}
    <button class="main-action" data-do="open:${side}:${key}" ${picking?`aria-pressed="${selected}" ${isSelectable(record)?"":"disabled"}`:'aria-haspopup="dialog"'} ${record.kind&&!picking?`title="${localize("Предпросмотр","Preview","Vorschau")}"`:""}>
      ${picking&&isSelectable(record)?checkbox(selected):ordered?`<span class="ordinal">${index+1}</span>`:""}
      ${visual(record)}
      <span class="info"><strong>${escapeText(name)}</strong>${metadata(record,local)}${indicator(record,local)}</span>
    </button>
    ${!picking?`<div class="row-actions">
      ${local?"":quickAction(record)}
      ${only("menu:"+side+":"+key,"more",localize("Действия · ","Actions · ","Aktionen · ")+name,"more-button",'aria-haspopup="dialog"')}
    </div>`:""}
  </article>`
}
function rows(side){
  const local=side==="local"
  const records=visibleRecords(side)
  if(!records.length){
    if(local){
      const what=isContent()?localize("постов","posts","Beiträge"):ui.tab==="screens"?localize("экранов","screens","Bildschirme"):localize("пользователей","users","Benutzer")
      const browse=action("browse",isContent()?localize("Открыть каталог","Open catalog","Katalog öffnen"):localize("Открыть общий список","Open directory","Verzeichnis öffnen"),"library","outline")
      return empty(localize("В группе пока нет ","This group has no ","Diese Gruppe enthält keine ")+what,browse)
    }
    if(hasFilters())return empty(localize("Ничего не найдено","No matches","Keine Treffer"),action("reset",localize("Сбросить фильтры","Clear filters","Filter löschen"),"close","outline"))
    return empty(isContent()?localize("В каталоге пока нет постов","No posts in catalog","Keine Beiträge im Katalog"):localize("Список пуст","Empty list","Liste leer"))
  }
  return records.map((r,i)=>recordRow(r,side,i)).join("")
}
function playbackSummary(){
  const {count,duration}=feedSummary()
  const label=localize("В ленте","Playing","Aktiv")
  return `<div class="playback">${icon("layers")}${label} <em>${count}</em>
    ${duration?`<span>${icon("clock")}${duration}</span>`:""}</div>`
}
function searchBox(){
  return `<label class="catalog-search">${icon("search")}<input type="search" id="query" aria-label="${localize("Поиск","Search","Suche")}" placeholder="${isContent()?localize("Поиск по каталогу","Search catalog","Katalog durchsuchen"):localize("Экран, имя или группа","Screen, name or group","Bildschirm, Name oder Gruppe")}" value="${escapeText(ui.query)}"></label>`
}
function pane(side){
  const local=side==="local"
  const title=local?(isContent()?localize("Посты группы","Group posts","Beiträge"):localize("Состав группы","Members","Mitglieder")):(isContent()?localize("Общий каталог","Catalog","Katalog"):localize("Общий список","Directory","Verzeichnis"))
  const heading=local?title.replace(localize(" группы"," group"," Gruppe"),'<span class="wide-title"> группы</span>'):title
  const createLabel=isContent()?localize("Создать пост","Create post","Beitrag erstellen"):ui.tab==="screens"?localize("Добавить экран","Add screen","Bildschirm hinzufügen"):localize("Добавить пользователя","Add user","Benutzer hinzufügen")
  const createButton=action("create",isContent()?localize("Создать","Create","Erstellen"):localize("Добавить","Add","Hinzufügen"),"add","primary",createLabel)
  const showSearch=!isContent()&&(ui.find||ui.query)
  const filtered=ui.source!==-1||ui.offline
  return `<section class="pane ${side}" aria-label="${title}">
    <div class="pane-heading"><h1>${heading}${!local&&isContent()?` <em id="catalog-total">${visibleRecords(side).length}</em>`:""}</h1>
      <div class="commands">${selectButton(side)}${local&&ui.selecting!==side?createButton:""}</div>
    </div>
    <div class="pane-tools">
      ${isContent()?(local?playbackSummary():searchBox()):tabs(side)}
      ${local?"":`<div class="utilities">
        ${isContent()?"":only("find","search",showSearch?localize("Закрыть поиск","Close search","Suche schließen"):localize("Поиск","Search","Suche"),showSearch?"accent":"outline")}
        ${only("filter","filter",localize("Фильтры","Filters","Filter"),filtered||isContent()&&ui.descriptions?"accent":"outline")}
        ${isContent()?only("grid",ui.grid?"list":"grid",ui.grid?localize("Список","List","Liste"):localize("Плитки","Grid","Kacheln"),"outline"):""}
      </div>`}
    </div>
    ${!local&&(showSearch||filtered)?`<div class="search-tools">
      ${showSearch?searchBox():""}
      ${ui.source===-1?"":action("sourceReset",group(ui.source).name,"close","accent filter-tag")}
      ${ui.offline?action("offlineReset",localize("Нет связи","Offline","Offline"),"close","accent filter-tag"):""}
    </div>`:""}
    ${toolbar(side)}
    <div class="rows scroll ${!local&&ui.grid&&isContent()?"gallery":""}" data-list="${side}">${rows(side)}</div>
  </section>`
}

function refreshNode(current,next){
  if(current.isEqualNode(next))return
  if(current.nodeType!==1||next.nodeType!==1||current.tagName!==next.tagName||
     current.attributes.length!==next.attributes.length||
     [...next.attributes].some(attr=>current.getAttribute(attr.name)!==attr.value)){
    current.replaceWith(next)
    return
  }
  if(current.childNodes.length!==next.childNodes.length){
    current.replaceChildren(...next.childNodes)
    return
  }
  const children=[...next.childNodes]
  children.forEach((child,index)=>refreshNode(current.childNodes[index],child))
}

function render(reset=false,background=false){
  sessionStorage.setItem(memory,JSON.stringify({group:ui.group,tab:ui.tab}))
  const active=document.activeElement?.dataset.do
  const scrolls=[...app.querySelectorAll(".rows")].map(el=>el.scrollTop)
  const markup=masthead()+`<main class="workarea" data-side="${ui.side}">${contextBar()}${mobileTabs()}<div class="panes">${pane("local")}${pane("all")}</div></main>`
  if(background){
    const template=document.createElement("template")
    template.innerHTML=markup
    const children=[...template.content.childNodes]
    if(children.length===app.childNodes.length)children.forEach((child,index)=>refreshNode(app.childNodes[index],child))
    else app.replaceChildren(...children)
  }else app.innerHTML=markup
  if(!reset)app.querySelectorAll(".rows").forEach((el,i)=>el.scrollTop=scrolls[i]||0)
  if(active&&(!background||document.activeElement===document.body))app.querySelector('[data-do="'+active+'"]')?.focus({preventScroll:true})
}



Object.assign(paths,{
  info:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6m0-10v.2",
  minus:"M4 12h16",
  alert:"M10 4q2-3 4 0l8 14q1 3-2 3H4q-3 0-2-3ZM12 9v4m0 4v.1",
  disconnected:"M3 3l18 18M2 9l3-2m4-2q7-2 13 4M5 13l4-2m6 0 4 2M8 17q4-3 8 0m-4 3v.1",
  inbox:"M2 14l4-10h12l4 10v6H2ZM2 14h6l2 3h4l2-3h6",
  store:"M4 10v11h16V10M2 9l2-6h16l2 6q-2 5-7 1-3 4-6 0-5 4-7-1ZM9 21v-6h6v6",
  health:"M9 3h6v6h6v6h-6v6H9v-6H3V9h6Z",
  factory:"M3 21V10l7-4v5l6-4v4h2V3h3v18ZM7 16h1m4 0h1m4 0h1"
})
const symbols={office:localize("Офис","Office","Büro"),box:localize("Склад","Warehouse","Lager"),coffee:localize("Столовая","Canteen","Kantine"),map:localize("Филиал","Branch","Filiale"),store:localize("Магазин","Shop","Laden"),factory:localize("Производство","Factory","Werk"),health:localize("Медицина","Health","Gesundheit"),users:localize("Команда","Team","Team"),screen:localize("Зал","Hall","Saal"),library:localize("Библиотека","Library","Bibliothek"),settings:localize("Техслужба","Service","Service"),inbox:localize("Входящие","Inbox","Eingang")}
const themes=data.themes
const languages={ru:localize("Русский","Russian","Russisch"),en:"English",de:"Deutsch"}
const modeName=s=>s.mode==="TV"?localize("ТВ","TV","TV"):localize("Киоск","Kiosk","Kiosk")
const themeName=s=>themes[s.theme||(s.group!=null&&group(s.group).theme)]||localize("Тема сайта","Site theme","Standortdesign")
const facts=rows=>'<dl class="facts">'+rows.map(([label,value])=>`<div><dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd></div>`).join("")+'</dl>'

const groupLabel=g=>`<div class="group-label">${marker(g)}<strong>${escapeText(g.name)}</strong></div>`
function postForm(post){location.assign(post?"/admin/posts/"+post.id+"/edit":"/admin/posts/create?group="+ui.group)}
function pairScreen(){location.assign("/admin/screens/pair")}
function serviceInfo(r){location.assign("/admin/screens?service=1#device-"+r.id)}
function openPreview(r){closeSheet();showPostPreview(r.preview,"both")}
function idleForm(){
  show(localize("Бездействие на всех устройствах","Idle timeout for all devices","Inaktivität auf allen Geräten"),hint(localize("Единый таймер для всех групп. После паузы в управлении потребуется снова войти. Показ на ТВ и в киоске продолжится.","One timer for all groups. Management locks after inactivity. Playback continues.","Ein Zeitlimit für alle Gruppen. Bei Inaktivität wird die Verwaltung gesperrt. Die Wiedergabe läuft weiter."))+
    slider(localize("Без действий","Idle time","Inaktivität"),"minutes",data.idle,1,120,localize(" мин"," min"," Min."))+hint(localize("Сокращение времени может сразу завершить неактивные сеансы.","A shorter timeout may immediately lock inactive sessions.","Ein kürzeres Limit kann inaktive Sitzungen sofort sperren.")),localize("Сохранить","Save","Speichern"),form=>{
      screenAction({action:"session",minutes:form.minutes})
    })
}
function slider(label,name,value,min,max,unit){
  return `<label class="meter"><span>${label}</span><output>${value}${unit}</output><input name="${name}" type="range" min="${min}" max="${max}" value="${value}" data-unit="${unit}"><small>${min}</small><small>${max}</small></label>`
}
document.addEventListener("input",e=>{
  if(e.target.matches(".meter input"))e.target.parentElement.querySelector("output").value=e.target.value+e.target.dataset.unit
})
function displayFields(s,device=false){
  const parent=device?group(s.group):null
  const values=device&&s.inherit?parent:s
  return selectField(localize("Тема","Theme","Design"),"theme",[["",device?localize("Из группы · ","Group · ","Gruppe · ")+themeName(parent):localize("Тема сайта","Site theme","Standortdesign")],...Object.entries(themes)],s.theme)+
    (device?check(localize("Режим, язык и звук из группы","Use group mode, language and sound","Modus, Sprache und Ton der Gruppe übernehmen"),"inherit",s.inherit):"")+
    `<div class="display-fields" ${device&&s.inherit?"hidden":""}>`+
    selectField(localize("Режим","Mode","Modus"),"mode",[["TV",localize("ТВ","TV","TV")],["kiosk",localize("Киоск","Kiosk","Kiosk")]],values.mode)+
    selectField(localize("Язык","Language","Sprache"),"language",Object.entries(languages),values.language)+
    slider(localize("Громкость","Volume","Lautstärke"),"volume",values.volume,0,100,"%")+"</div>"
}
function groupInfo(g){
  const units=assigned(g.id)
  show(localize("Информация о группе","Group details","Gruppendetails"),groupLabel(g)+facts([
    [localize("Посты в показе","Active posts","Aktive Beiträge"),g.ids.map(item).filter(p=>!p.hidden).length],[localize("Пользователи","Users","Benutzer"),team(g.id).length],
    [localize("Экраны в сети","Online screens","Bildschirme online"),units.filter(s=>s.online).length+localize(" из "," of "," von ")+units.length],[localize("Нет связи","Offline","Offline"),units.filter(s=>!s.online).length],[localize("С ошибкой","Errors","Fehler"),units.filter(s=>s.error).length],
    [localize("Режим по умолчанию","Default mode","Standardmodus"),modeName(g)],[localize("Язык","Language","Sprache"),languages[g.language]],[localize("Тема","Theme","Design"),themeName(g)],[localize("Громкость","Volume","Lautstärke"),g.volume+"%"],[localize("Бездействие для всех","Global idle timeout","Globales Zeitlimit"),data.idle+localize(" мин"," min"," Min.")]
  ]))
}
function memberInfo(r){
  const props=r.mode?[
    [localize("Связь","Connection","Verbindung"),r.online?localize("В сети","Online","Online"):localize("Нет связи","Offline","Offline")],[localize("Последний контакт","Last contact","Letzter Kontakt"),dateText(r.contact)],
    [localize("Ошибка","Error","Fehler"),r.error||localize("Нет данных об ошибках","No error reported","Kein Fehler gemeldet")],[localize("Свободно","Free","Frei"),r.free==null?"—":Math.floor(r.free/1048576)+localize(" МБ"," MB"," MB")],[localize("Текущий пост","Current post","Aktueller Beitrag"),item(r.post)?.title||localize("Нет отчёта","No report","Kein Bericht")],[localize("Версия","Version","Version"),r.application||"—"],[localize("Платформа","Platform","Plattform"),r.platform],[localize("Применено / ожидается","Applied / expected","Angewendet / erwartet"),(r.applied??"—")+" / "+(r.expected??"—")],[localize("Загрузка","Download","Download"),(r.received??"—")+" / "+(r.total??"—")],
    [localize("Режим","Mode","Modus"),modeName(r)],[localize("Язык","Language","Sprache"),languages[r.language]],[localize("Громкость","Volume","Lautstärke"),r.volume+"%"],[localize("Источник настроек","Settings from","Einstellungen von"),r.inherit?localize("Группа","Group","Gruppe"):localize("Этот экран","This screen","Dieser Bildschirm")],[localize("Тема","Theme","Design"),themeName(r)+(r.theme?"":localize(" · из группы"," · group"," · Gruppe"))]
  ]:[[localize("Доступ","Access","Zugriff"),r.blocked?localize("Заблокирован","Blocked","Gesperrt"):localize("Разрешён","Allowed","Erlaubt")],[localize("Роль","Role","Rolle"),roles[r.role]],[localize("Посты автора","Posts by author","Beiträge des Autors"),data.items.filter(p=>p.author===r.id).length],[localize("Сеансы","Sessions","Sitzungen"),r.sessions],[localize("Последняя активность","Last activity","Letzte Aktivität"),dateText(r.seen)]]
  show(r.name,groupLabel(group(r.group))+facts(props)+(r.error?hint(localize("Проверьте устройство и повторите загрузку.","Check the device and retry.","Gerät prüfen und erneut versuchen.")):r.online===false?hint(localize("Проверьте питание и подключение к сети. Данные могут устареть.","Check power and network. Data may be stale.","Strom und Netzwerk prüfen. Angaben eventuell veraltet.")):""))
}
function blockMember(r){
  if(!mayEditMember(r)||r.mode)return
  const label=r.blocked?localize("Разблокировать","Unblock","Entsperren"):localize("Заблокировать","Block","Sperren")
  show(label+localize(" пользователя?"," user?"," – Benutzer?"),summary([r])+hint(r.blocked?localize("Пользователь снова сможет войти.","The user can sign in again.","Anmeldung wieder möglich."):localize("Активные сеансы завершатся. Публикации сохранятся.","Sessions will end. Posts are retained.","Sitzungen werden beendet. Beiträge bleiben erhalten.")),label,()=>screenAction({action:r.blocked?"unblock":"block",user_id:r.id}))
}
function removeMember(r){
  if(!mayEditMember(r))return
  const label=r.mode?localize("Удалить экран","Delete screen","Bildschirm löschen"):localize("Удалить пользователя","Delete user","Benutzer löschen")
  const effect=r.mode?localize("Регистрация будет отозвана. Экран перестанет получать обновления. Для повторного подключения потребуется регистрация. Автономный показ может продолжаться до восстановления связи.","Registration will be revoked. Pair again to resume updates. Offline playback can continue until reconnection.","Registrierung wird widerrufen. Für Updates erneut koppeln. Offline-Wiedergabe kann bis zur Verbindung weiterlaufen."):localize("Доступ и сеансы будут отозваны. Посты сохранятся без имени пользователя. Восстановить учётную запись нельзя.","Access and sessions will end. Posts remain without the username. This cannot be undone.","Zugriff und Sitzungen enden. Beiträge bleiben ohne Benutzernamen erhalten. Unwiderruflich.")
  show(label+"?",summary([r])+hint(effect),localize("Удалить","Delete","Löschen"),()=>screenAction(r.mode?{action:"revoke",device_id:r.id,confirm:"yes"}:{action:"delete_account",user_id:r.id}),"danger-sheet")
}


let submitForm
let opener
const field=(label,content)=>`<label class="field">${label}${content}</label>`
const hint=text=>`<p class="hint">${escapeText(text)}</p>`
const nameInput=(label,value="")=>field(label,`<input name="name" maxlength="96" required pattern=".*\\S.*" value="${escapeText(value)}">`)
const selectField=(label,name,choices,value)=>field(label,`<select name="${name}">${options(choices,value)}</select>`)
const check=(label,name,on)=>`<label class="checkline"><input type="checkbox" name="${name}" ${on?"checked":""}>${label}</label>`
const groupField=(selected,omit=-1,label=localize("Группа","Group","Gruppe"))=>selectField(label,"group",accessibleGroups().filter(g=>g.id!==omit).map(g=>[g.id,g.name]),selected)
const cmd=(id,title,symbol,cls="",disabled=false)=>action(id,title,symbol,"menu-command "+cls,title,disabled?"disabled":"")
function closeSheet(){
  if(!modal.open||busy)return
  modal.close()
  modal.replaceChildren()
  opener?.focus({preventScroll:true})
}
function show(title,body,save="",handler=null,cls=""){
  if(!modal.open)opener=document.activeElement
  modal.className=cls
  modal.innerHTML=`<form>
    <div class="bar"><h2 id="modal-title">${escapeText(title)}</h2>${only("close","close",localize("Закрыть","Close","Schließen"))}</div>
    <div class="dialog-body scroll">${body}</div>
    ${save?`<footer>${action("close",localize("Отмена","Cancel","Abbrechen"),"","outline")}<button class="${cls==="danger-sheet"?"danger":"primary"}" type="submit">${escapeText(save)}</button></footer>`:""}
  </form>`
  submitForm=handler
  if(!modal.open)modal.showModal()
  modal.querySelector(".dialog-body").scrollTop=0
  if(cls.includes("popup")&&opener&&innerWidth>760){
    const box=opener.getBoundingClientRect()
    const left=cls.includes("group-picker")?box.left:box.right-modal.offsetWidth
    modal.style.left=Math.max(10,Math.min(left,innerWidth-modal.offsetWidth-12))+"px"
    modal.style.top=Math.max(10,Math.min(box.bottom+6,innerHeight-modal.offsetHeight-12))+"px"
  }else modal.removeAttribute("style")
  const focus=cls==="danger-sheet"?$("footer [data-do=close]"):
    cls.includes("group-picker")&&innerWidth<=760?$(".group-row.active"):
    modal.querySelector(".dialog-body input:not([type=checkbox],[type=radio]),.menu-command:not(:disabled),.dialog-body select")
  const target=innerWidth<=760&&focus?.matches("input,select")?modal.querySelector("[data-do=close]"):focus||modal.querySelector("[data-do=close]")
  target.focus({preventScroll:true})
}
modal.addEventListener("submit",e=>{
  e.preventDefault()
  submitForm?.(Object.fromEntries(new FormData(e.target)))
})
modal.addEventListener("cancel",e=>{
  e.preventDefault()
  closeSheet()
})
modal.addEventListener("click",e=>{
  if(e.target===modal&&modal.classList.contains("popup"))closeSheet()
})
function checkName(form,records,except){
  const field=modal.querySelector("[name=name]")
  const name=form.name.trim()
  if(!records.some(x=>x!==except&&x.name.toLowerCase()===name.toLowerCase()))return true
  field.setCustomValidity(localize("Это имя уже занято. Введите другое.","Name already used. Choose another.","Name bereits vergeben. Anderen wählen."))
  field.oninput=()=>field.setCustomValidity("")
  field.reportValidity()
  return false
}
function showGroups(){
  const entries=accessibleGroups().map(g=>`<div class="group-option" data-name="${escapeText(g.name.toLowerCase())}">
    <button class="group-row ${g.id===ui.group?"active":""}" data-do="group:${g.id}" aria-pressed="${g.id===ui.group}">
      ${marker(g)}<span class="info"><strong>${escapeText(g.name)}</strong>
      <small>${screenCount(assigned(g.id).length)} · ${countText(team(g.id).length)}</small></span>${g.id===ui.group?icon("check"):""}</button>
  </div>`).join("")
  show(localize("Сменить группу","Switch group","Gruppe wechseln"),`<input type="search" id="group-search" aria-label="${localize("Поиск группы","Find group","Gruppe suchen")}" placeholder="${localize("Поиск группы","Find group","Gruppe suchen")}"><div class="group-options">${entries}</div>
    <p class="hint" id="missing" hidden>${localize("Группа не найдена","Group not found","Gruppe nicht gefunden")}</p>`,"",null,"popup group-picker")
  $("#group-search").oninput=e=>{
    const term=e.target.value.toLowerCase().trim()
    modal.querySelectorAll(".group-option").forEach(row=>row.hidden=!row.dataset.name.includes(term))
    $("#missing").hidden=!!modal.querySelector(".group-option:not([hidden])")
  }
}
function groupMenu(g){
  show(g.name,cmd("groupInfo:"+g.id,localize("Информация","Information","Information"),"info")+
    cmd("groupForm:"+g.id,localize("Редактировать группу","Edit group","Gruppe bearbeiten"),"edit")+
    cmd("idle",localize("Бездействие · ","Idle · ","Inaktivität · ")+data.idle+localize(" мин"," min"," Min."),"clock")+
    (g.id===unassigned?"":cmd("groupDelete:"+g.id,localize("Удалить группу","Delete group","Gruppe löschen"),"remove","danger-text")),"",null,"popup")
}
function groupForm(gid) {
  const g=group(gid)
  const fixed=gid===unassigned
  const picker=Object.entries(symbols).map(([id,label])=>
    `<label title="${label}"><input type="radio" name="symbol" value="${id}" aria-label="${label}" ${id===(g?.symbol||"office")?"checked":""}><span>${icon(id)}</span></label>`).join("")
  show(g?localize("Редактировать группу","Edit group","Gruppe bearbeiten"):localize("Создать группу","New group","Neue Gruppe"),(fixed?groupLabel(g):nameInput(localize("Название группы","Group name","Gruppenname"),g?.name)+
    `<fieldset class="symbols"><legend>${localize("Значок группы","Group icon","Gruppensymbol")}</legend><div>${picker}</div></fieldset>`)+
    `<h3>${localize("Настройки экранов","Display settings","Bildschirmeinstellungen")}</h3>`+hint(g?localize("Режим, язык и звук из группы получают ","Group settings apply to ","Gruppeneinstellungen für ")+assigned(g.id).filter(s=>s.inherit).length+localize(" из "," of "," von ")+assigned(g.id).length+localize(" экранов. Собственные темы экранов сохранятся."," screens. Individual themes are kept."," Bildschirme. Eigene Designs bleiben erhalten."):localize("Эти параметры будут использовать экраны с настройками группы.","Used by screens inheriting group settings.","Für Bildschirme mit Gruppeneinstellungen."))+
    displayFields(g||defaults),g?localize("Сохранить","Save","Speichern"):localize("Создать группу","New group","Neue Gruppe"),form=>{
      if(!fixed&&!checkName(form,allGroups(),g))return
      save({op:"group",group:g?.id??ui.group,create:!g,fields:displayValues(form)},localize("Группа сохранена","Group saved","Gruppe gespeichert"))
    })
}
function confirmGroup(gid) {
  if(gid===unassigned)return
  const g=group(gid)
  const materials=contentOf(gid).length
  const affected=materials+assigned(gid).length+team(gid).length
  const describe=id=>{
    const target=group(id)
    return localize("В «","«","«")+target.name+localize("» после переноса будет ","» will have ","» enthält danach ")+screenCount(assigned(id).length+assigned(gid).length)+localize(". Пользователей — ",". Users · ",". Benutzer · ")+(team(id).length+team(gid).length)+localize(", постов — ",", posts · ",", Beiträge · ")+(contentOf(id).length+materials)+". "+
      localize("Экраны получат ленту и наследуемые настройки новой группы.","Screens inherit the destination feed and settings.","Bildschirme übernehmen Inhalte und Einstellungen der Zielgruppe.")+(team(gid).length?localize(" Права сотрудников изменятся."," Staff access will change."," Zugriffsrechte ändern sich."):"")
  }
  show(localize("Удалить группу «","Delete group «","Gruppe löschen «")+g.name+"»?",affected?
    hint(localize("Сохраним все посты (","Keep posts (","Beiträge (")+materials+localize("), экраны (","), screens (","), Bildschirme (")+assigned(gid).length+localize(") и пользователей (",") and users (",") und Benutzer behalten (")+team(gid).length+").")+
    (materials>g.ids.length?hint(localize("Из них только в каталоге — ","Catalog only · ","Nur im Katalog · ")+(materials-g.ids.length)+"."):"")+
    groupField(unassigned,gid,localize("Куда перенести содержимое","Move contents to","Inhalte verschieben nach"))+`<p class="hint" id="effects">${escapeText(describe(unassigned))}</p>`:
    hint(localize("В группе нет материалов, пользователей и экранов.","This group is empty.","Diese Gruppe ist leer.")),localize("Удалить группу","Delete group","Gruppe löschen"),form=>{
      const target=affected?+form.group:unassigned
      save({op:"removeGroup",old:gid,group:target},localize("Группа удалена","Group deleted","Gruppe gelöscht"))
    },"danger-sheet")
  if(affected)modal.querySelector("[name=group]").onchange=e=>$("#effects").textContent=describe(+e.target.value)
}
function showMenu(r,side){
  const key=recordKey(r)
  const g=group(originOf(r))
  let body=hint((side==="all"?(isContent()?localize("Общий каталог","Catalog","Katalog"):localize("Общий список","Directory","Verzeichnis"))+" · ":"")+g.name)
  if(r.kind){
    const queue=g.ids.map(item)
    const ordered=side==="local"&&isAdmin()&&queue.length>1
    body+=cmd("preview:"+key,localize("Предпросмотр","Preview","Vorschau"),"eye")+(r.delivery?cmd("delivery:"+r.id,localize("Доставка","Delivery","Zustellung"),"screen"):"")+
      (canEdit(r)?cmd("edit:"+key,localize("Редактировать","Edit","Bearbeiten"),"edit"):"")+
      (!r.hidden&&copyTargets([r]).length?cmd("copy:"+key,localize("Скопировать в группу","Copy to group","In Gruppe kopieren"),"copy"):"")+
      (canControl(r)&&placed(r)?cmd("visibility:"+key,r.hidden?localize("Показать","Show","Anzeigen"):localize("Скрыть","Hide","Ausblenden"),r.hidden?"eye":"hide"):"")+
      (ordered?`<div class="order-tools">${cmd("move:"+key+":-1",localize("Выше","Up","Hoch"),"up","",r===queue[0])}${cmd("move:"+key+":1",localize("Ниже","Down","Runter"),"down","",r===queue.at(-1))}</div>`:"")+
      (side==="local"&&canControl(r)?cmd("delete:local:"+key,localize("Убрать пост","Remove post","Beitrag entfernen"),"minus"):"")+
      (canControl(r)?cmd("delete:all:"+key,localize("Удалить пост","Delete post","Beitrag löschen"),"remove","danger-text"):"")
  }else{
    body+=cmd("info:"+key,localize("Информация","Information","Information"),"info")
    if(mayEditMember(r)){
      body+=cmd("edit:"+key,localize("Редактировать","Edit","Bearbeiten"),"edit")+
        (mayMove(r)?cmd("relocate:"+key,localize("Перенести в группу","Move to group","In Gruppe verschieben"),"transfer"):"")+
        (r.mode?cmd("service:"+key,localize("Обслуживание экрана","Screen service","Bildschirmwartung"),"settings"):cmd("block:"+key,r.blocked?localize("Разблокировать","Unblock","Entsperren"):localize("Заблокировать","Block","Sperren"),"lock"))+
        cmd("removeMember:"+key,r.mode?localize("Удалить экран","Delete screen","Bildschirm löschen"):localize("Удалить пользователя","Delete user","Benutzer löschen"),"remove","danger-text")
    }
  }
  show(recordTitle(r),body,"",null,"popup item-menu")
}
function summary(records){
  return `<ul class="affected">${records.map(r=>`<li><strong>${escapeText(recordTitle(r))}</strong><small>${escapeText(group(originOf(r)).name)}</small></li>`).join("")}</ul>`
}
function confirmDelete(posts,side) {
  if(!posts.length||!posts.every(canControl))return
  const local=side==="local"
  const one=posts.length===1
  const label=(local?localize("Убрать","Remove","Entfernen"):localize("Удалить","Delete","Löschen"))+(one?localize(" пост"," post"," – Beitrag"):localize(" выбранные посты ("," selected posts ("," – ausgewählte Beiträge (")+posts.length+")")
  const message=local?localize("Только из группы «","Only from «","Nur aus «")+group().name+"». "+(one?localize("Пост останется","The post stays","Der Beitrag bleibt"):localize("Посты останутся","Posts stay","Beiträge bleiben"))+localize(" в общем каталоге. Вернуть можно кнопкой «+»."," in the catalog. Restore with «+»."," im Katalog. Mit «+» wiederherstellen."):
    (one?localize("Пост будет удалён","The post will be deleted","Der Beitrag wird gelöscht"):localize("Выбранные посты будут удалены","Selected posts will be deleted","Ausgewählte Beiträge werden gelöscht"))+localize(" у всех, во всех группах и из общего каталога. Независимые копии сохранятся."," for everyone in every group and in the catalog. Independent copies remain."," für alle in allen Gruppen und im Katalog. Unabhängige Kopien bleiben erhalten.")
  show(label+"?",(local?"":`<strong class="danger-text">${localize("Удаление без возврата. Отменить его нельзя.","Permanent deletion. This cannot be undone.","Endgültige Löschung. Nicht umkehrbar.")}</strong>`)+hint(message)+(!local&&posts.some(p=>p.draft)?hint(localize("Черновики этих постов также будут удалены.","Their drafts will also be deleted.","Entwürfe werden ebenfalls gelöscht.")):"")+summary(posts),local?localize("Убрать из группы","Remove from group","Aus Gruppe entfernen"):localize("Удалить навсегда","Delete forever","Endgültig löschen"),()=>{
    save({op:local?"detach":"delete",ids:posts.map(p=>p.id)},(local?localize("Убрано из группы · ","Removed · ","Entfernt · "):localize("Удалено навсегда · ","Deleted forever · ","Endgültig gelöscht · "))+posts.length,local?{op:"copy",ids:posts.map(p=>p.id),restore:true}:null)
  },"danger-sheet")
}
function copyDialog(posts) {
  const targets=copyTargets(posts)
  if(!targets.length)return
  const first=targets.find(g=>g.id===ui.group)||targets[0]
  show(localize("Скопировать в группу","Copy to group","In Gruppe kopieren"),summary(posts)+selectField(localize("Группа","Group","Gruppe"),"group",targets.map(g=>[g.id,g.name]),first.id)+
    selectField(localize("После копирования","After copying","Nach dem Kopieren"),"state",[["live",localize("Показать в ленте","Show in group","In Gruppe anzeigen")],["hidden",localize("Скрыть для правки","Hide for editing","Zur Bearbeitung ausblenden")]],"live")+
    hint(localize("Копии можно менять независимо от оригиналов. Совпадающие версии пропускаются.","Edit copies independently. Identical versions are skipped.","Kopien unabhängig bearbeiten. Gleiche Versionen werden übersprungen.")),localize("Скопировать","Copy","Kopieren"),form=>copyItems(posts,+form.group,form.state==="hidden"))
}
function moveDialog(records,preferred) {
  if(!records.length||!records.every(mayMove))return
  const omit=records.every(r=>r.group===records[0].group)?records[0].group:-1
  const fallback=omit===unassigned?accessibleGroups().find(g=>g.id!==omit).id:unassigned
  const target=preferred??(omit===ui.group?fallback:ui.group)
  const effects=[records.some(r=>r.mode)?localize("У экранов изменится лента.","Screen content will change.","Bildschirminhalte ändern sich."):"",records.some(r=>!r.mode)?localize("У сотрудников изменятся права на редактирование и выход из киоска.","Editing and exit permissions will change.","Rechte für Bearbeitung und Beenden ändern sich."):""]
  const fixed=preferred!==undefined
  const title=fixed?localize("Перенести в «","Move to «","Verschieben nach «")+group(target).name+"»?":localize("Перенести в группу","Move to group","In Gruppe verschieben")
  show(title,summary(records)+(fixed?"":groupField(target,omit))+hint(effects.join(" ").trim()),localize("Перенести","Move","Verschieben"),form=>{
    const destination=fixed?target:+form.group
    const changed=records.filter(r=>r.group!==destination)
    if(!changed.length)return notify(localize("Все выбранные уже в группе","Already in group","Bereits in Gruppe"),false,true)
    save({op:"move",group:destination,users:changed.filter(r=>!r.mode).map(r=>r.id),devices:changed.filter(r=>r.mode).map(r=>r.id)},localize("Перенесено · ","Moved · ","Verschoben · ")+changed.length)
  })
}

function memberForm(record,type) {
  const person=type==="people"
  if(!record&&!person)return pairScreen()
  if(record&&!mayEditMember(record))return memberInfo(record)
  const title=person?localize("пользователя","user","Benutzer"):localize("экран","screen","Bildschirm")
  const gid=record?.group??unassigned
  const extra=person?
    selectField(localize("Роль","Role","Rolle"),"role",roles.map((name,i)=>[i,name]).filter(([id])=>id>ui.role||ui.role===0),record?.role??2)+field(record?localize("Новый пароль (необязательно)","New password (optional)","Neues Passwort (optional)"):localize("Пароль","Password","Passwort"),'<input id="member-password" type="password" autocomplete="new-password" spellcheck="false" autocapitalize="off" name="password" minlength="12" maxlength="128" '+(record?"":"required")+">"):
    displayFields(record,true)
  show(record?localize("Редактировать ","Edit ","Bearbeiten – ")+title:localize("Добавить ","Add ","Hinzufügen – ")+title,
    nameInput(person?localize("Логин","Login","Anmeldename"):localize("Название экрана","Screen name","Bildschirmname"),record?.name)+(record?groupLabel(group(gid)):groupField(gid))+extra+
    hint(person?localize("Права сотрудника зависят от его группы.","Staff permissions depend on their group.","Rechte hängen von der Gruppe ab."):record.online===false?localize("Нет связи. Экран обновится после подключения.","Offline. Updates resume on reconnect.","Offline. Aktualisierung nach Wiederverbindung."):localize("Собственная тема экрана имеет приоритет над темой группы.","Screen theme overrides group theme.","Bildschirmdesign hat Vorrang.")),record?localize("Сохранить","Save","Speichern"):localize("Добавить","Add","Hinzufügen"),form=>{
      if(!checkName(form,person?data.people:data.screens,record))return
      screenAction(person?{action:record?"edit_account":"create",user_id:record?.id||"",username:form.name,password:form.password,group:form.group??gid,role:["system","admin","staff"][+form.role]}:{...displayValues(form),action:"edit",device_id:record.id})
    })
  if(person){
    const login=modal.querySelector("[name=name]")
    login.maxLength=64
    login.autocapitalize="off"
    login.spellcheck=false
    login.pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{0,63}"
    login.title=localize("Начните с латинской буквы или цифры. Далее можно также использовать точку, дефис и подчёркивание.","Start with a letter A–Z or digit. Dots, hyphens and underscores are also allowed after it.","Mit A–Z oder einer Ziffer beginnen. Danach sind auch Punkt, Bindestrich und Unterstrich erlaubt.")
    login.after(document.createElement("small"))
    login.nextElementSibling.textContent=login.title
    const password=modal.querySelector("[name=password]")
    const toggle=AxisPassword.control(password,modal.dataset.showPassword,localize("Пароль","Password","Passwort"))
    toggle.className="checkline"
    password.closest(".field").after(toggle)
    password.after(document.createElement("small"))
    password.nextElementSibling.textContent=localize("От 12 до 128 символов","12 to 128 characters","12 bis 128 Zeichen")
  }else modal.querySelector("[name=inherit]").onchange=e=>modal.querySelector(".display-fields").hidden=e.target.checked
}
function filters(){
  show(localize("Фильтры","Filters","Filter"),selectField(localize("Группа","Group","Gruppe"),"source",[[-1,localize("Все группы","All groups","Alle Gruppen")],...allGroups().map(g=>[g.id,g.name])],ui.source)+
    (isContent()?check(localize("Показывать описания","Show descriptions","Beschreibungen anzeigen"),"descriptions",ui.descriptions):check(localize("Только экраны без связи","Offline screens only","Nur Offline-Bildschirme"),"offline",ui.offline))+
    (ui.source!==-1||ui.offline||isContent()&&ui.descriptions?action("resetSource",localize("Сбросить фильтры","Clear filters","Filter löschen"),"close","quiet"):""),localize("Применить","Apply","Anwenden"),form=>{
      ui.source=+form.source
      if(isContent())ui.descriptions=!!form.descriptions
      ui.offline=!!form.offline
      if(ui.offline)ui.catalog="screens"
      deselect()
      closeSheet()
      render(true)
    })
}
function profile(){
  show(currentUser().name,cmd("account",localize("Моя учётная запись","My account","Mein Konto"),"person")+cmd("sessions",localize("Мои сеансы","My sessions","Meine Sitzungen"),"clock")+
    (isAdmin()?cmd("access",localize("Доступ и обслуживание","Access and maintenance","Zugriff und Wartung"),"lock"):cmd("pair",localize("Добавить экран","Add screen","Bildschirm hinzufügen"),"screen"))+cmd("training", [localize("Обучение","Training","Schulung"),app.dataset.trainingHold].filter(Boolean).join(" · "),"help","",Boolean(app.dataset.trainingHold)))
}
function help(){
  show(localize("Работа с группой","Group tools","Gruppenwerkzeuge"),`<h3>${localize("Группа","Group","Gruppe")}</h3>${hint(isAdmin()?localize("Нажмите на название, чтобы выбрать группу. Кнопка «⋯» рядом открывает информацию, настройки экранов и общий таймер бездействия. Группа «Нераспределённые» постоянная.","Select the group name to switch. Use ⋯ for details, display settings and the global timer. Unassigned is permanent.","Gruppenname zum Wechseln wählen. ⋯ öffnet Details, Einstellungen und Zeitlimit. Nicht zugewiesen bleibt bestehen."):localize("Рабочую группу назначает администратор. Удалять и скрывать можно только свои посты.","Your administrator assigns your group. Only hide or delete your own posts.","Die Gruppe wird zugewiesen. Nur eigene Beiträge löschen oder ausblenden."))}
    <h3>${localize("Контент","Content","Inhalte")}</h3>${hint(localize("Плюс в каталоге возвращает пост в его группу или добавляет независимую копию в другую. Галочка означает, что такая версия уже есть. «Убрать пост» сохраняет оригинал в каталоге. «Удалить пост» удаляет его у всех без возврата. Независимые копии сохраняются.","Use + to restore a post or copy to another group. Remove keeps the catalog entry. Delete is permanent. Copies survive.","Mit + wiederherstellen oder in andere Gruppe kopieren. Entfernen erhält den Katalogeintrag. Löschen ist endgültig. Kopien bleiben erhalten."))}
    ${hint(localize("Нажмите на пост для предпросмотра на ТВ или в киоске. Для редактирования откройте меню «⋯».","Click a post to preview it. Edit via ⋯.","Beitrag für Vorschau anklicken. Bearbeiten über ⋯."))}
    <h3>${localize("Выбор и порядок","Selection and order","Auswahl und Reihenfolge")}</h3>${hint(localize("Команда «Выбрать» работает внутри одной панели. На компьютере доступны Ctrl и Shift. Администратор меняет порядок перетаскиванием или командами «Выше» и «Ниже».","Select items in one pane with Ctrl or Shift. Administrators can drag posts or move up and down.","Mit Strg oder Umschalt in einem Bereich auswählen. Administratoren ändern die Reihenfolge per Ziehen oder Pfeilen."))}
    <h3>${localize("Экраны и пользователи","Screens and users","Bildschirme und Benutzer")}</h3>${hint(localize("Перенос меняет группу экрана или сотрудника.","Move changes group membership.","Verschieben ändert die Gruppenzugehörigkeit."))}`)
}



let undoSnapshot
let timer
function notify(message,undo=false,close=false){
  if(close)closeSheet()
  clearTimeout(timer)
  notice.innerHTML=`<span>${escapeText(message)}</span>${undo?action("undo",localize("Отменить","Undo","Rückgängig"),"undo"):""}${only("dismiss","close",localize("Закрыть уведомление","Dismiss","Schließen"))}`
  timer=setTimeout(()=>notice.replaceChildren(),undo?8000:4200)
}
function copyItems(records,group,hidden=false,before=null){
  save({op:"copy",ids:records.map(r=>r.id),group,hidden,before},localize("Добавлено в группу","Added to group","Zur Gruppe hinzugefügt"))
}
function toggle(side,key,range) {
  if(!isSelectable(recordByKey(key)))return
  if(ui.selecting!==side)deselect()
  ui.selecting=side
  ui.side=side
  const keys=selectableRecords(side).map(recordKey)
  if(range&&keys.includes(ui.anchor)){
    const [a,b]=[keys.indexOf(key),keys.indexOf(ui.anchor)].sort((x,y)=>x-y)
    keys.slice(a,b+1).forEach(id=>ui.selection.add(id))
  }else{
    if(ui.selection.has(key))ui.selection.delete(key)
    else ui.selection.add(key)
    ui.anchor=key
  }
  render()
}
function runCommand(command,event) {
  const [op,key,extra]=command.split(":")
  const id=Number(key)
  switch(op){
    case "close":return closeSheet()
    case "undo":return restore()
    case "dismiss":return notice.replaceChildren()
    case "help":return help()
    case "profile":return profile()
    case "delivery":return location.assign("/admin/screens?event="+id)
    case "sessions":return location.assign("/admin/sessions")
    case "access":return location.assign("/admin/screens?service=1")
    case "account":return location.assign("/admin")
    case "pair":return pairScreen()
    case "training":if(!app.dataset.trainingHold)location.assign("/admin/training");return
    case "section":
      if(key===ui.page||!isAdmin())return
      history.replaceState(null,"",key==="home"?"/admin/posts":"/admin/screens")
      openSection(key,extra)
      return render(true)
    case "groups":return showGroups()
    case "group":
      closeSheet()
      if(ui.group===id)return
      switchGroup(id)
      return render(true)
    case "configure":return groupMenu(group(id))
    case "groupInfo":return groupInfo(group(id))
    case "idle":return idleForm()
    case "info":return memberInfo(recordByKey(key))
    case "removeMember":return removeMember(recordByKey(key))
    case "block":return blockMember(recordByKey(key))
    case "service":return serviceInfo(recordByKey(key))
    case "groupForm":return groupForm(id)
    case "groupDelete":return confirmGroup(id)
    case "browse":
      resetFilters()
      ui.side="all"
      if(!isContent())ui.catalog=ui.tab
      render(true)
      $(".all .main-action")?.focus({preventScroll:true})
      return
    case "side":
      if(ui.side===key)return
      deselect()
      ui.side=key
      break
    case "tab":
      if((key==="local"?ui.tab:ui.catalog)===extra)return
      ui.side=key
      deselect()
      if(key==="local")ui.tab=extra
      else{
        ui.catalog=extra
        if(extra!=="screens")ui.offline=false
      }
      render()
      $('[data-list="'+key+'"]').scrollTop=0
      return
    case "filter":return filters()
    case "sourceReset":ui.source=-1;deselect();break
    case "offlineReset":ui.offline=false;deselect();break
    case "resetSource":
      ui.source=-1
      ui.offline=false
      if(isContent())ui.descriptions=false
      deselect()
      closeSheet()
      break
    case "reset":resetFilters();closeSheet();break
    case "find":
      ui.find=!ui.find
      if(!ui.find)ui.query=""
      deselect()
      render()
      if(ui.find)$("#query").focus()
      return
    case "grid":ui.grid=!ui.grid;break
    case "create":return isContent()?postForm():memberForm(null,ui.tab)
    case "edit":{
      const r=recordByKey(key)
      return r.kind?postForm(r):memberForm(r,entityType(r))
    }
    case "open":{
      if(ui.selecting===key||event.ctrlKey||event.metaKey||event.shiftKey)return toggle(key,extra,event.shiftKey)
      const record=recordByKey(extra)
      return record.kind?openPreview(record):memberForm(record,entityType(record))
    }
    case "menu":return showMenu(recordByKey(extra),key)
    case "preview":return openPreview(recordByKey(key))
    case "copy":return copyDialog([recordByKey(key)])
    case "relocate":return moveDialog([recordByKey(key)])
    case "visibility":{
      const r=recordByKey(key)
      if(!canControl(r)||!placed(r))return
      return save({op:"toggle",ids:[r.id]},r.hidden?localize("Показано","Shown","Angezeigt"):localize("Скрыто","Hidden","Ausgeblendet"),{op:"toggle",ids:[r.id]})
    }
    case "move":{
      const r=recordByKey(key)
      if(isAdmin()&&r.origin===ui.group)return changeOrder([r],Number(extra))
      return
    }
    case "delete":return confirmDelete([recordByKey(extra)],key)
    case "quick":{
      const record=recordByKey(key)
      if(record.kind)return copyItems([record],ui.group,record.hidden)
      return moveDialog([record],ui.group)
    }
    case "select":{
      ui.side=key
      const picking=ui.selecting===key
      deselect()
      if(!picking)ui.selecting=key
      break
    }
    case "all":{
      const keys=selectableRecords(ui.selecting).map(recordKey)
      ui.selection=new Set(ui.selection.size===keys.length?[]:keys)
      ui.anchor=null
      break
    }
    case "shift":return changeOrder(selectedRecords(),id)
    case "batchCopy":return copyDialog(selectedRecords())
    case "batchRemove":return confirmDelete(selectedRecords(),"local")
    case "batchDelete":return confirmDelete(selectedRecords(),"all")
    case "batchMove":return moveDialog(selectedRecords())
  }
  render()
}

document.addEventListener("click",event=>{
  const button=event.target.closest("[data-do]")
  if(button&&!button.disabled)runCommand(button.dataset.do,event)
})
document.addEventListener("input",event=>{
  if(event.target.id!=="query")return
  const field=event.target
  ui.query=field.value
  if(ui.selecting==="all"){
    deselect()
    $(".all .bulk")?.remove()
  }
  $(".all .select-button").outerHTML=selectButton("all")
  if(isContent())$("#catalog-total").textContent=visibleRecords("all").length
  else $(".all .type-tabs").outerHTML=tabs("all")
  $(".all .rows").innerHTML=rows("all")
  $(".all .rows").scrollTop=0
})
document.addEventListener("keydown",event=>{
  if(modal.open){
    if(modal.classList.contains("popup")&&["ArrowUp","ArrowDown"].includes(event.key)){
      const buttons=[...modal.querySelectorAll(".menu-command:not(:disabled),.group-option:not([hidden]) .group-row")]
      if(!buttons.length)return
      event.preventDefault()
      const current=buttons.indexOf(document.activeElement)
      buttons[current===-1?0:(current+(event.key==="ArrowUp"?-1:1)+buttons.length)%buttons.length].focus()
    }
    return
  }
  if(postPreview.open)return
  if(event.key==="Escape"){
    if(dragging)return endDrag()
    if(ui.selecting){deselect();render()}
    else if(!isContent()&&event.target.id==="query"&&!ui.query){ui.find=false;render();$('[data-do="find"]').focus()}
  }
  if(event.key==="/"&&event.target.id!=="query"){
    event.preventDefault()
    deselect()
    ui.side="all"
    ui.find=!isContent()
    render()
    $("#query").focus()
  }
})
window.addEventListener("resize",()=>{
  if(modal.open&&modal.classList.contains("popup")&&innerWidth>760)closeSheet()
})

let dragging
function clearDrop(){
  document.querySelectorAll(".inserting,.drop-here").forEach(el=>el.classList.remove("inserting","drop-here"))
}
function endDrag(){
  dragging=null
  clearDrop()
}
document.addEventListener("dragstart",e=>{
  const row=e.target.closest(".line-item")
  if(!row||!row.draggable)return
  const {key,side}=row.dataset
  const records=side===ui.selecting&&ui.selection.has(key)?selectedRecords():[recordByKey(key)]
  dragging={side,records}
  e.dataTransfer.effectAllowed=side==="local"?"move":"copy"
  e.dataTransfer.setData("text/plain",records.map(recordTitle).join(", "))
})
document.addEventListener("dragover",event=>{
  if(!dragging)return
  clearDrop()
  const area=event.target.closest('[data-list="local"]')
  if(!area||dragging.side==="all"&&dragging.records.some(p=>p.hidden||!canAdd(p,ui.group)))return
  event.preventDefault()
  event.dataTransfer.dropEffect=dragging.side==="local"?"move":"copy"
  const bounds=area.getBoundingClientRect()
  if(event.clientY<bounds.top+42)area.scrollBy(0,-18)
  if(event.clientY>bounds.bottom-42)area.scrollBy(0,18)
  const lines=[...area.querySelectorAll(".line-item")]
  const before=lines.find(el=>{
    const rect=el.getBoundingClientRect()
    return event.clientY<rect.top+rect.height/2&&!(dragging.side==="local"&&dragging.records.includes(recordByKey(el.dataset.key)))
  })
  area.classList.add("drop-here")
  before?.classList.add("inserting")
})
document.addEventListener("drop",e=>{
  if(!dragging)return
  e.preventDefault()
  const target=e.target.closest(".drop-here")
  const before=$(".inserting")?.dataset.key
  const payload=dragging
  endDrag()
  if(!target)return
  const id=before?recordByKey(before).id:null
  if(payload.side==="local")changeOrder(payload.records,0,id)
  else copyItems(payload.records,ui.group,false,id)
})
document.addEventListener("dragend",endDrag)

const dateText=value=>value?new Date(value*1000).toLocaleString():"—"
const displayValues=form=>({...form,mode:form.mode==="TV"?"tv":"kiosk",inherit:form.inherit?"yes":""})
const memory="content-panel-"+data.me.id
const previous=JSON.parse(sessionStorage.getItem(memory)||"{}")
ui.role=data.me.role
ui.group=isAdmin()&&Number.isInteger(previous.group)&&group(previous.group)?previous.group:data.me.group
openSection(app.dataset.section,app.dataset.section==="team"&&previous.tab==="people"?"people":"")
render()
let busy=false
function restore(){
  if(undoSnapshot)save(undoSnapshot,localize("Изменение отменено","Change undone","Änderung zurückgenommen"))
}
function screenAction(fields){
  const message=fields.action==="create"
    ?localize("Добавлен пользователь ","User added: ","Benutzer hinzugefügt: ")+fields.username+" · "+group(+fields.group).name
    :localize("Сохранено","Saved","Gespeichert")
  save(null,message,null,fields)
}
async function save(command,message,reverse=null,fields=null){
  if(busy)return
  busy=true
  const headers={"X-CSRF-Token":$('meta[name="csrf-token"]').content}
  if(command)headers["Content-Type"]="application/json"
  const body=command?JSON.stringify({revision:data.revision,group:ui.group,...command}):new URLSearchParams({...fields,workspace_revision:data.revision,workspace_snapshot:"1"})
  const form=modal.querySelector("form")
  const submit=form?.querySelector("button[type=submit]")
  const caption=submit?.textContent
  const enabled=[...modal.querySelectorAll("button:enabled,input:enabled,select:enabled,textarea:enabled")]
  form?.setAttribute("aria-busy","true")
  if(submit)submit.textContent=localize("Сохранение…","Saving…","Speichern…")
  enabled.forEach(control=>control.disabled=true)
  try{
    const response=await fetch(command?"/admin/workspace/action":"/admin/screens",{method:"POST",headers,body})
    if(response.status===401||response.redirected)return location.reload()
    if(response.status===429)throw Error(localize("Слишком много попыток. Подождите и повторите.","Too many attempts. Wait and try again.","Zu viele Versuche. Bitte warten und erneut versuchen."))
    if(!response.ok)throw Error(response.status===409?localize("Данные изменились. Обновите страницу.","Data changed. Refresh the page.","Daten geändert. Seite neu laden."):localize("Проверьте значения и права доступа.","Check values and permissions.","Werte und Rechte prüfen."))
    const result=await response.json()
    if(result.panel)data=result.panel
    else{
      const fresh=await fetch("/admin/workspace/status",{cache:"no-store"})
      if(!fresh.ok)throw Error(localize("Проверьте результат после обновления страницы.","Refresh to check the result.","Neu laden und Ergebnis prüfen."))
      data=await fresh.json()
    }
    undoSnapshot=reverse?{...reverse,group:ui.group,revision:data.revision}:null
    if(result.group!=null&&command?.op!=="move")ui.group=result.group
    if(!group(ui.group))ui.group=data.me.group
    if(!group(ui.source))ui.source=-1
    busy=false
    closeSheet()
    deselect()
    render()
    notify(message,!!reverse)
  }catch(error){
    const text=error instanceof TypeError?localize("Связь потеряна. Обновите страницу и проверьте результат.","Connection lost. Refresh to check the result.","Verbindung verloren. Neu laden und Ergebnis prüfen."):error.message
    if(modal.open){
      modal.querySelector(".problem")?.remove()
      modal.querySelector(".dialog-body").insertAdjacentHTML("afterbegin",'<p role="alert" class="problem">'+escapeText(text)+'</p>')
      modal.querySelector(".dialog-body").scrollTop=0
    }else notify(text)
  }finally{
    busy=false
    form?.removeAttribute("aria-busy")
    if(submit)submit.textContent=caption
    enabled.forEach(control=>control.disabled=false)
  }
}
let refreshing=false
function visibleStatus(snapshot){
  return JSON.stringify([
    snapshot.screens.map(s=>[s.id,s.online,!!s.error]),
    snapshot.items.map(p=>[p.id,p.delivery?.selected,p.delivery?.applied])
  ])
}
function skipRefresh(){
  return document.hidden||busy||modal.open||postPreview.open||dragging||document.activeElement?.id==="query"
}
setInterval(async()=>{
  if(refreshing||skipRefresh())return
  refreshing=true
  const original=data
  try{
    const response=await fetch("/admin/workspace/status",{cache:"no-store"})
    if(response.status===401)return location.reload()
    if(!response.ok)throw Error()
    const fresh=await response.json()
    if(original!==data||skipRefresh())return
    if(fresh.me.id!==data.me.id||fresh.me.role!==ui.role||fresh.me.group!==data.me.group)return location.reload()
    const changed=fresh.revision!==data.revision
    const repaint=changed||visibleStatus(fresh)!==visibleStatus(data)
    if(changed){
      deselect()
      undoSnapshot=null
      notify(localize("Данные обновлены","Data updated","Daten aktualisiert"))
    }
    data=fresh
    if(!group(ui.group))ui.group=data.me.group
    if(!group(ui.source))ui.source=-1
    if(repaint)render(false,true)
  }catch{notify(localize("Нет связи. Данные могут устареть.","Offline. Data may be stale.","Offline. Angaben eventuell veraltet."))}
  finally{refreshing=false}
},15000)
