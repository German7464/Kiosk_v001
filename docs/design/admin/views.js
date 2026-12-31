const layouts = [
  ["01-workspace", "Рабочее пространство", "Слева группы, в центре порядок показа, справа каталог. Лучше всего для ежедневной работы. На телефоне лента и каталог открываются по очереди."],
  ["02-library", "Медиатека", "Крупные обложки ускоряют поиск по изображению. Удобно для редактора. Для сверки нескольких групп их придётся переключать."],
  ["03-board", "Доска групп", "Сравнивайте несколько очередей и копируйте материалы между ними. При большом числе групп потребуется горизонтальная прокрутка."],
  ["04-matrix", "Матрица", "Видно, где используется каждый материал. Хорошо для массовых назначений. Для проверки порядка и вида показа нужно открыть группу."]
]
const rank = layouts.findIndex(([file]) => file.endsWith(view)) + 1
paths.game="M9 6h6q5-2 6 5l1 6q0 5-5 1l-2-2H9l-2 2q-5 4-5-1l1-6q1-7 6-5ZM6 11h4m-2-2v4m7-1h.1m2-2h.1"
formats.game="Игра"
const samples = [
  ...postSamples.slice(0,5),
  ["game","Квиз о компании",0,2,"Десять вопросов о команде и наших продуктах.","game"],
  ...postSamples.slice(5,9),
  ["skyline","Узнай город",0,0,"Угадайте город по фотографии.","game"],
  postSamples[9],
  ["lights","Ночная смена",0,1,"Тренировка внимания на время.","game"]
]
const items = samples.map(([image,title,time,origin,description,kind="photo"],id) =>
  ({id,image,title,time,origin,description,kind}))
const groups = [
  ["Офис Москва","office",[0,1,2,3,10]], ["Склад Север","box",[6,8,1,12]],
  ["Столовая","coffee",[4,2,11,5]], ["Офис Казань","map",[7,9,3,10]]
].map(([name,symbol,ids],id)=>({name,symbol,ids,id,shared:false,volume:40,mode:"TV",language:"Русский"}))
const catalogOrder = [0,4,5,6,2,7,8,1,9,10,3,11,12]
const base = {items:catalogOrder.map(id=>items[id]), groups, screens, people}
let data = structuredClone(base)
const ui = {
  page:"home",group:0,role:0,tab:view==="library"?"library":"feed",
  type:"all",origin:-1,search:"",games:false,slide:0,selecting:"",selection:new Set(),anchor:null,
  descriptions:false,grid:view==="library",screenFilter:-1,offline:false
}
const groupItems = (id=ui.group,games=ui.games) => group(id).ids.map(item).filter(x=>(x.kind==="game")===games)
const playback = (id,games) => [...new Set(audience(id).flatMap(g=>groupItems(g.id,games)))]
const allowed = () => ui.role===2?[group(0)]:data.groups
const details = it => formats[it.kind]+(it.time?" · "+it.time+" с":" · Интерактив")
const filterItems = () => data.items.filter(it =>
  (ui.origin<0 || it.origin===ui.origin) &&
  (ui.type==="all" || (ui.type==="posts" ? it.kind!=="game" : it.kind===ui.type)) &&
  (it.title+" "+it.description).toLocaleLowerCase().includes(ui.search.toLocaleLowerCase().trim()))
const groupOptions = (id,all=false) => options([...(all?[[-1,"Все группы"]]:[]),...allowed().map(g=>[g.id,g.name])],id)

function nav() {
  const links = [["home",view==="library"?"Медиатека":"Группы и контент",view==="library"?"grid":"layers","Контент"],["screens","Экраны","screen"],["users","Пользователи","users","Доступ"],["settings","Настройки","settings"]]
  return `<nav aria-label="Разделы панели">${links.filter(([id])=>ui.role!==2||["home","screens"].includes(id)).map(([id,name,symbol,short])=>
    `<button data-do="page:${id}" ${ui.page===id?'aria-current="page"':""}>${icon(symbol)}<span>${name}</span><small>${short||name}</small></button>`).join("")}</nav>`
}

