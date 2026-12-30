let submitForm
let opener
const field=(label,content)=>`<label class="field">${label}${content}</label>`
const hint=text=>`<p class="hint">${escapeText(text)}</p>`
const nameInput=(label,value="")=>field(label,`<input name="name" maxlength="96" required pattern=".*\\S.*" value="${escapeText(value)}">`)
const selectField=(label,name,choices,value)=>field(label,`<select name="${name}">${options(choices,value)}</select>`)
const check=(label,name,on)=>`<label class="checkline"><input type="checkbox" name="${name}" ${on?"checked":""}>${label}</label>`
const groupField=(selected,omit=-1,label="Группа")=>selectField(label,"group",accessibleGroups().filter(g=>g.id!==omit).map(g=>[g.id,g.name]),selected)
const cmd=(id,title,symbol,cls="",disabled=false)=>action(id,title,symbol,"menu-command "+cls,title,disabled?"disabled":"")
function closeSheet(){
  modal.close()
  modal.replaceChildren()
  opener?.focus({preventScroll:true})
}
function show(title,body,save="",handler=null,cls=""){
  if(!modal.open)opener=document.activeElement
  modal.className=cls
  modal.innerHTML=`<form>
    <div class="bar"><h2 id="modal-title">${escapeText(title)}</h2>${only("close","close","Закрыть")}</div>
    <div class="dialog-body scroll">${body}</div>
    ${save?`<footer>${action("close","Отмена","","outline")}<button class="${cls==="danger-sheet"?"danger":"primary"}" type="submit">${escapeText(save)}</button></footer>`:""}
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
    modal.querySelector(".dialog-body input:not([type=checkbox]),.menu-command:not(:disabled),.dialog-body select")
  const target=focus||modal.querySelector("[data-do=close]")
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
  field.setCustomValidity("Это имя уже занято. Введите другое.")
  field.oninput=()=>field.setCustomValidity("")
  field.reportValidity()
  return false
}
function showGroups(){
  const entries=accessibleGroups().map(g=>`<div class="group-option" data-name="${escapeText(g.name.toLowerCase())}">
    <button class="group-row ${g.id===ui.group?"active":""}" data-do="group:${g.id}" aria-pressed="${g.id===ui.group}">
      ${marker(g)}<span class="info"><strong>${escapeText(g.name)}</strong>
      <small>${screenCount(assigned(g.id).length)} · ${countText(team(g.id).length)}</small></span>${g.id===ui.group?icon("check"):""}</button>
    ${isAdmin()?only("configure:"+g.id,"more","Действия · "+g.name,"more-button"):""}
  </div>`).join("")
  show("Сменить группу",`<input type="search" id="group-search" aria-label="Поиск группы" placeholder="Поиск группы"><div class="group-options">${entries}</div>
    <p class="hint" id="missing" hidden>Группа не найдена</p>`+(isAdmin()?action("groupForm:new","Создать группу","add","primary"):""),"",null,"popup group-picker")
  $("#group-search").oninput=e=>{
    const term=e.target.value.toLowerCase().trim()
    modal.querySelectorAll(".group-option").forEach(row=>row.hidden=!row.dataset.name.includes(term))
    $("#missing").hidden=!!modal.querySelector(".group-option:not([hidden])")
  }
}
function groupMenu(g){
  const protectedGroup=g.id===unassigned
  show(g.name,hint(screenCount(assigned(g.id).length)+" · "+countText(team(g.id).length)+" · Материалов "+g.ids.length)+
    (protectedGroup?hint("Постоянная группа для записей без назначения. Её нельзя переименовать или удалить."):
      cmd("groupForm:"+g.id,"Редактировать группу","edit")+
      cmd("groupDelete:"+g.id,"Удалить группу","remove","danger-text"))+
    cmd("groupForm:new","Создать группу","add"),"",null,"popup")
}
function groupForm(gid) {
  const g=group(gid)
  const shared=allGroups().filter(x=>x.shared&&x!==g)
  const effect=value=>value?
    (shared.length?"Общая лента с группами «"+shared.map(x=>x.name).join("», «")+"». Их экраны увидят материалы этой группы и наоборот.":"Других открытых групп пока нет."):
    "Экраны будут показывать только материалы этой группы."
  show(g?"Редактировать группу":"Создать группу",nameInput("Название группы",g?.name)+
    check("Общая лента с открытыми группами","shared",g?.shared)+
    `<p class="hint" id="effects">${escapeText(effect(g?.shared))}</p>`+
    selectField("Режим новых экранов","mode",[["TV","ТВ"],["Киоск","Киоск"]],g?.mode||"TV")+
    (g?action("groupDelete:"+gid,"Удалить группу","remove","danger-text"):""),g?"Сохранить":"Создать группу",form=>{
      if(!checkName(form,allGroups(),g))return
      const changes={name:form.name.trim(),mode:form.mode,shared:!!form.shared}
      const apply=()=>commitChange((g?"Группа обновлена · ":"Создана группа · ")+changes.name,()=>{
        if(g)Object.assign(g,changes)
        else{
          const id=data.nextGroup++
          data.groups.push({...changes,id,ids:[],symbol:"group"})
          switchGroup(id)
          ui.side="local"
        }
      })
      if(g&&changes.shared!==g.shared){
        const impact=[...shared,g]
        const units=impact.flatMap(x=>assigned(x.id)).length
        show("Изменить видимость группы?",hint(effect(changes.shared))+hint("Изменение затронет "+screenCount(units)+". Материалов в этих группах — "+impact.flatMap(x=>x.ids).length+"."),"Подтвердить",apply)
      }else apply()
    })
  modal.querySelector("[name=shared]").onchange=e=>$("#effects").textContent=effect(e.target.checked)
}
function confirmGroup(gid) {
  if(gid===unassigned)return
  const g=group(gid)
  const affected=g.ids.length+assigned(gid).length+team(gid).length
  const describe=id=>{
    const target=group(id)
    return "После переноса в «"+target.name+"» будет "+screenCount(assigned(id).length+assigned(gid).length)+", сотрудников — "+(team(id).length+team(gid).length)+", материалов — "+(target.ids.length+g.ids.length)+". "+
      (target.shared?"Лента доступна всем открытым группам.":"Экраны покажут ленту этой группы.")+" Права сотрудников изменятся."
  }
  show("Удалить группу «"+g.name+"»?",affected?
    hint("Сохраним все материалы ("+g.ids.length+"), экраны ("+assigned(gid).length+") и пользователей ("+team(gid).length+").")+
    groupField(unassigned,gid,"Куда перенести содержимое")+`<p class="hint" id="effects">${escapeText(describe(unassigned))}</p>`:
    hint("В группе нет материалов, пользователей и экранов."),"Удалить группу",form=>{
      const target=affected?+form.group:unassigned
      commitChange("Группа «"+g.name+"» удалена",()=>removeGroup(gid,target))
    },"danger-sheet")
  if(affected)modal.querySelector("[name=group]").onchange=e=>$("#effects").textContent=describe(+e.target.value)
}
function showMenu(r,side){
  const key=recordKey(r)
  const g=group(originOf(r))
  let body=hint((side==="all"?(isContent()?"Общий каталог":"Общий список")+" · ":"")+g.name)
  if(r.kind){
    const ordered=placed(r)&&isAdmin()&&ui.group===r.origin&&matchesType(r,ui.tab)
    const queue=inGroup(r.origin,r.kind==="game")
    body+=cmd("preview:"+key,"Предпросмотр","eye")+
      (canEdit(r)?cmd("edit:"+key,"Редактировать","edit"):"")+
      (!r.hidden?cmd("copy:"+key,"Скопировать в группу","copy"):"")+
      (canControl(r)?cmd("visibility:"+key,r.hidden?"Показать":"Скрыть",r.hidden?"eye":"hide"):"")+
      (ordered?`<div class="order-tools">${cmd("move:"+key+":-1","Выше","up","",r===queue[0])}${cmd("move:"+key+":1","Ниже","down","",r===queue.at(-1))}</div>`:"")+
      (canControl(r)?cmd("delete:"+side+":"+key,"Удалить "+noun(r),"remove","danger-text"):"")
  }else{
    body+=cmd("edit:"+key,mayMove(r)?"Редактировать":"Подробнее",mayMove(r)?"edit":"person")+
      (mayMove(r)?cmd("relocate:"+key,"Перенести в группу","transfer"):hint("Учётная запись защищена ролью."))
  }
  show(recordTitle(r),body,"",null,"popup item-menu")
}
function summary(records){
  return `<ul class="affected">${records.map(r=>`<li><strong>${escapeText(recordTitle(r))}</strong><small>${escapeText(group(originOf(r)).name)}</small></li>`).join("")}</ul>`
}
function confirmDelete(posts,side) {
  if(!posts.length||!posts.every(canControl))return
  const label=posts.length===1?"Удалить "+noun(posts[0]):"Удалить выбранное ("+posts.length+")"
  const local=side==="local"
  const retained=posts.length===1?"Оригинал останется":"Оригиналы останутся"
  const message=local?"Удаление только из группы «"+group().name+"». "+retained+" в общем каталоге.":
    (posts.length===1?"Оригинал будет удалён из общего каталога"+(placed(posts[0])?" и группы «"+group(posts[0].origin).name+"»":"")+".":"Оригиналы будут удалены из общего каталога. Из указанных групп также исчезнут связанные экземпляры ("+posts.filter(placed).length+").")
  show(label+"?",summary(posts)+hint(message+" Независимые копии сохранятся."),"Удалить",()=>{
    commitChange((local?"Удалено из группы · ":"Удалено из каталога · ")+posts.length,()=>deletePosts(posts,local))
  },"danger-sheet")
}
function copyDialog(posts,preferred) {
  const first=preferred??(posts.every(p=>copyIn(p,ui.group))?accessibleGroups().find(g=>!posts.every(p=>copyIn(p,g.id)))?.id??ui.group:ui.group)
  show("Скопировать в группу",summary(posts)+groupField(first)+
    selectField("После копирования","state",[["live","Показать в ленте"],["hidden","Скрыть для правки"]],"live")+
    hint("Копии можно менять независимо от оригиналов. Совпадающие версии пропускаются."),"Скопировать",form=>copyItems(posts,+form.group,form.state==="hidden"))
}
function moveDialog(records,preferred) {
  if(!records.length||!records.every(mayMove))return
  const omit=records.every(r=>r.group===records[0].group)?records[0].group:-1
  const target=preferred??(omit===ui.group?unassigned:ui.group)
  show("Перенести в группу",summary(records)+groupField(target,omit)+hint("Экран получит ленту новой группы. Для сотрудника изменятся права на редактирование и выход из киоска."),"Перенести",form=>{
    const changed=records.filter(r=>r.group!==+form.group)
    if(!changed.length)return notify("Все выбранные уже в группе",false,true)
    commitChange("Перенесено в «"+group(+form.group).name+"» · "+changed.length,()=>changed.forEach(r=>r.group=+form.group))
  })
}

function postForm(post,kind) {
  const format=post?.kind||kind
  const game=format==="game"
  const title=game?"игру":"пост"
  show(post?"Редактировать "+title:"Создать "+title,
    nameInput("Название",post?.title)+
    field("Описание",`<textarea rows="3" maxlength="400" name="description">${escapeText(post?.description||"")}</textarea>`)+
    (game?"":selectField("Формат","kind",[["photo","Фото"],["film","История"]],format)+field("Длительность, с",`<input type="number" name="time" min="3" max="180" required value="${post?.time||15}">`))+
    `<fieldset class="images"><legend>Обложка</legend><div class="covers">${samples.map(([image,title])=>`<label><input type="radio" name="image" value="${image}" aria-label="${escapeText(title)}" ${image===(post?.image||(game?"game":"city"))?"checked":""}><img alt="" src="assets/${image}.jpg"></label>`).join("")}</div></fieldset>`+
    (post?hint("Группа · "+group(post.origin).name):groupField(ui.group))+
    (!post||canControl(post)?check("Скрыть из ленты","hidden",post?.hidden):""),
    post?"Сохранить":"Создать",form=>{
      const fields={title:form.name.trim(),description:form.description.trim(),image:form.image,kind:game?"game":form.kind,time:game?0:+form.time,hidden:!!form.hidden}
      commitChange((post?"Сохранено · ":"Создано · ")+fields.title,()=>{
        if(post)Object.assign(post,fields,{edition:"edit-"+data.nextItem++})
        else{
          const id=data.nextItem++
          const record={...fields,id,edition:id,author:currentUser().id,origin:+form.group}
          data.items.unshift(record)
          switchGroup(record.origin)
          group().ids.push(id)
          ui.tab=entityType(record)
          ui.side="local"
        }
      })
    })
}
function memberForm(record,type) {
  const person=type==="people"
  if(record&&!mayMove(record))return show(record.name,hint(roles[record.role]+" · "+group(record.group).name)+hint("Эта учётная запись защищена ролью."))
  const title=person?"пользователя":"экран"
  const gid=record?.group??ui.group
  const extra=person?
    selectField("Роль","role",roles.map((name,i)=>[i,name]).filter(([id])=>id>ui.role),record?.role??2):
    selectField("Режим","mode",[["TV","ТВ"],["Киоск","Киоск"]],record?.mode||group(gid).mode)
  show(record?"Редактировать "+title:"Добавить "+title,
    nameInput(person?"Имя и фамилия":"Название экрана",record?.name)+groupField(gid)+extra+
    hint(person?"Права сотрудника зависят от его группы.":record?.online===false?"Нет связи. Проверьте питание и сеть. Экран обновится после подключения.":"Экран будет показывать ленту выбранной группы."),record?"Сохранить":"Добавить",form=>{
      const list=person?data.people:data.screens
      if(!checkName(form,list,record))return
      const changes={name:form.name.trim(),group:+form.group,...(person?{role:+form.role}:{mode:form.mode})}
      const apply=()=>commitChange("Сохранено · "+changes.name,()=>{
        if(record)Object.assign(record,changes)
        else{
          list.push({id:list.length,...changes,...(person?{}:{online:false})})
          switchGroup(changes.group)
          ui.tab=type
          ui.side="local"
        }
      })
      if(record&&record.group!==changes.group)return show("Изменить группу?",hint(changes.name+" → "+group(changes.group).name)+hint(person?"У сотрудника изменятся права доступа.":"Экран получит другую ленту."),"Перенести",apply)
      apply()
    })
  if(!person&&!record)modal.querySelector("[name=group]").onchange=e=>modal.querySelector("[name=mode]").value=group(+e.target.value).mode
}
function filters(){
  show("Фильтры",selectField("Группа","source",[[-1,"Все группы"],...allGroups().map(g=>[g.id,g.name])],ui.source)+
    (isContent()?check("Показывать описания","descriptions",ui.descriptions):check("Только экраны без связи","offline",ui.offline))+
    action("reset","Сбросить фильтры","close","quiet"),"Применить",form=>{
      ui.source=+form.source
      ui.descriptions=!!form.descriptions
      ui.offline=!!form.offline
      if(ui.offline)ui.catalog="screens"
      deselect()
      closeSheet()
      render(true)
    })
}
function create(){
  show(isContent()?"Создать":"Добавить",categories().map(([key,title,symbol])=>cmd("make:"+key,({posts:"Создать пост",games:"Создать игру",screens:"Добавить экран",people:"Добавить пользователя"})[key],symbol)).join(""),"",null,"popup")
}
function profile(){
  show("Профиль в макете",hint("Для проверки прав выберите роль. Изменения хранятся в этой вкладке до перезагрузки.")+
    roles.map((name,id)=>cmd("role:"+id,name,ui.role===id?"check":"person",ui.role===id?"accent":"")).join("")+
    cmd("help","Как пользоваться","help")+cmd("restart","Сбросить пример","undo"))
}
function help(){
  show("Работа с группой",`<h3>Смена группы</h3>${hint("Нажмите на название группы. Кнопка с тремя точками рядом открывает действия с группой.")}
    <h3>Контент</h3>${hint("Плюс в каталоге добавляет независимую копию в выбранную группу. Галочка означает, что такая версия уже есть. Удаление из группы сохраняет оригинал в каталоге. Удаление оригинала сохраняет независимые копии.")}
    ${hint("Откройте меню поста для предпросмотра в киоске или на ТВ. В макете игры представлены обложками.")}
    <h3>Выбор и порядок</h3>${hint("Команда «Выбрать» работает внутри одной панели. На компьютере доступны Ctrl, Shift и перетаскивание. В меню поста есть команды «Выше» и «Ниже».")}
    <h3>Экраны и пользователи</h3>${hint("Перенос меняет группу экрана или сотрудника. Все данные демонстрационные. Реальные экраны, публикации и учётные записи не меняются.")}`)
}
