let submitAction
let returnFocus
function closeModal() {
  modal.close()
  modal.innerHTML=""
  if(returnFocus?.isConnected) returnFocus.focus({preventScroll:true})
}
function show(title,body,save="",onSubmit=null,cls="") {
  if(!modal.open) returnFocus=document.activeElement
  modal.className=cls
  modal.innerHTML=`<form>
    <div class="bar"><h2 id="modal-title">${escapeText(title)}</h2>${only("close","close","Закрыть")}</div>
    <div class="dialog-body scroll">${body}</div>
    ${save?`<footer>${action("close","Отмена","","outline")}<button class="${cls==="confirm"?"danger":"primary"}" type="submit">${escapeText(save)}</button></footer>`:""}
  </form>`
  submitAction=onSubmit
  if(!modal.open) modal.showModal()
  modal.querySelector("input:not([type=checkbox]),select,button[data-do=close]")?.focus({preventScroll:true})
}
modal.addEventListener("submit",event=>{
  event.preventDefault()
  const form=new FormData(event.target)
  if(submitAction) submitAction(Object.fromEntries(form))
})
modal.addEventListener("cancel",event=>{
  event.preventDefault()
  closeModal()
})
const field = (label,html) => `<label class="field">${label}${html}</label>`
const input = (label,value="",name="name") => field(label,`<input name="${name}" maxlength="90" value="${escapeText(value)}" required pattern=".*\\S.*">`)
const select = (label,name,html) => field(label,`<select name="${name}">${html}</select>`)
const choice = (label,name,opts,val) => select(label,name,options(opts.map(x=>[x,x]),val))
const destination = id => select("Группа","group",groupOptions(id))
const hint = txt => `<p class="hint">${escapeText(txt)}</p>`
const checkField = (label,name,checked=false) => `<label class="checkline"><input type="checkbox" name="${name}" ${checked?"checked":""}>${escapeText(label)}</label>`

