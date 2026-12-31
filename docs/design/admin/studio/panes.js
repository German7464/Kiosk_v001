function masthead(){
  const profile=currentUser()
  return `<header class="mast">
    <div class="brand"><img src="../../../kiosk/static/img/screen-axis.png" alt=""><span>SCREEN AXIS<small>Панель администратора</small></span></div>
    ${isAdmin()?`<nav aria-label="Разделы">${[["home","Контент","layers"],["team","Экраны и пользователи","screen"]].map(([key,title,symbol])=>
      action("section:"+key,title,symbol,"",title,ui.page===key?'aria-current="page"':"")).join("")}</nav>`:""}
    <div class="tools">${self===top?only("phone","phone","Мобильная версия","test-phone"):""}
      ${only("help","help","Как пользоваться","help-button")}
      <button class="profile" data-do="profile" title="Профиль и смена роли"><b class="avatar">${escapeText(identity(profile.name))}</b>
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
    <button class="choose-group" title="${escapeText(g.name)}" ${isAdmin()?'data-do="groups" aria-haspopup="dialog" aria-label="Сменить группу. '+escapeText(g.name)+'"':'disabled'}>
      ${marker(g)}<span class="info"><small>Группа</small><strong>${escapeText(g.name)}</strong></span>
      ${isAdmin()?`<i class="drop-arrow">${icon("down")}</i>`:""}
    </button>
    ${isAdmin()?`<div class="group-tools">
      ${only("configure:"+g.id,"more","Действия с группой «"+g.name+"»","outline",'aria-haspopup="dialog"')}
      ${action("groupForm:new","Создать группу","add","outline create-group")}
    </div>`:""}
    <div class="context-status">
      ${isAdmin()&&isContent()?`<span>${icon("screen")}${screenCount(units.length)}</span><span>${icon("users")}${countText(team(g.id).length)}</span>`:""}
      ${offline?`<span class="offline">${icon("disconnected")}Нет связи · ${offline}</span>`:""}
      ${units.some(s=>s.error)?`<span class="offline">${icon("alert")}Ошибки · ${units.filter(s=>s.error).length}</span>`:""}
    </div>
  </div>`
}
function mobileTabs(){
  return `<div class="switch-pane">${[["local","В группе","layers"],["all",isContent()?"Каталог":"Общий список","library"]].map(([key,name,symbol])=>action("side:"+key,name,symbol,"",name,`aria-pressed="${ui.side===key}"`)).join("")}</div>`
}
function selectButton(side) {
  const active=ui.selecting===side
  const label=active?"Готово":"Выбрать"
  return action("select:"+side,label,active?"check":"select","select-button "+(active?"accent":"outline"),label,`aria-pressed="${active}" ${!active&&!selectableRecords(side).length?"disabled":""}`)
}
function tabs(side) {
  const local=side==="local"
  const records=local?localRecords():catalogRecords()
  const choices=local?categories():[["all","Все",""],...categories()]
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
    ${action("all",selected.length===all.length&&all.length?"Снять выбор":"Выбрать все","select","quiet")}
    <span class="bulk-total" role="status">Выбрано · ${selected.length}</span>
    <div class="bulk-commands">
      ${isContent()?`
        ${local && isAdmin()?[-1,1].map(n=>only("shift:"+n,n===-1?"up":"down",n===-1?"Выше":"Ниже","outline",movable(n)?"":"disabled")).join(""):""}
        ${button("batchCopy","Копировать","copy","outline",selected.every(p=>!p.hidden)&&copyTargets(selected).length)}
        ${local?button("batchRemove","Убрать","minus","outline",selected.every(canControl)):""}
        ${button("batchDelete","Удалить","remove","danger-text",selected.every(canControl))}`:
        button("batchMove","Перенести","transfer","outline",selected.every(mayMove))}
    </div>
    ${!none&&isContent()&&!selected.every(canControl)?'<small>Удалять можно только свои посты.</small>':""}
    ${selected.some(p=>p.hidden)?'<small>Скрытые посты нельзя копировать.</small>':""}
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
    const author=data.people.find(p=>p.id===r.author)
    return `<small class="meta-pair"><span>${icon(r.kind)}${details(r)}</span><span>${local?escapeText(author?.name||"Удалённый пользователь"):place}</span></small>
      ${!local&&ui.descriptions&&r.description?`<small class="description">${escapeText(r.description)}</small>`:""}`
  }
  return `<small>${r.mode?(r.mode==="TV"?"ТВ":"Киоск"):roles[r.role]}${local?"":" · "+place}</small>`
}
function indicator(r,local) {
  if(r.kind){
    if(!placed(r))return status(false,r.hidden?"В каталоге · скрыт":"Только в каталоге")
    if(r.hidden)return status(false,"Скрыт")
    if(local)return status(true,"Опубликован")
    return ""
  }
  if(r.mode){
    if(!r.online||r.error)return `<span class="state issue">${icon(r.online?"alert":"disconnected")}${r.online?"Ошибка":"Нет связи"}</span>`
    return status(true,"В сети")
  }
  if(r.blocked)return status(false,"Заблокирован")
  return !mayEditMember(r)?`<span class="protected">${icon("lock")}Защищён</span>`:""
}
function quickAction(record) {
  const key=recordKey(record)
  const present=record.kind?copyIn(record,ui.group):originOf(record)===ui.group
  if(present)return `<span class="included" role="img" aria-label="Уже в группе" title="Уже в группе">${icon("check")}</span>`
  if(record.kind?!canAdd(record,ui.group):!mayMove(record))return ""
  const verb=record.kind?(record.origin===ui.group?"Вернуть в «":"Добавить копию в «"):"Перенести в «"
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
    <button class="main-action" data-do="open:${side}:${key}" ${picking?`aria-pressed="${selected}" ${isSelectable(record)?"":"disabled"}`:'aria-haspopup="dialog"'} ${record.kind&&!picking?'title="Предпросмотр"':""}>
      ${picking&&isSelectable(record)?checkbox(selected):ordered?`<span class="ordinal">${index+1}</span>`:""}
      ${visual(record)}
      <span class="info"><strong>${escapeText(name)}</strong>${metadata(record,local)}${indicator(record,local)}</span>
    </button>
    ${!picking?`<div class="row-actions">
      ${local?"":quickAction(record)}
      ${only("menu:"+side+":"+key,"more","Действия · "+name,"more-button",'aria-haspopup="dialog"')}
    </div>`:""}
  </article>`
}
function rows(side){
  const local=side==="local"
  const records=visibleRecords(side)
  if(!records.length){
    if(local){
      const what=isContent()?"постов":ui.tab==="screens"?"экранов":"пользователей"
      const browse=action("browse",isContent()?"Открыть каталог":"Открыть общий список","library","outline")
      return empty("В группе пока нет "+what,browse)
    }
    if(hasFilters())return empty("Ничего не найдено",action("reset","Сбросить фильтры","close","outline"))
    return empty(isContent()?"В каталоге пока нет постов":"Список пуст")
  }
  return records.map((r,i)=>recordRow(r,side,i)).join("")
}
function playbackSummary(){
  const {count,duration}=feedSummary()
  const label="В ленте"
  return `<div class="playback">${icon("layers")}${label} <em>${count}</em>
    ${duration?`<span>${icon("clock")}${duration}</span>`:""}</div>`
}
function searchBox(){
  return `<label class="catalog-search">${icon("search")}<input type="search" id="query" aria-label="Поиск" placeholder="${isContent()?"Поиск по каталогу":"Экран, имя или группа"}" value="${escapeText(ui.query)}"></label>`
}
function pane(side){
  const local=side==="local"
  const title=local?(isContent()?"Посты группы":"Состав группы"):(isContent()?"Общий каталог":"Общий список")
  const heading=local?title.replace(" группы",'<span class="wide-title"> группы</span>'):title
  const createLabel=isContent()?"Создать пост":ui.tab==="screens"?"Добавить экран":"Добавить пользователя"
  const createButton=action("create",isContent()?"Создать":"Добавить","add","primary",createLabel)
  const showSearch=!isContent()&&(ui.find||ui.query)
  const filtered=ui.source!==-1||ui.offline
  return `<section class="pane ${side}" aria-label="${title}">
    <div class="pane-heading"><h1>${heading}${!local&&isContent()?` <em id="catalog-total">${visibleRecords(side).length}</em>`:""}</h1>
      <div class="commands">${selectButton(side)}${local&&ui.selecting!==side?createButton:""}</div>
    </div>
    <div class="pane-tools">
      ${isContent()?(local?playbackSummary():searchBox()):tabs(side)}
      ${local?"":`<div class="utilities">
        ${isContent()?"":only("find","search",showSearch?"Закрыть поиск":"Поиск",showSearch?"accent":"outline")}
        ${only("filter","filter","Фильтры",filtered||isContent()&&ui.descriptions?"accent":"outline")}
        ${isContent()?only("grid",ui.grid?"list":"grid",ui.grid?"Список":"Плитки","outline"):""}
      </div>`}
    </div>
    ${!local&&(showSearch||filtered)?`<div class="search-tools">
      ${showSearch?searchBox():""}
      ${ui.source===-1?"":action("sourceReset",group(ui.source).name,"close","accent filter-tag")}
      ${ui.offline?action("offlineReset","Нет связи","close","accent filter-tag"):""}
    </div>`:""}
    ${toolbar(side)}
    <div class="rows scroll ${!local&&ui.grid&&isContent()?"gallery":""}" data-list="${side}">${rows(side)}</div>
  </section>`
}

function render(reset=false){
  const active=document.activeElement?.dataset.do
  const scrolls=[...app.querySelectorAll(".rows")].map(el=>el.scrollTop)
  app.innerHTML=masthead()+`<main class="workarea" data-side="${ui.side}">${contextBar()}${mobileTabs()}<div class="panes">${pane("local")}${pane("all")}</div></main>`
  if(!reset)app.querySelectorAll(".rows").forEach((el,i)=>el.scrollTop=scrolls[i]||0)
  if(active)app.querySelector('[data-do="'+active+'"]')?.focus({preventScroll:true})
}