function header() {
  return `<header class="mast">
    <button class="brand" data-do="page:home"><img src="../../../kiosk/static/img/screen-axis.png" alt=""><span>SCREEN AXIS<small>Панель администратора</small></span></button>
    ${nav()}
    <div class="tools">
      ${self===top?only("phone","phone","Посмотреть на смартфоне","phone-test"):""}
      <button class="switcher" data-do="compare" title="Сравнить макеты"><span>Макет</span> ${rank} / 4 ${icon("down")}</button>
      <button class="avatar" data-do="profile" aria-label="Профиль и смена роли" title="${roles[ui.role]}">${["АВ","ИП","ЕС"][ui.role]}</button>
    </div>
  </header>`
}

function marker(g) {
  return `<i class="marker tone${g.id%4}">${icon(g.symbol)}</i>`
}

function groupPick(g,command="group") {
  const devices=assigned(g.id)
  return `<button data-do="${command}:${g.id}" class="group-link ${ui.group===g.id?"active":""}" data-drop="${g.id}">
    ${marker(g)}<span class="info"><strong>${escapeText(g.name)}</strong><small>${screenCount(devices.length)}
    ${devices.some(d=>!d.online)?'<i class="warn-dot" title="Есть экран без связи"></i>':""}</small></span>${icon("right")}</button>`
}

function sidebar() {
  const n = data.screens.filter(d=>d.online).length
  return `<aside class="tree">
    <div class="bar"><h2>Группы</h2>${ui.role!==2?only("editGroup:new","add","Создать группу","soft"):""}</div>
    <div class="scroll">${allowed().map(g=>groupPick(g)).join("")}</div>
    <div class="tree-foot">
      <button class="health" data-do="page:screens">
        <b>${icon("screen")}Состояние экранов</b>
        <span><i class="ok-dot"></i>В сети <strong>${n}</strong></span>
        <span><i class="warn-dot"></i>Нет связи <strong>${data.screens.length-n}</strong></span>
      </button>
      ${action("help","Как пользоваться","help","quiet")}
    </div>
  </aside>`
}

function groupTitle(g) {
  return `<div class="heading">
    <div class="name">
      <button data-do="pick" class="pick" title="Сменить группу"><h1>${escapeText(g.name)}</h1>${icon("down")}</button>
      <div class="meta">
        <button data-do="devices:${g.id}">${icon("screen")}${screenCount(assigned(g.id).length)}</button>
        <span>·</span><button data-do="editGroup:${g.id}">${icon(g.shared?"link":"lock")}${g.shared?"Общая лента":"Своя лента"}</button>
      </div>
    </div>
    ${ui.role!==2?only("editGroup:"+g.id,"settings","Настроить группу","outline"):""}
  </div>`
}

function hero() {
  const list=playback(ui.group,ui.games)
  if(!list.length) return ""
  const at=ui.slide%list.length
  const it=list[at]
  return `<div class="hero">
    ${asset(it)}
    <div class="hero-top"><button data-do="preview:${ui.group}:${at}" class="glass">${icon("play")}Предпросмотр</button>
    ${only("preview:"+ui.group+":"+at,"expand","Открыть на весь экран","glass")}</div>
    <div class="hero-bottom">
      <button class="caption" data-do="preview:${ui.group}:${at}"><strong>${escapeText(it.title)}</strong><small>${escapeText(it.description)}</small></button>
      ${list.length>1?`<div class="arrows">${only("step:-1","left","Предыдущий материал","glass")}<span>${at+1} / ${list.length}</span>${only("step:1","right","Следующий материал","glass")}</div>`:""}
    </div>
  </div>`
}

function feedTabs(id,showCounts=true) {
  return `<div class="tabrow">
    ${["Посты","Игры"].map((label,i)=>`<button data-do="kind:${i}" aria-pressed="${ui.games===!!i}">${icon(i?"game":"photo")}${label}${showCounts?`<em>${groupItems(id,!!i).length}</em>`:""}</button>`).join("")}
    ${showCounts && ui.role!==2?action("select:feed",ui.selecting==="feed"?"Готово":"Выбрать","select","quiet"):""}
  </div>`
}

