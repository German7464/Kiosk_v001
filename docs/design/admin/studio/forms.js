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
  if(!modal.open)return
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
    modal.querySelector(".dialog-body input:not([type=checkbox],[type=radio]),.menu-command:not(:disabled),.dialog-body select")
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
  </div>`).join("")
  show("Сменить группу",`<input type="search" id="group-search" aria-label="Поиск группы" placeholder="Поиск группы"><div class="group-options">${entries}</div>
    <p class="hint" id="missing" hidden>Группа не найдена</p>`,"",null,"popup group-picker")
  $("#group-search").oninput=e=>{
    const term=e.target.value.toLowerCase().trim()
    modal.querySelectorAll(".group-option").forEach(row=>row.hidden=!row.dataset.name.includes(term))
    $("#missing").hidden=!!modal.querySelector(".group-option:not([hidden])")
  }
}
function groupMenu(g){
  show(g.name,cmd("groupInfo:"+g.id,"Информация","info")+
    cmd("groupForm:"+g.id,"Редактировать группу","edit")+
    cmd("idle","Бездействие · "+data.idle+" мин","clock")+
    (g.id===unassigned?"":cmd("groupDelete:"+g.id,"Удалить группу","remove","danger-text")),"",null,"popup")
}
function groupForm(gid) {
  const g=group(gid)
  const fixed=gid===unassigned
  const picker=Object.entries(symbols).map(([id,label])=>
    `<label title="${label}"><input type="radio" name="symbol" value="${id}" aria-label="${label}" ${id===(g?.symbol||"office")?"checked":""}><span>${icon(id)}</span></label>`).join("")
  show(g?"Редактировать группу":"Создать группу",(fixed?groupLabel(g):nameInput("Название группы",g?.name)+
    `<fieldset class="symbols"><legend>Значок группы</legend><div>${picker}</div></fieldset>`)+
    "<h3>Настройки экранов</h3>"+hint(g?"Режим, язык и звук из группы получают "+assigned(g.id).filter(s=>s.inherit).length+" из "+assigned(g.id).length+" экранов. Собственные темы экранов сохранятся.":"Эти параметры будут использовать экраны с настройками группы.")+
    displayFields(g||defaults),g?"Сохранить":"Создать группу",form=>{
      if(!fixed&&!checkName(form,allGroups(),g))return
      const changes={name:fixed?g.name:form.name.trim(),symbol:fixed?g.symbol:form.symbol,mode:form.mode,theme:form.theme,language:form.language,volume:+form.volume}
      commitChange((g?"Группа обновлена · ":"Создана группа · ")+changes.name,()=>{
        if(g){
          Object.assign(g,changes)
          assigned(g.id).forEach(s=>transferMember(s,g.id))
        }else{
          const id=data.nextGroup++
          data.groups.push({...changes,id,ids:[]})
          switchGroup(id)
          ui.side="local"
        }
      })
    })
}
function confirmGroup(gid) {
  if(gid===unassigned)return
  const g=group(gid)
  const materials=contentOf(gid).length
  const affected=materials+assigned(gid).length+team(gid).length
  const describe=id=>{
    const target=group(id)
    return "В «"+target.name+"» после переноса будет "+screenCount(assigned(id).length+assigned(gid).length)+". Пользователей — "+(team(id).length+team(gid).length)+", постов — "+(contentOf(id).length+materials)+". "+
      "Экраны получат ленту и наследуемые настройки новой группы."+(team(gid).length?" Права сотрудников изменятся.":"")
  }
  show("Удалить группу «"+g.name+"»?",affected?
    hint("Сохраним все посты ("+materials+"), экраны ("+assigned(gid).length+") и пользователей ("+team(gid).length+").")+
    (materials>g.ids.length?hint("Из них только в каталоге — "+(materials-g.ids.length)+"."):"")+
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
    const queue=g.ids.map(item)
    const ordered=side==="local"&&isAdmin()&&queue.length>1
    body+=cmd("preview:"+key,"Предпросмотр","eye")+
      (canEdit(r)?cmd("edit:"+key,"Редактировать","edit"):"")+
      (!r.hidden&&copyTargets([r]).length?cmd("copy:"+key,"Скопировать в группу","copy"):"")+
      (canControl(r)&&placed(r)?cmd("visibility:"+key,r.hidden?"Показать":"Скрыть",r.hidden?"eye":"hide"):"")+
      (ordered?`<div class="order-tools">${cmd("move:"+key+":-1","Выше","up","",r===queue[0])}${cmd("move:"+key+":1","Ниже","down","",r===queue.at(-1))}</div>`:"")+
      (side==="local"&&canControl(r)?cmd("delete:local:"+key,"Убрать пост","minus"):"")+
      (canControl(r)?cmd("delete:all:"+key,"Удалить пост","remove","danger-text"):"")
  }else{
    body+=cmd("info:"+key,"Информация","info")
    if(mayEditMember(r)){
      body+=cmd("edit:"+key,"Редактировать","edit")+
        (mayMove(r)?cmd("relocate:"+key,"Перенести в группу","transfer"):"")+
        (r.mode?cmd("service:"+key,"Обслуживание экрана","settings"):cmd("block:"+key,r.blocked?"Разблокировать":"Заблокировать","lock"))+
        cmd("removeMember:"+key,r.mode?"Удалить экран":"Удалить пользователя","remove","danger-text")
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
  const label=(local?"Убрать":"Удалить")+(one?" пост":" выбранные посты ("+posts.length+")")
  const message=local?"Только из группы «"+group().name+"». "+(one?"Пост останется":"Посты останутся")+" в общем каталоге. Вернуть можно кнопкой «+».":
    (one?"Пост будет удалён":"Выбранные посты будут удалены")+" у всех, во всех группах и из общего каталога. Независимые копии сохранятся."
  show(label+"?",(local?"":'<strong class="danger-text">Удаление без возврата. Отменить его нельзя.</strong>')+hint(message)+summary(posts),local?"Убрать из группы":"Удалить навсегда",()=>{
    commitChange((local?"Убрано из группы · ":"Удалено навсегда · ")+posts.length,()=>deletePosts(posts,local),false,local)
  },"danger-sheet")
}
function copyDialog(posts) {
  const targets=copyTargets(posts)
  if(!targets.length)return
  const first=targets.find(g=>g.id===ui.group)||targets[0]
  show("Скопировать в группу",summary(posts)+selectField("Группа","group",targets.map(g=>[g.id,g.name]),first.id)+
    selectField("После копирования","state",[["live","Показать в ленте"],["hidden","Скрыть для правки"]],"live")+
    hint("Копии можно менять независимо от оригиналов. Совпадающие версии пропускаются."),"Скопировать",form=>copyItems(posts,+form.group,form.state==="hidden"))
}
function moveDialog(records,preferred) {
  if(!records.length||!records.every(mayMove))return
  const omit=records.every(r=>r.group===records[0].group)?records[0].group:-1
  const fallback=omit===unassigned?accessibleGroups().find(g=>g.id!==omit).id:unassigned
  const target=preferred??(omit===ui.group?fallback:ui.group)
  const effects=[records.some(r=>r.mode)?"У экранов изменится лента.":"",records.some(r=>!r.mode)?"У сотрудников изменятся права на редактирование и выход из киоска.":""]
  const fixed=preferred!==undefined
  const title=fixed?"Перенести в «"+group(target).name+"»?":"Перенести в группу"
  show(title,summary(records)+(fixed?"":groupField(target,omit))+hint(effects.join(" ").trim()),"Перенести",form=>{
    const destination=fixed?target:+form.group
    const changed=records.filter(r=>r.group!==destination)
    if(!changed.length)return notify("Все выбранные уже в группе",false,true)
    commitChange("Перенесено в «"+group(destination).name+"» · "+changed.length,()=>changed.forEach(r=>transferMember(r,destination)))
  })
}

function memberForm(record,type) {
  const person=type==="people"
  if(!record&&!person)return pairScreen()
  if(record&&!mayEditMember(record))return memberInfo(record)
  const title=person?"пользователя":"экран"
  const gid=record?.group??ui.group
  const extra=person?
    selectField("Роль","role",roles.map((name,i)=>[i,name]).filter(([id])=>id>ui.role),record?.role??2):
    displayFields(record,true)
  show(record?"Редактировать "+title:"Добавить "+title,
    nameInput(person?"Имя и фамилия":"Название экрана",record?.name)+(record?groupLabel(group(gid)):groupField(gid))+extra+
    hint(person?"Права сотрудника зависят от его группы. В программе логин и пароль задаются в разделе «Экраны» (/admin/screens).":record.online===false?"Нет связи. Экран обновится после подключения.":"Собственная тема экрана имеет приоритет над темой группы."),record?"Сохранить":"Добавить",form=>{
      if(!checkName(form,person?data.people:data.screens,record))return
      const changes={name:form.name.trim(),group:record?.group??+form.group,...(person?{role:+form.role}:{mode:form.mode,volume:+form.volume,language:form.language,theme:form.theme,inherit:!!form.inherit})}
      commitChange("Сохранено · "+changes.name,()=>{
        if(record){
          Object.assign(record,changes)
          transferMember(record,gid)
        }else{
          data.people.push({id:data.nextPerson++,...changes})
          switchGroup(changes.group)
          ui.tab=type
          ui.side="local"
        }
      })
    })
  if(!person)modal.querySelector("[name=inherit]").onchange=e=>modal.querySelector(".display-fields").hidden=e.target.checked
}
function filters(){
  show("Фильтры",selectField("Группа","source",[[-1,"Все группы"],...allGroups().map(g=>[g.id,g.name])],ui.source)+
    (isContent()?check("Показывать описания","descriptions",ui.descriptions):check("Только экраны без связи","offline",ui.offline))+
    (ui.source!==-1||ui.offline||isContent()&&ui.descriptions?action("resetSource","Сбросить фильтры","close","quiet"):""),"Применить",form=>{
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
  show("Профиль в макете",hint("Для проверки прав выберите роль. Изменения хранятся в этой вкладке до перезагрузки.")+
    roles.map((name,id)=>cmd("role:"+id,name,ui.role===id?"check":"person",ui.role===id?"accent":"",!data.people.some(p=>p.role===id&&!p.blocked))).join("")+
    cmd("sessions","Мои сеансы","clock")+
    (isAdmin()?cmd("access","Запросы доступа","lock"):"")+
    cmd("restart","Сбросить пример","undo"))
}
function help(){
  show("Работа с группой",`<h3>Группа</h3>${hint(isAdmin()?"Нажмите на название, чтобы выбрать группу. Кнопка «⋯» рядом открывает информацию, настройки экранов и общий таймер бездействия. Группа «Нераспределённые» постоянная.":"Рабочую группу назначает администратор. Удалять и скрывать можно только свои посты.")}
    <h3>Контент</h3>${hint("Плюс в каталоге возвращает пост в его группу или добавляет независимую копию в другую. Галочка означает, что такая версия уже есть. «Убрать пост» сохраняет оригинал в каталоге. «Удалить пост» удаляет его у всех без возврата. Независимые копии сохраняются.")}
    ${hint("Нажмите на пост для предпросмотра на ТВ или в киоске. Для редактирования откройте меню «⋯».")}
    <h3>Выбор и порядок</h3>${hint("Команда «Выбрать» работает внутри одной панели. На компьютере доступны Ctrl и Shift. Администратор меняет порядок перетаскиванием или командами «Выше» и «Ниже».")}
    <h3>Экраны и пользователи</h3>${hint("Перенос меняет группу экрана или сотрудника. Все данные демонстрационные. Реальные экраны, публикации и учётные записи не меняются.")}`)
}
