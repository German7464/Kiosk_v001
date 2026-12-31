let undoSnapshot
let timer
function notify(message,undo=false,close=false){
  if(close)closeSheet()
  clearTimeout(timer)
  notice.innerHTML=`<span>${escapeText(message)}</span>${undo?action("undo","Отменить","undo"):""}${only("dismiss","close","Закрыть уведомление")}`
  timer=setTimeout(()=>notice.replaceChildren(),undo?8000:4200)
}
function commitChange(message,change,keepSelection=false,reversible=true) {
  undoSnapshot=reversible?structuredClone({data,ui}):null
  change()
  closeSheet()
  if(!keepSelection)deselect()
  render()
  notify(message,reversible)
}
function restore(){
  if(!undoSnapshot)return
  data=undoSnapshot.data
  Object.assign(ui,undoSnapshot.ui)
  deselect()
  undoSnapshot=null
  render()
  notify("Изменение отменено")
}
function copyItems(records,gid,hidden=false,before=null) {
  const versions=new Set(group(gid).ids.map(id=>item(id).edition))
  const fresh=records.filter(r=>{
    if(versions.has(r.edition)||!canAdd(r,gid))return false
    versions.add(r.edition)
    return true
  })
  if(!fresh.length)return notify("Такая версия уже есть в группе «"+group(gid).name+"»",false,true)
  const skipped=records.length-fresh.length
  commitChange("Добавлено в «"+group(gid).name+"» · "+fresh.length+(skipped?" · Пропущено "+skipped:""),()=>{
    for(const post of fresh){
      if(gid===post.origin&&!placed(post)){
        const ids=group(gid).ids
        const at=ids.indexOf(before)
        ids.splice(at<0?ids.length:at,0,post.id)
        post.hidden=hidden
      }else duplicate(post,gid,hidden,before)
    }
  })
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
    case "phone":return openPhone()
    case "sessions":return routeCard("Мои сеансы",null,"Проверить активные устройства и завершить сеанс управления.","/admin/sessions","На странице доступны личные сеансы и уведомления о входе.")
    case "access":return routeCard("Запросы доступа",null,"Проверить запросы на управление и переход между устройствами.","/admin/screens","Сверьте данные запроса до подтверждения. Здесь же можно отозвать доступ устройства управления.")
    case "profile":return profile()
    case "restart":return show("Сбросить пример?",hint("Изменения в этом примере будут потеряны."),"Сбросить",()=>{
      if(window.frameElement?.workspaceState){
        const frame=window.frameElement
        delete frame.workspaceState
        frame.srcdoc=frame.srcdoc
      }else location.reload()
    },"danger-sheet")
    case "role":
      ui.role=id
      undoSnapshot=null
      notice.replaceChildren()
      switchGroup(currentUser().group)
      openSection("home")
      closeSheet()
      return render(true)
    case "section":
      if(key===ui.page||!isAdmin())return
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
      return commitChange((r.hidden?"Показано · ":"Скрыто · ")+r.title,()=>r.hidden=!r.hidden)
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
if(window.frameElement?.workspaceState){
  const snapshot=window.frameElement.workspaceState
  data=snapshot.data
  Object.assign(ui,snapshot.ui)
}
render()