function tick(selected) {
  return `<i class="tick ${selected?"ticked":""}">${selected?icon("check"):""}</i>`
}

function row(it,g,i) {
  const selecting=ui.selecting==="feed" && ui.group===g.id
  const selected=selecting && ui.selection.has(it.id)
  const attrs=`data-drag="${g.id}" data-id="${it.id}" draggable="${ui.role!==2}"`
  return `<div class="entry ${selected?"chosen":""}" ${attrs}>
    ${ui.role!==2?`<span class="handle">${icon("grip")}</span>`:""}
    <button class="entry-body" data-do="row:${g.id}:${it.id}" ${selecting?`aria-pressed="${selected}"`:""}>
      ${selecting?tick(selected):`<span class="num">${i+1}</span>`}
      <span class="thumb">${asset(it)}</span>
      <span class="info"><strong>${escapeText(it.title)}</strong><small>${icon(it.kind)}${details(it)}</small></span>
    </button>
    ${only("item:"+g.id+":"+it.id,"more","Действия с материалом «"+it.title+"»","muted")}
  </div>`
}

function feedList(g) {
  const list=groupItems(g.id)
  return `<div class="queue" data-drop="${g.id}">
    ${list.map((it,i)=>row(it,g,i)).join("")||empty(ui.games?"В группе пока нет игр":"В группе пока нет постов")}
    ${action("browse:"+g.id,"Добавить из каталога","add","dashed")}
  </div>`
}

function feed() {
  return `<section class="feed scroll">${groupTitle(group())}
    ${view==="workspace"?hero():action("preview:"+ui.group,"Предпросмотр группы","play","outline wide")}
    ${feedTabs(ui.group)}
    ${feedList(group())}
  </section>`
}

function searchbar() {
  return `<div class="searchbar">
    <label class="search">${icon("search")}<input type="search" id="query" placeholder="Поиск по каталогу" value="${escapeText(ui.search)}" aria-label="Поиск по каталогу"></label>
    ${only("filters","filter","Фильтр по группе и описания",ui.origin!==-1||ui.descriptions?"accent":"outline")}
  </div>`
}

function filterTabs() {
  const types=[["all","Все"],["posts","Посты"],["game","Игры"]]
  return `<div class="filters">${types.map(([key,label])=>action("type:"+key,label,"",ui.type===key?"accent":"",label,`aria-pressed="${ui.type===key}"`)).join("")}
    ${view!=="matrix"?only("select:library","select",ui.selecting==="library"?"Завершить выбор":"Выбрать несколько",ui.selecting==="library"?"accent":"muted"):""}
  </div>
  ${ui.origin!==-1?action("origin","Источник · "+group(ui.origin).name,"close","tag"):""}`
}

function card(it) {
  const included=group().ids.includes(it.id)
  const selecting=ui.selecting==="library"
  const selected=selecting && ui.selection.has(it.id)
  return `<article class="card ${selected?"chosen":""}" data-drag="library" data-id="${it.id}" draggable="true">
    <button class="card-body" data-do="card:${it.id}" ${selecting?`aria-pressed="${selected}"`:""}>
      <span class="cover">${asset(it)}<span class="format">${icon(it.kind)}${it.time?it.time+" с":"Игра"}</span></span>
      <span class="info"><strong>${escapeText(it.title)}</strong>
        <small>${icon(it.kind)}${ui.grid?escapeText(group(it.origin).name):details(it)}</small>
        ${ui.descriptions?`<small class="description">${escapeText(it.description)}</small>`:""}
      </span>
    </button>
    ${selecting?`<button class="square add-card" data-do="card:${it.id}" aria-label="Выбрать ${escapeText(it.title)}" aria-pressed="${selected}">${tick(selected)}</button>`:
      only(included?"existing:"+it.id:"add:"+it.id,included?"check":"add",(included?"Уже добавлено в «":"Добавить в «")+group().name+"»", "add-card "+(included?"added":"soft"))}
  </article>`
}