function compare() {
  show("Четыре макета",hint("Оценка по удобству повседневной работы на компьютере и телефоне. При переходе откроется исходный пример.")+
    layouts.map(([file,title,desc],i)=>`<a class="variant ${i+1===rank?"current":""}" href="${file}.html" ${i+1===rank?'aria-current="page"':""}>
      <b>0${i+1}</b><span><strong>${title}</strong><small>${desc}</small></span>${icon(i+1===rank?"check":"right")}</a>`).join("")+
      (self===top?action("phone","Посмотреть на смартфоне","phone","outline phone-test"):"")+
      action("help","Сценарии для сравнения","help","quiet"))
}
function profile() {
  show("Демонстрационный профиль",hint("Данные вымышлены. Все изменения остаются в этой вкладке до её перезагрузки.")+
    roles.map((name,i)=>action("role:"+i,name,i===ui.role?"check":"users",i===ui.role?"accent":"outline")).join("")+
    hint("Сотруднику доступна работа с материалами своего офиса. Управление правами и экранами доступно администраторам.")+
    action("help","Справка","help","quiet")+action("reset","Вернуть исходные данные","clock","quiet"))
}
function help() {
  show("Как сравнить макеты",`
    <h3>1. Добавьте меню в офис</h3>${hint("Найдите «Меню» в каталоге и добавьте в «Офис Москва». В матрице поставьте отметку в столбце офиса. В доске откройте каталог под очередью группы.")}
    <h3>2. Измените порядок</h3>${hint("Перетащите материал за ручку или откройте его меню и выберите стрелку. В матрице нажмите заголовок группы. Проверьте результат в предпросмотре.")}
    <h3>3. Проверьте экраны</h3>${hint("Найдите экран без связи и откройте его карточку. Перенос экрана меняет его ленту.")}
    <h3>Своя и общая ленты</h3>${hint("В списке группы показаны её материалы. В предпросмотр общей ленты включены также материалы других открытых групп. Повторы объединяются. Игры доступны в режиме киоска.")}
    ${hint("Макет имитирует назначения. Публикация, воспроизведение видео, запуск игр и подключение реальных устройств не выполняются.")}`)
}
function pick() {
  show("Выберите группу",allowed().map(g=>groupPick(g)).join("")+(ui.role!==2?action("editGroup:new","Создать группу","add","outline"):""))
}
function editGroup(id) {
  const create=id==="new"
  const g=create?{name:"",mode:"TV",volume:40,language:"Русский",shared:false}:group(+id)
  if(ui.role===2) return help()
  const scope=shared=>{
    const others=data.groups.filter(x=>x.shared && x!==g)
    const members=shared?[g,...others]:[g]
    const counts=members.reduce((n,x)=>n+assigned(x.id).length,0)
    const count=new Set(members.flatMap(x=>x.ids||[])).size
    const names=others.map(x=>x.name).join(", ")
    const message=shared?(others.length?"Объединение с группами «"+names+"».":"Других открытых групп пока нет."):"Только материалы этой группы."
    return message+" В ленте будет материалов — "+count+", экранов — "+counts+"."
  }
  show(create?"Новая группа":"Настройки группы",input("Название",g.name)+
    checkField("Общая лента с открытыми группами","shared",g.shared)+
    `<p id="effects" class="hint">${escapeText(scope(g.shared))}</p>
    <h3>Для новых экранов</h3>`+
    choice("Режим","mode",["TV","Киоск"],g.mode)+choice("Язык","language",["Русский","English","Deutsch"],g.language)+
    field("Громкость, %",`<input type="number" name="volume" min="0" max="100" required value="${g.volume}">`),
    create?"Создать":"Сохранить",form=>{
      if(!uniqueName(form.name,data.groups,g)) return
      const changes={name:form.name.trim(),mode:form.mode,language:form.language,volume:+form.volume,shared:!!form.shared}
      function commit() {
        update(create?"Группа создана":"Настройки сохранены",()=>{
          if(create){
            data.groups.push({...changes,id:data.groups.length,ids:[],symbol:"group"})
            chooseGroup(data.groups.length-1)
          }else Object.assign(g,changes)
        })
        if(create && view==="board") showLane()
      }
      if(changes.shared!==g.shared && !create) return show("Изменить состав ленты?",hint(scope(changes.shared))+hint("Изменение коснётся и других участников общей ленты."),"Подтвердить",commit)
      commit()
    })
  modal.querySelector("[name=shared]").onchange=e=>$("#effects").textContent=scope(e.target.checked)
}
function uniqueName(name,list,original) {
  const field=modal.querySelector("[name=name]")
  if(list.some(x=>x!==original && x.name.toLowerCase()===name.trim().toLowerCase())) {
    field.setCustomValidity("Такое имя уже есть. Укажите другое.")
    field.oninput=()=>field.setCustomValidity("")
    field.reportValidity()
    return false
  }
  return true
}

