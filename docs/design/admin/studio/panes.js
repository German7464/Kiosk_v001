function masthead(){
  const profile=currentUser()
  return `<header class="mast">
    <button class="brand" data-do="section:home"><img src="../../../kiosk/static/img/screen-axis.png" alt=""><span>SCREEN AXIS<small>Панель администратора</small></span></button>
    <nav aria-label="Разделы">${[["home","Контент","layers"],["team","Экраны и пользователи","screen"]].filter(([key])=>key==="home"||isAdmin()).map(([key,title,symbol])=>
      action("section:"+key,title,symbol,"",title,ui.page===key?'aria-current="page"':"")).join("")}</nav>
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
    <button class="choose-group" data-do="groups" aria-haspopup="dialog" aria-label="Сменить группу. ${escapeText(g.name)}">
      ${marker(g)}<span class="info"><small>Группа</small><strong>${escapeText(g.name)}</strong></span>
      <i class="drop-arrow">${icon("down")}</i>
    </button>
    ${isAdmin()?`<div class="group-tools">
      ${only("configure:"+g.id,"more","Действия с группой «"+g.name+"»","outline",'aria-haspopup="dialog"')}
      ${action("groupForm:new","Создать группу","add","outline create-group")}
    </div>`:""}
    <div class="context-status">
      <span>${icon(g.shared?"link":"lock")}${g.shared?"Общая лента":"Своя лента"}</span>
      ${isAdmin()?action("section:team:screens",screenCount(units.length),"screen","quiet")+action("section:team:people",countText(team(g.id).length),"users","quiet"):""}
      ${offline?`<span class="offline"><i class="warn-dot"></i>Нет связи · ${offline}</span>`:""}
    </div>
  </div>`
}
function mobileTabs(){
  return `<div class="switch-pane">${[["local","В группе","layers"],["all",isContent()?"Каталог":"Общий список","library"]].map(([key,name,symbol])=>action("side:"+key,name,symbol,"",name,`aria-pressed="${ui.side===key}"`)).join("")}</div>`
}
function selectButton(side) {
  const active=ui.selecting===side
  const label=active?"Готово":"Выбрать"
  return action("select:"+side,label,active?"check":"select","select-button "+(active?"accent":"outline"),label,`aria-pressed="${active}"`)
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
  const all=visibleRecords(side)
  const none=!selected.length
  const button=(cmd,label,symbol,cls,active=true)=>action(cmd,label,symbol,cls,label,none||!active?"disabled":"")
  const local=side==="local"
  return `<div class="bulk">
    ${action("all",selected.length===all.length&&all.length?"Снять все":"Все","select","quiet")}
    <span class="bulk-total" role="status">Выбрано · ${selected.length}</span>
    <div class="bulk-commands">
      ${isContent()?`
        ${local && isAdmin()?[-1,1].map(n=>only("shift:"+n,n===-1?"up":"down",n===-1?"Выше":"Ниже","outline",none?"disabled":"")).join(""):""}
        ${button("batchCopy","Копировать","copy","outline",selected.every(p=>!p.hidden))}
        ${button("batchDelete","Удалить","remove","danger-text",selected.every(canControl))}`:
        button("batchMove","Перенести","transfer","outline",selected.every(mayMove))}
    </div>
    ${!none && (isContent()?!selected.every(canControl):!selected.every(mayMove))?'<small>В выборе есть защищённые записи.</small>':""}
  </div>`
}

const thumb=post=>`<span class="thumbnail">${asset(post)}${post.kind==="photo"?"":`<i>${icon(post.kind==="game"?"game":"play")}</i>`}</span>`
const status=(active,label)=>`<span class="state ${active?"live":"paused"}"><i></i>${label}</span>`
const checkbox=on=>`<span class="tick ${on?"ticked":""}">${on?icon("check"):""}</span>`