function results() {
  return filterItems().map(card).join("")||empty("Ничего не найдено",action("resetFilters","Сбросить фильтры","close","outline"))
}

function library() {
  return `<section class="library">
    <div class="bar">
      <h2>${view==="library"?"Медиатека":"Общий каталог"} <em id="total">${filterItems().length}</em></h2>
      <div class="inline">${only("grid",ui.grid?"list":"grid",ui.grid?"Список":"Плитки","view-toggle")}
      ${action("new","Создать","add","primary")}</div>
    </div>
    <div class="refine">${searchbar()}${filterTabs()}</div>
    <div class="results scroll ${ui.grid?"tiles":""}">${results()}</div>
  </section>`
}

function switchTabs() {
  return `<div class="mobile-tabs"><button data-do="tab:feed" aria-pressed="${ui.tab==="feed"}">${icon("layers")}Лента</button>
    <button data-do="tab:library" aria-pressed="${ui.tab==="library"}">${icon("library")}Каталог</button>
    ${only("pick","group","Сменить группу")}</div>
    <button class="destination" data-do="pick">Добавлять в группу <strong>${escapeText(group().name)}</strong>${icon("down")}</button>`
}

function pageHeading(title,commands) {
  return `<div class="heading"><h1>${escapeText(title)}</h1><div class="commands">${commands}</div></div>`
}

function board() {
  return `<main class="board">
    ${pageHeading("Группы и контент",action("new","Материал","add","outline")+(ui.role!==2?action("editGroup:new","Группа","add","primary"):""))}
    <div class="board-controls">${feedTabs(ui.group,false)}
    ${action("boardCatalog","Общий каталог","library","outline")}</div>
    <div class="group-strip scroll">${allowed().map(g=>action("group:"+g.id,g.name,g.symbol,g.id===ui.group?"accent":"")).join("")}</div>
    <div class="lanes scroll">${allowed().map(g=>`<section class="lane" data-lane="${g.id}" data-drop="${g.id}">
      <div class="bar">${marker(g)}<button class="info" data-do="editGroup:${g.id}"><strong>${escapeText(g.name)}</strong><small>${screenCount(assigned(g.id).length)} · ${g.shared?"Общая":"Своя"} лента</small></button>
      ${only("preview:"+g.id,"play","Предпросмотр","outline")}</div>
      <div class="bar lane-count"><button data-do="devices:${g.id}">${icon("screen")}${assigned(g.id).filter(s=>s.online).length} из ${assigned(g.id).length} в сети</button>
      <b>${ui.games?"Игры":"Посты"} · ${groupItems(g.id).length}</b></div>
      ${feedList(g)}
    </section>`).join("")}</div>
  </main>`
}

function matrixRows() {
  return filterItems().map(it=>`<tr>
    <th scope="row"><button class="entry-body" data-do="item:library:${it.id}"><span class="thumb">${asset(it)}</span>
      <span class="info"><strong>${escapeText(it.title)}</strong><small>${details(it)}${ui.descriptions?" · "+escapeText(it.description):""}</small></span></button></th>
    ${allowed().map(g=>{
      const has=g.ids.includes(it.id)
      return `<td><button class="cell" data-do="assign:${g.id}:${it.id}" aria-label="${escapeText(g.name+" · "+it.title)}" aria-pressed="${has}">
        ${tick(has)}<span>${escapeText(g.name)}</span></button></td>`
    }).join("")}</tr>`).join("")
}

function matrix() {
  return `<main class="matrix">
    ${pageHeading("Назначения", (ui.role!==2?action("editGroup:new","Группа","add","outline"):"")+action("new","Материал","add","primary"))}
    <div class="refine">${searchbar()}${filterTabs()}</div>
    <p class="hint">Отметьте группы для каждого материала. Нажмите на название группы, чтобы изменить порядок показа.</p>
    <div class="sheet scroll">
      <table><thead><tr><th>Материал <em id="total">${filterItems().length}</em></th>
      ${allowed().map(g=>`<th scope="col"><button data-do="order:${g.id}">${icon(g.symbol)}${escapeText(g.name)}${icon("down")}</button></th>`).join("")}</tr></thead>
      <tbody>${matrixRows()}</tbody></table>
      <div id="noRows" ${filterItems().length?"hidden":""}>${empty("Нет совпадений",action("resetFilters","Сбросить фильтры"))}</div>
    </div>
    ${action("pick","Порядок в группе","list","order-mobile outline")}
  </main>`
}

