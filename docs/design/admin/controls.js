let undoState
let timeout
function notify(text,undo=false) {
  clearTimeout(timeout)
  notice.innerHTML=`<span>${escapeText(text)}</span>${undo?action("undo","Отменить"):""}${only("dismiss","close","Закрыть уведомление")}`
  timeout=setTimeout(()=>notice.replaceChildren(),undo?6500:3500)
}

function clearSelection() {
  ui.selection.clear()
  ui.selecting=""
  ui.anchor=null
}

function clearFilters() {
  Object.assign(ui,{type:"all",origin:-1,search:""})
}

function chooseGroup(id) {
  Object.assign(ui,{group:id,slide:0,tab:"feed"})
  clearSelection()
}

function update(message,mutation) {
  undoState={data:structuredClone(data),group:ui.group,games:ui.games}
  mutation()
  clearSelection()
  closeModal()
  render()
  notify(message,true)
}

function undo() {
  if(!undoState) return
  const previous=undoState
  data=previous.data
  chooseGroup(previous.group)
  ui.games=previous.games
  ui.screenFilter=-1
  if(!group(ui.origin)) ui.origin=-1
  undoState=null
  render()
  notify("Изменение отменено")
}

function addItems(gid,ids,before) {
  const g=group(gid)
  const fresh=ids.filter(id=>!g.ids.includes(id))
  if(!fresh.length) {
    closeModal()
    return notify("Уже есть в группе «"+g.name+"»")
  }
  update("Добавлено в «"+g.name+"» · "+fresh.length,()=>{
    const index=g.ids.indexOf(before)
    g.ids.splice(index<0?g.ids.length:index,0,...fresh)
    ui.group=gid
    if(fresh.every(id=>item(id).kind===item(fresh[0]).kind)) ui.games=item(fresh[0]).kind==="game"
    ui.slide=0
  })
}

function changeOrder(g,ids,dir,before) {
  const games=item(ids[0]).kind==="game"
  const list=groupItems(g.id,games).map(x=>x.id)
  const next=list.filter(id=>!ids.includes(id))
  const sorted=list.filter(id=>ids.includes(id))
  const pos=dir?list.indexOf(sorted[0])+dir:before===undefined?next.length:next.indexOf(before)
  if(pos<0 || pos>next.length) return notify("Достигнут край списка")
  next.splice(pos,0,...sorted)
  if(next.every((id,i)=>id===list[i])) return
  const orderOpen=modal.open && modal.classList.contains("order")
  update("Порядок в «"+g.name+"» изменён",()=>{
    g.ids=g.ids.map(id=>list.includes(id)?next.shift():id)
    ui.slide=0
  })
  if(orderOpen) orderDialog(g.id)
}

function showLane() {
  const lane=$('[data-lane="'+ui.group+'"]')
  if(lane) $(".lanes").scrollLeft=lane.offsetLeft
}

document.addEventListener("scroll",event=>{
  const lanes=event.target
  if(!lanes.classList?.contains("lanes") || !matchMedia("(max-width:740px)").matches) return
  const current=[...lanes.children].find(el=>Math.abs(el.offsetLeft-lanes.scrollLeft)<3)
  if(!current || +current.dataset.lane===ui.group) return
  ui.group=+current.dataset.lane
  const strip=$(".group-strip")
  strip.querySelectorAll("button").forEach(button=>{
    const active=button.dataset.do==="group:"+ui.group
    button.classList.toggle("accent",active)
    if(active)button.scrollIntoView({block:"nearest",inline:"center"})
  })
},true)

function showPicker() {
  show("Добавить в «"+group().name+"»",searchbar()+filterTabs()+`<div class="results">${results()}</div>`,"",null,"picker")
}

function browse(id) {
  chooseGroup(id)
  clearFilters()
  if(view==="board"||view==="matrix"){
    showPicker()
  }else{
    ui.tab="library"
    render()
    $("#query")?.focus()
  }
}

function selectId(side,id,range) {
  if(ui.selecting!==side) clearSelection()
  ui.selecting=side
  const visible=(side==="feed"?groupItems():filterItems()).map(x=>x.id)
  if(range && visible.includes(ui.anchor)) {
    const [a,b]=[visible.indexOf(id),visible.indexOf(ui.anchor)].sort((a,b)=>a-b)
    visible.slice(a,b+1).forEach(key=>ui.selection.add(key))
  }else{
    if(ui.selection.has(id)) ui.selection.delete(id)
    else ui.selection.add(id)
    ui.anchor=id
  }
  render()
}

