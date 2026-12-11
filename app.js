"use strict";
const byId = id => document.getElementById(id);
const form = byId("form");
const field = key => form.elements.namedItem(key);
const labels = {
  "collision":"รถชน", "theft":"รถหาย", "fire":"ไฟไหม้", "flood":"น้ำท่วม",
  "third-party damage":"ทรัพย์สินบุคคลภายนอกเสียหาย", "unknown":"ยังไม่ทราบ",
  "claim form":"แบบฟอร์มเคลม", "driving license":"สำเนาใบขับขี่", "vehicle registration":"ทะเบียนรถ",
  "damage photos":"ภาพความเสียหาย", "incident report":"รายงานเหตุการณ์", "police report":"ใบแจ้งความ",
  "third-party contact":"ข้อมูลติดต่อคู่กรณี", "third-party evidence":"หลักฐานของคู่กรณี",
  "illegal racing":"แข่งขันรถผิดกฎหมาย", "alcohol/drug impairment":"ขับขี่ภายใต้ฤทธิ์สุราหรือยา",
  "intentional damage":"จงใจก่อความเสียหาย", "outside geographic coverage":"นอกพื้นที่คุ้มครอง",
  third_party:"มีบุคคลภายนอกเกี่ยวข้อง", repeated_claims:"มีสัญญาณเคลมซ้ำ",
  severe_damage:"ความเสียหายรุนแรง", weak_evidence:"หลักฐานมีน้ำหนักน้อย",
  inconsistent_story:"คำบอกเล่าขัดกันอย่างมีนัยสำคัญ", suspicious_pattern:"พบรูปแบบที่น่าสงสัย",
  conflicting_info:"ข้อมูลทั่วไปขัดแย้งกัน",
  "Incident date":"วันที่เกิดเหตุ", "Claim submitted date":"วันที่ยื่นเคลม",
  "Customer claim history":"ประวัติการเคลม", "Confirmation of incident type":"การยืนยันประเภทเหตุการณ์",
  "Reason for late submission":"เหตุผลที่ยื่นเคลมล่าช้า",
  "Verification of late submission reason":"การตรวจสอบเหตุผลที่ยื่นล่าช้า"
};
const routes = {"Standard processing":["ดำเนินการตามปกติ","green"], "Manual review":["ส่งเจ้าหน้าที่ตรวจสอบ","amber"],
  "Fraud review":["ส่งทีมตรวจสอบความเสี่ยง","purple"], "Rejection review":["ส่งพิจารณาข้อยกเว้น","red"]};