function management() {
  const devices=ui.page==="screens"
  const users=ui.page==="users"
  const title=devices?"Экраны":users?"Пользователи и права":"Настройки групп"
  const cmd=devices?"device":users?"person":"editGroup"
  const entries=devices?data.screens:users?data.people:data.groups
  const lines=entries.map((x,i)=>{
    if(devices && (ui.screenFilter!==-1 && x.group!==ui.screenFilter || ui.offline && x.online)) return ""
    if(ui.role===2 && x.group!==0) return ""
    const detail=devices?group(x.group).name+" · "+x.mode:users?roles[x.role]+" · "+group(x.group).name:
      (x.shared?"Общая лента":"Своя лента")+" · "+x.mode+" · "+x.language+" · "+x.volume+"%"
    return `<button class="record" data-do="${cmd}:${i}">
      ${marker(devices?{id:x.group,symbol:"screen"}:users?{id:i,symbol:"users"}:x)}
      <span class="info"><strong>${escapeText(x.name)}</strong><small>${escapeText(detail)}</small></span>
      ${devices?`<small class="status"><i class="${x.online?"ok":"warn"}-dot"></i>${x.online?"В сети":"Нет связи"}</small>`:""}${icon("right")}</button>`
  }).join("")
  return `<main class="manage scroll">
    ${pageHeading(title,ui.role!==2?action(cmd+":new",devices?"Добавить экран":users?"Добавить":"Группа","add","primary"):"")}
    ${devices?`<div class="inline"><select id="deviceFilter" aria-label="Группа экранов">${groupOptions(ui.screenFilter,true)}</select>${action("offline","Нет связи","",ui.offline?"accent":"outline","Только отключённые экраны",`aria-pressed="${ui.offline}"`)}</div>`:""}
    <section class="records">${lines||empty("Здесь нет экранов",action("page:screens","Все экраны"))}</section>
    ${ui.page==="settings"?action("help","Как работают ленты","help","outline"):""}
  </main>`
}

function selectionBar() {
  if(!ui.selecting) return ""
  const catalog=ui.selecting==="library"
  const locked=ui.selection.size?"":"disabled"
  return `<div class="selection">
    ${only("cancel","close","Снять выделение")}
    <strong>Выбрано · ${ui.selection.size}</strong>
    ${action("all","Все","","soft")}
    ${catalog?action("batch","Добавить в группу","add","primary","Добавить выбранные",locked):
      only("shift:-1","up","Переместить выше","soft",locked)+only("shift:1","down","Переместить ниже","soft",locked)+action("removeBatch","Убрать","remove","danger","Убрать выбранные",locked)}
  </div>`
}

function render() {
  const previous = new Map([...document.querySelectorAll("#app .scroll")].map(el=>[el.classList[0],[el.scrollLeft,el.scrollTop]]))
  const active = document.activeElement?.dataset.do
  const content = ui.page!=="home"?management():view==="board"?board():view==="matrix"?matrix():
    `<main class="split ${ui.tab}-active">${switchTabs()}${view==="workspace"?sidebar()+feed()+library():library()+feed()}</main>`
  app.innerHTML=header()+content+selectionBar()
  app.classList.toggle("selecting",!!ui.selecting)
  document.querySelectorAll("#app .scroll").forEach(el=>el.scrollTo(...(previous.get(el.classList[0])||[0,0])))
  if(active) document.querySelector(`#app [data-do="${active}"]`)?.focus({preventScroll:true})
}
const audience = id => group(id).shared ? data.groups.filter(g=>g?.shared) : [group(id)]