function person(id) {
  const x=data.people[+id]
  if(x && (!x.role || ui.role>=x.role)) return show(x.name,hint(roles[x.role]+" · "+group(x.group).name)+hint("Этот профиль защищён. Изменять можно только роли ниже своей."))
  show(x?"Права сотрудника":"Новый пользователь",input("Имя",x?.name)+
    select("Роль","role",options(roles.map((name,i)=>[i,name]).filter(([i])=>i>ui.role),x?.role??2))+
    destination(x?.group??ui.group)+hint("Группа определяет, с какими материалами может работать сотрудник."),
    "Сохранить",form=>{
      if(!uniqueName(form.name,data.people,x)) return
      update("Профиль сохранён",()=>{
        const fields={name:form.name.trim(),group:+form.group,role:+form.role}
        if(x) Object.assign(x,fields)
        else data.people.push(fields)
      })
    })
}
function device(id) {
  const d=data.screens[+id]
  const note=d&&!d.online?"Нет связи. Проверьте питание и сеть. До подключения экран продолжит показывать последнюю сохранённую ленту.":"В макете устройство не подключается к серверу."
  if(ui.role===2) return show(d.name,hint(note))
  const target=d?.group??(ui.screenFilter===-1?ui.group:ui.screenFilter)
  show(d?"Настройки экрана":"Новый экран",input("Название",d?.name)+destination(target)+
    choice("Режим","mode",["TV","Киоск"],d?.mode||group(target).mode)+hint(note)+
    (d?hint("После переноса экран получит ленту новой группы. Сами материалы останутся на месте."):""),
    "Сохранить",form=>{
      if(!uniqueName(form.name,data.screens,d)) return
      update("Экран сохранён в группе «"+group(+form.group).name+"»",()=>{
        const fields={name:form.name.trim(),group:+form.group,mode:form.mode}
        if(d) Object.assign(d,fields)
        else data.screens.push({...fields,id:data.screens.length,online:false})
        ui.screenFilter=-1
      })
    })
  if(!d) modal.querySelector("[name=group]").onchange=e=>modal.querySelector("[name=mode]").value=group(+e.target.value).mode
}

function preview(id,index=0,mode=ui.games?"Киоск":"TV") {
  const list=playback(id,ui.games)
  if(!list.length) return show("Предпросмотр",empty("Сначала добавьте материал в группу"))
  const at=(index+list.length)%list.length
  const it=list[at]
  show("Предпросмотр · "+group(id).name,
    `<div class="inline">${["TV","Киоск"].map(m=>action("preview:"+id+":"+at+":"+m,m,m==="TV"?"screen":"phone",m===mode?"accent":"outline",m,m==="TV"&&ui.games?"disabled":"")).join("")}</div>
    <div class="display ${mode==="TV"?"tv":"kiosk"}">${asset(it)}
      <div><h2>${escapeText(it.title)}</h2><p>${escapeText(it.description)}</p></div>
    </div>
    <div class="bar">${only("preview:"+id+":"+(at-1)+":"+mode,"left","Назад","outline")}<strong>${at+1} / ${list.length}</strong>${only("preview:"+id+":"+(at+1)+":"+mode,"right","Далее","outline")}</div>`+
    hint((group(id).shared?"Общая лента · ":"Своя лента · ")+details(it)+" · "+(ui.games?"Обложка игры":"Статичный пример")),"",null,"preview")
}
function inspect(source,id) {
  const it=item(id)
  const fromLib=source==="library"
  const g=fromLib?group():group(+source)
  const list=groupItems(g.id,it.kind==="game")
  const at=list.indexOf(it)
  const inGroups=data.groups.filter(x=>x.ids.includes(id))
  const order=!fromLib && ui.role!==2?`<div class="bar">
    ${only("move:"+source+":"+id+":-1","up","Выше","outline",at===0?"disabled":"")}
    <strong>Позиция ${at+1} из ${list.length}</strong>
    ${only("move:"+source+":"+id+":1","down","Ниже","outline",at===list.length-1?"disabled":"")}
  </div>`:""
  show(it.title,`<img class="detail-cover" src="assets/${it.image}.jpg" alt="">`+
    hint(details(it)+" · "+group(it.origin).name)+`<p>${escapeText(it.description)}</p>`+order+
    hint("В группах · "+(inGroups.map(x=>x.name).join(", ")||"нет назначений"))+
    (fromLib && at<0?action("add:"+id,"Добавить в «"+g.name+"»","add","primary"):"")+
    (ui.role!==2?action("copy:"+id,"Добавить в другую группу","copy","outline"):"")+
    (ui.role!==2||!fromLib?action("edit:"+source+":"+id,fromLib?"Изменить в каталоге":"Изменить в группе","edit","outline"):"")+
    (!fromLib?action("remove:"+source+":"+id,"Убрать из группы","remove","danger-text"):
      ui.role===0 && !inGroups.length?action("delete:"+id,"Удалить из каталога","remove","danger-text"):""))
}