function visual(record){
  if(isContent())return thumb(record)
  if(record.mode)return `<i class="device-icon">${icon(record.mode==="TV"?"screen":"phone")}</i>`
  return `<b class="portrait tone${record.id%4}">${escapeText(identity(record.name))}</b>`
}
function metadata(r,local){
  const origin=group(originOf(r))
  const place=escapeText(origin.name)
  if(r.kind){
    const author=data.people[r.author]
    return `<small class="meta-pair"><span>${icon(r.kind)}${details(r).replace(" с"," с")}</span><span>${local?escapeText(author.name):place}</span></small>
      ${ui.descriptions?`<small class="description">${escapeText(r.description)}</small>`:""}`
  }
  return `<small>${r.mode?(r.mode==="TV"?"ТВ":"Киоск"):roles[r.role]} · ${place}</small>`
}
function indicator(r,local) {
  if(r.kind){
    if(!placed(r))return status(false,"Только в каталоге")
    if(r.hidden)return status(false,"Скрыто")
    if(local)return status(true,r.kind==="game"?"Доступна":"Опубликован")
    return ""
  }
  if(r.mode)return status(r.online,r.online?"В сети":"Нет связи")
  return r.role===0?`<span class="protected">${icon("lock")}Защищён</span>`:""
}
function quickAction(record) {
  const key=recordKey(record)
  const present=record.kind?copyIn(record,ui.group):originOf(record)===ui.group
  if(present)return `<span class="included" role="img" aria-label="Уже в группе" title="Уже в группе">${icon("check")}</span>`
  if(record.kind && record.hidden || !record.kind && !mayMove(record))return ""
  return only("quick:"+key,record.kind?"add":"transfer",(record.kind?"Добавить в «":"Перенести в «")+group().name+"»","quick")
}
function recordRow(record,side,index) {
  const local=side==="local"
  const key=recordKey(record)
  const picking=ui.selecting===side
  const selected=picking&&ui.selection.has(key)
  const ordered=isContent()&&local
  const drag=isContent()&&(!local&&!record.hidden||local&&isAdmin())
  const name=recordTitle(record)
  return `<article class="line-item ${selected?"chosen":""}" data-key="${key}" data-side="${side}" draggable="${drag}">
    ${ordered&&isAdmin()?`<i class="grip">${icon("grip")}</i>`:""}
    <button class="main-action" data-do="open:${side}:${key}" ${picking?`aria-pressed="${selected}"`:'aria-haspopup="dialog"'}>
      ${picking?checkbox(selected):ordered?`<span class="ordinal">${index+1}</span>`:""}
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
  if(!records.length)return local?empty("В группе пока нет записей",action("browse",isContent()?"Открыть каталог":"Открыть общий список","library","outline")):empty("Ничего не найдено",action("reset","Сбросить фильтры","close","outline"))
  return records.map((r,i)=>recordRow(r,side,i)).join("")
}
function pane(side){
  const local=side==="local"
  const title=local?(isContent()?"Контент группы":"Состав группы"):(isContent()?"Общий каталог":"Общий список")
  return `<section class="pane ${side}" aria-label="${title}">
    <div class="pane-heading"><h1>${title}</h1>
      <div class="commands">${selectButton(side)}${local?action("create","Создать","add","primary"):""}</div>
    </div>
    <div class="pane-tools">
      ${tabs(side)}
      ${local?"":`<div class="utilities">
        ${only("find","search","Поиск",ui.query||ui.find?"accent":"outline")}
        ${only("filter","filter","Фильтры",ui.source!==-1||ui.offline||ui.descriptions?"accent":"outline")}
        ${isContent()?only("grid",ui.grid?"list":"grid",ui.grid?"Список":"Плитки","outline"):""}
      </div>`}
    </div>
    ${!local?`<div class="search-tools" ${!ui.find&&!ui.query&&ui.source===-1&&!ui.offline?"hidden":""}>
      <label class="catalog-search" ${!ui.find&&!ui.query?"hidden":""}>${icon("search")}<input type="search" id="query" aria-label="Поиск" placeholder="${isContent()?"Название, описание или группа":"Устройство, имя или группа"}" value="${escapeText(ui.query)}"></label>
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
