let previewItem

function previewPhoto(image) {
  const path = new URL("assets/" + image + ".jpg", document.baseURI).href
  return {image_kiosk:path, image_tv:path, image_thumb:path}
}

function prepareFrame(mode) {
  const post = previewItem
  const root = $("#frame-" + mode).content.firstElementChild.cloneNode(true)
  const frame = root.querySelector(":scope > div")
  const event = {
    ...previewPhoto(post.image),
    id:post.id+1,
    short_description:[post.title,post.description].filter(Boolean).join(" · "),
    tags:[],story_audio:"",
    story_slides:post.kind==="film" ? [post.image,"meeting","city"].map(image=>({
      ...previewPhoto(image),duration_ms:Math.max(1000,Math.round(post.time*1000/3))
    })) : []
  }
  frame.querySelector("[data-preview-snapshot]").dataset.previewSnapshot = JSON.stringify({
    events:[event],tags:[],content_version:1,local_volume:0
  })
  frame.querySelector(".feed-action[href]")?.remove()
  frame.remove()
  const page = document.implementation.createHTMLDocument("")
  for(const attr of root.attributes) page.documentElement.setAttribute(attr.name,attr.value)
  page.head.replaceChildren(...root.childNodes)
  page.body.className = frame.className
  page.body.replaceChildren(...frame.childNodes)
  postPreviewFrame.srcdoc = "<!doctype html>" + page.documentElement.outerHTML
}

function openPreview(post) {
  closeSheet()
  previewItem=post
  const mode=post.kind==="game"?"kiosk":group(post.origin).mode==="TV"?"tv":"kiosk"
  postPreview.querySelector('[data-preview-screen="tv"]').hidden=post.kind==="game"
  prepareFrame(mode)
  showPostPreview(location.href,mode)
}

postPreview.addEventListener("click",event=>{
  const button=event.target.closest("[data-preview-screen]")
  if(button) prepareFrame(button.dataset.previewScreen)
},true)
postPreview.addEventListener("close",()=>{
  postPreviewFrame.removeAttribute("srcdoc")
  previewItem=null
})
