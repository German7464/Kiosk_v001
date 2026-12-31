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
const symbols={office:"Офис",box:"Склад",coffee:"Столовая",map:"Филиал",store:"Магазин",factory:"Производство",health:"Медицина",users:"Команда",screen:"Зал",library:"Библиотека",settings:"Техслужба",inbox:"Входящие"}
const themes={screen_axis:"SCREEN AXIS",classic:"Классическая",dark:"Тёмная",orange:"Оранжевая",ocean:"Океан",forest:"Лес",plum:"Слива",graphite:"Графит",sand:"Песок"}
const languages={ru:"Русский",en:"English",de:"Deutsch"}
const modeName=s=>s.mode==="TV"?"ТВ":"Киоск"
const themeName=s=>themes[s.theme||(s.group!=null&&group(s.group).theme)]||"Тема сайта"
const facts=rows=>'<dl class="facts">'+rows.map(([label,value])=>`<div><dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd></div>`).join("")+'</dl>'
const demo=()=>hint("Данные макета. Подключения к серверу нет.")
const groupLabel=g=>`<div class="group-label">${marker(g)}<strong>${escapeText(g.name)}</strong></div>`
function routeCard(title,g,description,route,detail){
  show(title,(g?groupLabel(g):"")+hint(description)+`<div class="route-card">${icon("link")}<strong>В программе</strong><code>${escapeText(route)}</code></div>`+hint(detail)+hint("Макет показывает точку перехода. Рабочие данные не меняются."))
}
function postForm(post){
  const g=group(post?.origin??ui.group)
  routeCard(post?"Редактировать пост":"Создать пост",g,
    post?"Открыть «"+post.title+"» в редакторе раздела «Посты».":"Открыть редактор раздела «Посты» с выбранной группой.",
    post?"/admin/posts/{id}/edit":"/admin/posts/create?group={group_id}",
    (post?"Используется идентификатор поста. ":"Используется идентификатор группы. ")+"Медиа, черновик, предпросмотр и публикация остаются в штатном редакторе.")
}
function pairScreen(){
  routeCard("Добавить экран",group(),"Открыть подключение экрана. Сканируйте QR-код или введите код устройства и проверьте данные перед подтверждением.",
    "/admin/screens/pair","После регистрации проверьте группу экрана. Если он в «Нераспределённых», выберите «Перенести в группу».")
}
function serviceInfo(s){
  routeCard("Обслуживание экрана",group(s.group),"Экран «"+s.name+"». В разделе «Экраны» проверьте состояние загрузки и при необходимости повторите её.",
    "/admin/screens","Для выхода из киоска доступны аварийный код и восстановление доступа владельцем. Требуется проверка прав.")
}
function idleForm(){
  show("Бездействие на всех устройствах",hint("Единый таймер для всех групп. После паузы в управлении потребуется снова войти. Показ на ТВ и в киоске продолжится.")+
    slider("Без действий","minutes",data.idle,1,120," мин")+hint("Сокращение времени может сразу завершить неактивные сеансы."),"Сохранить",form=>{
      commitChange("Все устройства · "+form.minutes+" мин бездействия",()=>data.idle=+form.minutes)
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
  return selectField("Тема","theme",[["",device?"Из группы · "+themeName(parent):"Тема сайта"],...Object.entries(themes)],s.theme)+
    (device?check("Режим, язык и звук из группы","inherit",s.inherit):"")+
    `<div class="display-fields" ${device&&s.inherit?"hidden":""}>`+
    selectField("Режим","mode",[["TV","ТВ"],["Киоск","Киоск"]],values.mode)+
    selectField("Язык","language",Object.entries(languages),values.language)+
    slider("Громкость","volume",values.volume,0,100,"%")+"</div>"
}
function transferMember(r,gid){
  r.group=gid
  if(r.mode&&r.inherit){
    const {mode,language,volume}=group(gid)
    Object.assign(r,{mode,language,volume})
  }
}
function groupInfo(g){
  const units=assigned(g.id)
  show("Информация о группе",groupLabel(g)+facts([
    ["Посты в показе",g.ids.map(item).filter(p=>!p.hidden).length],["Пользователи",team(g.id).length],
    ["Экраны в сети",units.filter(s=>s.online).length+" из "+units.length],["Нет связи",units.filter(s=>!s.online).length],["С ошибкой",units.filter(s=>s.error).length],
    ["Режим по умолчанию",modeName(g)],["Язык",languages[g.language]],["Тема",themeName(g)],["Громкость",g.volume+"%"],["Бездействие для всех",data.idle+" мин"]
  ])+demo())
}
function memberInfo(r){
  const props=r.mode?[
    ["Связь",r.online?"В сети":"Нет связи"],["Последний контакт",r.online?"Недавно":"Более часа назад"],
    ["Ошибка",r.error||"Нет данных об ошибках"],["Свободно",r.error?"18 МБ":"—"],["Текущий пост","Нет отчёта"],
    ["Режим",modeName(r)],["Язык",languages[r.language]],["Громкость",r.volume+"%"],["Источник настроек",r.inherit?"Группа":"Этот экран"],["Тема",themeName(r)+(r.theme?"":" · из группы")]
  ]:[["Доступ",r.blocked?"Заблокирован":"Разрешён"],["Роль",roles[r.role]],["Посты автора",data.items.filter(p=>p.author===r.id).length],["Сеанс",r===currentUser()?"Текущий":"Нет данных"]]
  show(r.name,groupLabel(group(r.group))+facts(props)+(r.error?hint("Освободите место на устройстве и повторите загрузку."):r.online===false?hint("Проверьте питание и подключение к сети. Данные могут устареть."):"")+demo())
}
function blockMember(r){
  if(!mayEditMember(r)||r.mode)return
  const label=r.blocked?"Разблокировать":"Заблокировать"
  show(label+" пользователя?",summary([r])+hint(r.blocked?"Пользователь снова сможет войти.":"Активные сеансы завершатся. Публикации сохранятся."),label,()=>commitChange((r.blocked?"Доступ открыт · ":"Доступ закрыт · ")+r.name,()=>r.blocked=!r.blocked))
}
function removeMember(r){
  if(!mayEditMember(r))return
  const label=r.mode?"Удалить экран":"Удалить пользователя"
  const effect=r.mode?"Регистрация будет отозвана. Экран перестанет получать обновления. Для повторного подключения потребуется регистрация.":"Доступ и сеансы будут отозваны. Посты сохранятся без имени пользователя. Восстановить учётную запись нельзя."
  show(label+"?",summary([r])+hint(effect),"Удалить",()=>commitChange((r.mode?"Экран удалён · ":"Пользователь удалён · ")+r.name,()=>{
    const type=entityType(r)
    data[type]=data[type].filter(x=>x!==r)
    if(!r.mode)for(const p of data.items)if(p.author===r.id)p.author=null
  },false,false),"danger-sheet")
}