function dispatch(cmd,event) {
  const [op,key,value,mode]=cmd.split(":")
  const id=+key
  const other=+value
  const multi=event.ctrlKey||event.metaKey||event.shiftKey
  const inPicker=modal.open && modal.classList.contains("picker")
  switch(op) {
    case "close":return closeModal()
    case "compare":return compare()
    case "phone":return show("Мобильная версия",`<iframe title="Мобильная версия" src="${layouts[rank-1][0]}.html"></iframe>`,"",null,"phone-frame")
    case "profile":return profile()
    case "help":return help()
    case "reset":return show("Вернуть исходные данные?",hint("Все изменения в этом макете будут потеряны."),"Вернуть",()=>location.reload(),"confirm")
    case "role":
      ui.role=id
      chooseGroup(0)
      clearFilters()
      ui.page="home"
      ui.screenFilter=-1
      ui.offline=false
      notice.replaceChildren()
      closeModal()
      break
    case "page":
      ui.page=key
      ui.screenFilter=-1
      ui.offline=false
      clearSelection()
      break
    case "devices":
      ui.page="screens"
      ui.screenFilter=id
      ui.offline=false
      clearSelection()
      break
    case "offline":ui.offline=!ui.offline;break
    case "person":return person(key)
    case "device":return device(key)
    case "pick":return pick()
    case "group":
      closeModal()
      if(view==="matrix") return orderDialog(id)
      if(ui.tab==="library"){
        ui.group=id
        ui.slide=0
        if(ui.selecting==="feed") clearSelection()
      }else chooseGroup(id)
      render()
      showLane()
      return
    case "editGroup":return editGroup(key)
    case "preview":return preview(id,Number.isFinite(other)?other:0,mode)
    case "step": {
      const n=playback(ui.group,ui.games).length
      ui.slide=(ui.slide+id+n)%n
      break
    }
    case "tab":ui.tab=key;clearSelection();break
    case "boardCatalog":
      if(matchMedia("(max-width:740px)").matches) return browse(ui.group)
      return show("Куда добавить материал?",allowed().map(g=>groupPick(g,"browse")).join(""))
    case "browse":return browse(id)
    case "kind":ui.games=!!id;ui.slide=0;clearSelection();break
    case "order":return orderDialog(id)
    case "orderTab":ui.games=!!id;return orderDialog(ui.group)
    case "grid":ui.grid=!ui.grid;break
    case "filters":return filters()
    case "type":ui.type=key;clearSelection();break
    case "origin":ui.origin=-1;clearSelection();break
    case "resetFilters":clearFilters();clearSelection();break
    case "new":return editor("library")
    case "edit":return editor(key,other)
    case "card":
      if(!inPicker && (multi || ui.selecting==="library")) return selectId("library",id,event.shiftKey)
      return inspect("library",id)
    case "row":
      if(ui.role!==2 && view!=="matrix" && (multi||ui.selecting==="feed")){
        if(id!==ui.group) chooseGroup(id)
        return selectId("feed",other,event.shiftKey)
      }
      return inspect(key,other)
    case "item":return inspect(key,other)
    case "existing":return inspect(String(ui.group),id)
    case "add":return addItems(ui.group,[id])
    case "copy":return targetDialog([id])
    case "remove":return removeItems(group(id),[other])
    case "delete":return show("Удалить из каталога?",hint(item(id).title),"Удалить",()=>update("Материал удалён",()=>data.items=data.items.filter(x=>x.id!==id)),"confirm")
    case "move":return changeOrder(group(id),[other],+mode)
    case "assign":return group(id).ids.includes(other)?removeItems(group(id),[other]):addItems(id,[other])
    case "select":
      if(inPicker) return
      if(ui.selecting===key) clearSelection()
      else {clearSelection();ui.selecting=key}
      break
    case "all":ui.selection=new Set((ui.selecting==="library"?filterItems():groupItems()).map(x=>x.id));break
    case "batch":return targetDialog(filterItems().map(x=>x.id).filter(id=>ui.selection.has(id)))
    case "removeBatch":return removeItems(group(),[...ui.selection])
    case "shift":return changeOrder(group(),[...ui.selection],id)
    case "cancel":clearSelection();break
    case "dismiss":return notice.replaceChildren()
    case "undo":return undo()
  }
  if(inPicker) {
    modal.querySelector(".dialog-body").innerHTML=searchbar()+filterTabs()+`<div class="results">${results()}</div>`
    return
  }
  render()
}

