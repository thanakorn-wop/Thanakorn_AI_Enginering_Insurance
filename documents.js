/* Imported images stay in this browser. Only category names go into triage. */
const attachments = new Map();
let activeDocCase = "";
let docVersion = 0;
let docReady = false;
let docStore;
let storeFailed = false;
function database() {
  if (!docStore) docStore = new Promise((resolve,reject)=>{
    const req = indexedDB.open("claimdesk-imports",1);
    req.onupgradeneeded = ()=>req.result.createObjectStore("cases");
    req.onsuccess = ()=>resolve(req.result);
    req.onerror = ()=>reject(req.error);
  });
  return docStore;
}
async function readFiles(id) {
  const db = await database();
  return new Promise((resolve,reject)=>{
    const request=db.transaction("cases").objectStore("cases").get(id);
    request.onsuccess=()=>resolve(request.result);
    request.onerror=()=>reject(request.error);
  });
}
async function persistDocs() {
  const id=activeDocCase, files=attachments.get(id);
  if (!id || !files || storeFailed) return;
  try {
    const db=await database();
    await new Promise((resolve,reject)=>{
      const tx=db.transaction("cases","readwrite");
      tx.oncomplete=resolve;
      tx.onabort=()=>reject(tx.error);
      tx.objectStore("cases").put(files,id);
    });
  } catch {
    storeFailed=true;
    byId("importNotice").textContent="เก็บภาพข้ามการรีเฟรชไม่ได้ ภาพยังใช้คัดกรองในหน้านี้ได้";
  }
}
const photoUrls=[];
function showFiles() {
  for (const url of photoUrls) URL.revokeObjectURL(url);
  photoUrls.length=0;
  const list=byId("docs");list.replaceChildren();
  for (const f of attachments.get(activeDocCase)||[]) {
    const row=node("article");row.className="importRow";
    const img=node("img");img.alt=f.name;
    const url=f.blob?URL.createObjectURL(f.blob):f.url;
    if(f.blob)photoUrls.push(url);
    img.src=url;
    const preview=node("button");preview.type="button";preview.className="previewImg";
    preview.title="ดูภาพ "+f.name;preview.append(img);
    preview.onclick=()=>{byId("largePhoto").src=url;byId("photoDialog").showModal();};
    const content=node("div");content.append(node("strong",f.name));
    const options=node("details");options.open=!f.type;
    options.append(node("summary", f.type?labels[f.type]+" · เปลี่ยนประเภท":"ไม่รู้จักภาพนี้ · เลือกประเภทเอกสาร"));
    const group=node("div");group.className="checks";
    for(const t of catalog.documents){
      const label=node("label"), radio=node("input");
      radio.type="radio";radio.name="type-"+f.id;radio.checked=f.type===t;
      radio.onchange=()=>{f.type=t;showFiles();persistDocs();clearResult("เปลี่ยนประเภทภาพแล้ว กรุณาคัดกรองอีกครั้ง");};
      label.append(radio,document.createTextNode(labels[t]));group.append(label);
    }
    options.append(group);content.append(options);
    const remove=node("button","ลบภาพ");remove.type="button";remove.className="ghost";
    remove.onclick=()=>{attachments.set(activeDocCase,attachments.get(activeDocCase).filter(item=>item!==f));showFiles();persistDocs();clearResult("ลบภาพแล้ว กรุณาคัดกรองอีกครั้ง");};
    row.append(preview,content,remove);list.append(row);
  }
}
async function restoreDocs(c) {
  const v=++docVersion,id=c.claim_id||"";activeDocCase=id;docReady=false;
  byId("picker").disabled=true;byId("importNotice").textContent="";
  if(!id)attachments.set("",[]);
  showFiles();
  if(!attachments.has(id)){
    let saved;
    try{saved=await readFiles(id);}catch{storeFailed=true;}
    if(v!==docVersion)return false;
    const initial=(c.documents||[]).map(type=>{
      const m=catalog.mock_documents.find(m=>m.type===type);
      return {id:crypto.randomUUID(),name:m.file,type,url:m.url};
    });
    attachments.set(id,saved||initial);
  }
  docReady=true;byId("picker").disabled=!id;showFiles();
  if(!id)byId("importNotice").textContent="กรอกหมายเลขเคลมก่อนนำเข้า";
  if(storeFailed)byId("importNotice").textContent="ภาพจะเก็บเฉพาะรอบที่เปิดหน้านี้";
  return true;
}
function documentTypes() {
  return [...new Set((attachments.get(activeDocCase)||[]).map(f=>f.type).filter(Boolean))];
}
async function importFiles() {
  const v=docVersion, files=Array.from(byId("picker").files);
  byId("picker").value="";if(!files.length||!docReady)return;
  const errors=[];const next=[];
  for(const file of files){
    try{
      if(!["image/jpeg","image/png","image/webp"].includes(file.type)||file.size>10*1024*1024) throw Error();
      const picture=await createImageBitmap(file);picture.close();
      const digest=await crypto.subtle.digest("SHA-256",await file.arrayBuffer());
      const hash=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,"0")).join("");
      const match=catalog.mock_documents.find(m=>m.sha256===hash || m.original_sha256===hash);
      next.push({id:crypto.randomUUID(),name:file.name,blob:file,type:match?.type||""});
    }catch{errors.push(file.name);}
  }
  if(v!==docVersion)return;
  attachments.get(activeDocCase).push(...next);
  showFiles();await persistDocs();
  if(v!==docVersion)return;
  clearResult("รายการภาพเปลี่ยนแล้ว กรุณาคัดกรองอีกครั้ง");
  byId("importNotice").textContent=["นำเข้า "+next.length+" ภาพ",errors.length?"เปิดภาพไม่ได้: "+errors.join(", "):"",storeFailed?"เก็บได้เฉพาะรอบนี้":""].filter(Boolean).join(" · ");
}

