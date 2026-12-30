const view = document.documentElement.dataset.view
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
const formats = {photo:"Фото", film:"Видео"}
const roles = ["Главный администратор","Администратор","Сотрудник"]
const postSamples = [
  ["city","Добро пожаловать в офис",15,0,"Рады видеть вас в нашей команде!"],
  ["team","Новости команды",30,0,"Знакомимся с новыми коллегами и проектами.","film"],
  ["coffee","Кофе с директором",15,0,"Каждую пятницу в 10:00 на первом этаже."],
  ["mountains","Выезд в горы",20,0,"Запись на летний выезд открыта до 20 мая."],
  ["lunch","Меню бизнес-ланча",20,2,"Горячее, салат и напиток с 12:00 до 15:00."],
  ["work","Техника безопасности",45,1,"Как работать на площадке безопасно.","film"],
  ["meeting","Новые переговорные",15,3,"Бронируйте переговорные в общем календаре."],
  ["pack","График отгрузок",25,1,"Приём заявок на завтра до 17:00."],
  ["stage","Летний фестиваль",30,3,"Встречаемся в парке в 19:00.","film"],
  ["forest","Конкурс фотографий",20,2,"Поделитесь фотографией из отпуска."],
]
const screens = [
  ["Ресепшен",0,"TV"],["Холл • 1 этаж",0,"Киоск"],["Переговорная",0,"TV"],
  ["Зона отгрузки",1,"TV"],["Проходная",1,"Киоск",false],["Меню у кассы",2,"TV"],
  ["Главный зал",2,"Киоск"],["Гостевая зона",3,"TV"]
].map(([name,group,mode,online=true],id)=>({id,name,group,mode,online}))
const people = [
  {name:"Анна Волкова",role:0,group:0},{name:"Иван Петров",role:1,group:1},
  {name:"Елена Смирнова",role:2,group:0},{name:"Михаил Орлов",role:2,group:2}
]
const app = document.querySelector("#app")
const modal = document.querySelector("dialog")
const notice = document.querySelector("#notice")
const $ = selector => document.querySelector(selector)
const escapeText = text => String(text).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))
const icon = name => name ? `<svg class="icon i-${name}" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}"/></svg>` : ""
const action = (cmd,txt,symbol="",cls="",label=txt,attrs="") =>
  `<button type="button" class="${cls} ${!txt?"square":""}" data-do="${cmd}" ${label?`aria-label="${escapeText(label)}" title="${escapeText(label)}"`:""} ${attrs}>${icon(symbol)}${txt?`<span>${escapeText(txt)}</span>`:""}</button>`
const only = (cmd,symbol,label,cls="",attrs="") => action(cmd,"",symbol,cls,label,attrs)
const asset = it => `<img src="assets/${it.image}.jpg" alt="" draggable="false">`
const group = (id=ui.group) => data.groups[id]
const item = id => data.items.find(x=>x.id===id)
const assigned = id => data.screens.filter(x=>x.group===id)
const audience = id => group(id).shared ? data.groups.filter(g=>g?.shared) : [group(id)]
const screenCount = n => n+" "+(n%10===1 && n%100!==11?"экран":n%10>=2 && n%10<=4 && (n%100<12 || n%100>14)?"экрана":"экранов")
const options = (values,selected) => values.map(([val,label])=>`<option value="${val}" ${val==selected?"selected":""}>${escapeText(label)}</option>`).join("")
const empty = (text,button="") => `<div class="empty">${icon("layers")}<p>${escapeText(text)}</p>${button}</div>`