document.addEventListener("click",event=>{
  const button=event.target.closest("[data-do]")
  if(button) dispatch(button.dataset.do,event)
})
document.addEventListener("input",event=>{
  const el=event.target
  if(el.id==="deviceFilter") {
    ui.screenFilter=+el.value
    render()
    $("#deviceFilter").focus()
  }
  if(el.id!=="query") return
  ui.search=el.value
  if(ui.selecting) {
    const caret=el.selectionStart
    clearSelection()
    render()
    $("#query").focus()
    $("#query").setSelectionRange(caret,caret)
    return
  }
  if($("#total")) $("#total").textContent=filterItems().length
  if($(".results")) $(".results").innerHTML=results()
  else {
    $("tbody").innerHTML=matrixRows()
    $("#noRows").hidden=!!filterItems().length
  }
})
document.addEventListener("keydown",event=>{
  if(modal.open) return
  if(event.key==="Escape") {
    endDrag()
    clearSelection()
    render()
  }
  if(event.key==="/" && $("#query") && event.target!==$("#query")) {
    event.preventDefault()
    ui.tab="library"
    render()
    $("#query").focus()
  }
})

let dragged
function unmark(){
  document.querySelectorAll(".target,.insert").forEach(el=>el.classList.remove("target","insert"))
}
function endDrag(){
  unmark()
  dragged=null
}
document.addEventListener("dragstart",e=>{
  const el=e.target.closest("[data-drag]")
  if(!el) return
  const side=el.dataset.drag
  const key=+el.dataset.id
  const library=side==="library"
  const selection=ui.selection.has(key) && (library?ui.selecting==="library":ui.selecting==="feed"&&ui.group===+side)
  const ids=selection?(library?filterItems():groupItems()).map(x=>x.id).filter(k=>ui.selection.has(k)):[key]
  dragged={side,ids}
  e.dataTransfer.effectAllowed="copyMove"
  e.dataTransfer.setData("text/plain",ids.map(id=>item(id).title).join(", "))
})
document.addEventListener("dragover",e=>{
  if(!dragged) return
  unmark()
  const zone=e.target.closest("[data-drop]")
  if(!zone) return
  const same=zone.dataset.drop===dragged.side
  const line=e.target.closest(".entry")
  const mixed=dragged.ids.some(id=>(item(id).kind==="game")!==ui.games)
  if((same && !zone.classList.contains("queue")) || (line && mixed)) return
  e.preventDefault()
  e.dataTransfer.dropEffect=same?"move":"copy"
  zone.classList.add("target")
  let before=line
  if(line && e.clientY>line.getBoundingClientRect().top+line.offsetHeight/2) before=line.nextElementSibling
  while(same && before && dragged.ids.includes(+before.dataset.id)) before=before.nextElementSibling
  before?.classList.add("insert")
  const scroll=zone.closest(".scroll")
  if(scroll){
    const bounds=scroll.getBoundingClientRect()
    if(e.clientY<bounds.top+48) scroll.scrollBy(0,-24)
    if(e.clientY>bounds.bottom-48) scroll.scrollBy(0,24)
    if(e.clientX<bounds.left+48) scroll.scrollBy(-24,0)
    if(e.clientX>bounds.right-48) scroll.scrollBy(24,0)
  }
})
document.addEventListener("drop",e=>{
  if(!dragged) return
  e.preventDefault()
  const zone=e.target.closest(".target")
  const before=$(".insert")?.dataset.id
  const payload=dragged
  endDrag()
  if(!zone) return
  const gid=+zone.dataset.drop
  const index=before===undefined?undefined:+before
  if(gid===+payload.side) changeOrder(group(gid),payload.ids,0,index)
  else addItems(gid,payload.ids,index)
})
document.addEventListener("dragend",endDrag)
render()