const inputs = ["claim_id","customer","vehicle","incident_date","submitted_date","event","description","history","exclusion","late_reason","late_status"];
let catalog, record, epoch = 0;
function node(tag, content) {
  const item = document.createElement(tag);
  if (content !== undefined) item.textContent = content;
  return item;
}
function checks(id, values, name) {
  for (const value of values) {
    const label = node("label"), box = node("input");
    box.type = "checkbox"; box.name = name; box.value = value;
    label.append(box, document.createTextNode(labels[value] || value));
    byId(id).append(label);
  }
}
function clearResult(message) {
  epoch++;
  record = null;
  byId("reply").textContent="";
  byId("result").hidden = true;
  byId("empty").hidden = false;
  byId("empty").textContent = message || "กดคัดกรองเคลมเพื่อประเมินข้อมูลปัจจุบัน";
  byId("submit").disabled = false;
  byId("status").textContent = message || "";
}
async function loadCase(c) {
  const provider = byId("provider").value;
  form.reset();
  byId("provider").value = provider;
  byId("reply").textContent="";
  for (const key of inputs) field(key).value = c[key] || "";
  for (const name of ["documents","observations"]) {
    for (const box of form.querySelectorAll('input[name="' + name + '"]')) box.checked = (c[name] || []).includes(box.value);
  }
  byId("tag").textContent = c.claim_id || "";
  clearResult();
  return restoreDocs(c);
}
function readCase() {
  const c = Object.fromEntries(inputs.map(k => [k,field(k).value]));
  c.observations = new FormData(form).getAll("observations");
  c.documents = documentTypes();
  return c;
}
function render(r) {
  record = r;
  const o = r.output, route = routes[o["Recommended Routing"]];
  byId("empty").hidden = true; byId("result").hidden = false;
  byId("banner").dataset.tone = route[1];
  byId("route").textContent = route[0]; byId("routeEn").textContent = o["Recommended Routing"];
  byId("coverage").textContent = o["Initial Coverage Assessment"];
  byId("confidence").textContent = o["Confidence Level"];
  const fields = byId("fields"); fields.replaceChildren();
  for (const [key, th] of [["Claim Summary","สรุปเคส"],["Missing Information","ข้อมูลที่ต้องขอเพิ่ม"],["Risk Flags","สัญญาณความเสี่ยง"],["Reasoning","เหตุผลการส่งต่อ"]]) {
    const title = node("h4", th); title.append(node("small",key)); fields.append(title);
    const value = o[key];
    if (Array.isArray(value) && value.length) {
      const list = node("ul"); for (const item of value) list.append(node("li",labels[item] || item));
      fields.append(list);
    } else fields.append(node("p",Array.isArray(value) ? "ไม่พบจากข้อมูลที่ระบุ" : value));
  }
  const sources = {"rules":"ผลจากกฎกรมธรรม์", "rules + AI draft":"กฎกรมธรรม์ + ร่างจาก AI (" + (r.model || "") + ")",
    "rules fallback":"ใช้ผลจากกฎแทน เนื่องจาก AI ยังไม่ส่งร่างที่ใช้ได้"};
  byId("provenance").textContent = sources[r.mode] + " · กฎข้อ " + r.rule_ids.join(", ") + (r.notice ? " · " + r.notice : "");
}
async function evaluate(fromButton = false) {
  if (!docReady) return;
  const current = ++epoch;
  byId("submit").disabled = true; byId("status").textContent = "กำลังคัดกรอง…";
  byId("result").hidden = true;
  byId("empty").hidden = false;
  byId("empty").textContent = "กำลังคัดกรอง " + field("claim_id").value + "…";
  if (fromButton) byId("empty").closest("section").scrollIntoView({block:"nearest"});
  try {
    let response;
    try {
      response = await fetch("/api/triage",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({case:readCase(),provider:byId("provider").value})});
    } catch {
      throw new Error("ติดต่อโปรแกรมคัดกรองไม่ได้ เปิด app.py และใช้ URL จากหน้าต่าง PowerShell ที่กำลังทำงาน จากนั้นกดคัดกรองอีกครั้ง");
    }
    const r = await response.json().catch(()=>{throw new Error("โปรแกรมส่งผลตอบกลับที่อ่านไม่ได้ (HTTP " + response.status + ") กรุณาเปิด URL จาก app.py");});
    if (current !== epoch) return;
    if (!response.ok) throw new Error(r.error || "ไม่สามารถคัดกรองได้");
    render(r);
    byId("status").textContent = "คัดกรองแล้ว · " + r.claim_id;
  } catch (e) {
    if (current === epoch) clearResult(e.message);
  } finally {
    if (current === epoch) byId("submit").disabled = false;
  }
}
async function init() {
  const response = await fetch("/api/samples");
  if (!response.ok) throw new Error("โหลดเคสตัวอย่างไม่ได้");
  catalog = await response.json();
  for (const [i,s] of catalog.samples.entries()) byId("sample").add(new Option((i < 5 ? "เคส " + (i+1) : "เคสทดลองเพิ่ม") + " · " + s.title, i));
  for (const v of ["unknown",...catalog.policy.events]) field("event").add(new Option(labels[v],v));
  field("exclusion").add(new Option("ยังไม่มีข้อยกเว้นที่ยืนยัน",""));
  for (const v of catalog.policy.exclusions) field("exclusion").add(new Option(labels[v],v));
  byId("picker").onchange=importFiles;
  byId("closePhoto").onclick=()=>byId("photoDialog").close(); checks("obs",Object.keys(catalog.observations),"observations");
  for (const rule of Object.values(catalog.policy.rules)) byId("rules").append(node("li",rule));
  byId("sample").value = "2"; await loadCase(catalog.samples[2].case);
  byId("sample").onchange = async () => {
    if (!await loadCase(catalog.samples[Number(byId("sample").value)].case)) return;
    if (byId("provider").value === "rules") evaluate();
    else clearResult("เลือกเคสแล้ว กดคัดกรองเคลมเพื่อขอคำอธิบายจาก AI");
  };
  byId("new").onclick = () => { byId("sample").selectedIndex=-1; loadCase({event:"unknown",late_status:"unverified"}); field("claim_id").focus(); };
  form.oninput = () => { byId("tag").textContent = field("claim_id").value; clearResult("แก้ไขข้อมูลแล้ว กรุณาคัดกรองอีกครั้ง"); };
  form.addEventListener("invalid", e=>{
    const section=e.target.closest("details");
    if(section) section.open=true;
    const label=e.target.closest("label");
    clearResult("ตรวจช่อง " + (label?.firstChild?.textContent.trim() || e.target.name) + " · " + e.target.validationMessage);
  }, true);
  form.onsubmit = e => { e.preventDefault(); evaluate(true); };
  byId("download").onclick = () => {
    if (!record) return;
    const imported = (attachments.get(activeDocCase)||[]).map(({name,type})=>({name,type:type||null}));
    const file = new Blob([JSON.stringify({...record,imported_documents:imported},null,2)],{type:"application/json"});
    const a = node("a"); a.href = URL.createObjectURL(file);
    a.download = (record.claim_id.replace(/[^a-z0-9_.-]/gi,"_") || "case") + "-triage.json";
    a.click(); setTimeout(() => URL.revokeObjectURL(a.href),1000);
  };
  field("claim_id").addEventListener("change",()=>{
    const id=field("claim_id").value.trim();
    const sample=catalog.samples.find(s=>s.case.claim_id===id);
    restoreDocs(sample ? sample.case : {claim_id:id,documents:[]});
    clearResult("เปลี่ยนหมายเลขเคลมแล้ว ตรวจรายการเอกสารก่อนคัดกรอง");
  });
  byId("ask").onclick = ask;
  await evaluate();
}
let chatRequest=0;
async function ask(){
  const version=epoch, request=++chatRequest;
  if(!docReady || !form.reportValidity())return;
  const q=byId("chatQ").value.trim();
  if(!q){byId("chatQ").focus();return;}
  byId("reply").textContent="กำลังตรวจข้อมูลเคส…";
  try{
    const res=await fetch("/api/chat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({case:readCase(),question:q,local_ai:byId("chatAI").checked})});
    const r=await res.json();
    if(version===epoch && request===chatRequest) byId("reply").textContent=res.ok?r.source+" · "+r.answer:r.error;
  }catch{if(version===epoch && request===chatRequest)byId("reply").textContent="ติดต่อโปรแกรมในเครื่องไม่ได้";}
}
init().catch(e => { byId("status").textContent = e.message; });