function editor(source,id) {
  const it=item(id)
  const general=source==="library"
  const g=general?group():group(+source)
  const kind=it?.kind||(ui.type==="game"?"game":"photo")
  show(it?"Изменить материал":"Новый материал",
    input("Название",it?.title)+
    (it?hint(details(it)):select("Формат","kind",options(Object.entries(formats),kind)))+
    field("Описание",`<textarea name="description" rows="2" maxlength="240">${escapeText(it?.description||"")}</textarea>`)+
    `<div id="timing" ${kind==="game"?"hidden":""}>${field("Длительность, с",`<input type="number" name="time" min="1" max="600" required value="${it?.time||15}">`)}</div>`+
    field("Обложка",`<span class="covers">${samples.map(([image,title])=>`<label><input type="radio" name="image" value="${image}" aria-label="${title}" ${image===(it?.image||"city")?"checked":""}><img alt="" src="assets/${image}.jpg"></label>`).join("")}</span>`)+
    (!it?destination(g.id)+hint("Материал появится в каталоге и в конце очереди группы."):
      hint(general?"Изменения затронут все группы, где есть этот материал.":"В этой группе появится отдельная копия. Оригинал останется в каталоге.")),
    it?"Сохранить":"Создать",form=>{
      const type=form.kind||kind
      const changes={title:form.name.trim(),description:form.description.trim(),time:type==="game"?0:+form.time,kind:type,image:form.image}
      update(it?"Материал сохранён":"Добавлено в «"+group(+form.group).name+"»",()=>{
        if(it && general) return Object.assign(it,changes)
        const target=it?g:group(+form.group)
        const key=Math.max(0,...data.items.map(x=>x.id))+1
        data.items.unshift({...changes,id:key,origin:target.id})
        if(it) target.ids.splice(target.ids.indexOf(id),1,key)
        else target.ids.push(key)
        chooseGroup(target.id)
        ui.games=type==="game"
        clearFilters()
      })
    })
  if(!it) modal.querySelector("[name=kind]").onchange=e=>$("#timing").hidden=e.target.value==="game"
}

function filters() {
  const picker=modal.open && modal.classList.contains("picker")
  show("Настройка каталога",select("Группа-источник","origin",options([[-1,"Все группы"],...data.groups.map(g=>[g.id,g.name])],ui.origin))+
    checkField("Показывать описания","descriptions",ui.descriptions),"Применить",form=>{
      ui.origin=+form.origin
      ui.descriptions=!!form.descriptions
      clearSelection()
      closeModal()
      render()
      if(picker) showPicker()
    })
}

function targetDialog(ids) {
  show("Добавить в группу",hint(ids.map(id=>item(id).title).join(", "))+destination(ui.group)+hint("Уже добавленные материалы не будут дублироваться."),"Добавить",form=>addItems(+form.group,ids))
}

function removeItems(g,ids) {
  show("Убрать из «"+g.name+"»?",hint(ids.map(id=>item(id).title).join(", "))+hint("Материалы останутся в каталоге и других группах."),"Убрать",()=>{
    update("Убрано из группы «"+g.name+"»",()=>{
      g.ids=g.ids.filter(id=>!ids.includes(id))
      ui.slide=0
    })
  },"confirm")
}

function orderDialog(id) {
  ui.group=id
  show("Порядок · "+group().name,
    `<div class="inline">${["Посты","Игры"].map((x,i)=>action("orderTab:"+i,x,i?"game":"photo",!!i===ui.games?"accent":"outline")).join("")}</div>`+
    action("editGroup:"+id,"Настройки группы","settings","quiet")+
    action("preview:"+id,"Предпросмотр","play","outline")+feedList(group()),"",null,"order")
}
