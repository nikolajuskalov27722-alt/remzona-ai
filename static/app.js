let currentMode = "single";

function vehicleData(){
  return {
    make: document.getElementById("make").value || null,
    model: document.getElementById("model").value.trim() || null,
    year: document.getElementById("year").value.trim() || null,
    vehicle_ref: document.getElementById("vehicleValue").value.trim() || null
  };
}
function setMode(mode){
  currentMode=mode;
  document.getElementById("singleMode").hidden=mode!=="single";
  document.getElementById("bulkMode").hidden=mode!=="bulk";
  document.getElementById("singleTab").classList.toggle("active",mode==="single");
  document.getElementById("bulkTab").classList.toggle("active",mode==="bulk");
  document.getElementById("results").innerHTML="";
}
async function identifyVehicle(){
  const value=document.getElementById("vehicleValue").value.trim();
  const kind=document.getElementById("vehicleKind").value;
  const out=document.getElementById("vehicleMessage");
  if(value.length<5){out.textContent="Введите VIN или номер FRAME (не менее 5 символов).";return;}
  out.textContent="Проверяем…";
  try{
    const res=await fetch("/api/vehicle/identify",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({kind,value})});
    const data=await res.json();out.textContent=data.message;
  }catch(e){out.textContent="Не удалось проверить. Можно заполнить марку, модель и год вручную.";}
}
async function runSearch(){
  const btn=document.getElementById("searchBtn"), out=document.getElementById("results");
  const query=document.getElementById("query").value.trim(), query_type=document.getElementById("kind").value;
  if(query.length<2){out.innerHTML='<div class="notice">Введите минимум два символа.</div>';return;}
  btn.disabled=true;btn.textContent="Ищем…";
  try{
    const res=await fetch("/api/search",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({query_type,query,...vehicleData()})});
    if(!res.ok)throw new Error("server");
    const data=await res.json();renderResults(data);
    loadHistory();
  }catch(e){out.innerHTML='<div class="notice">Не удалось выполнить поиск. Проверьте соединение и повторите.</div>';}
  finally{btn.disabled=false;btn.textContent="Найти запчасть";}
}
async function runBulkSearch(){
  const btn=document.getElementById("bulkBtn"), out=document.getElementById("results");
  const items=document.getElementById("bulkItems").value.split(/\n|,|;/).map(x=>x.trim()).filter(Boolean);
  if(!items.length){out.innerHTML='<div class="notice">Добавьте хотя бы одну деталь.</div>';return;}
  if(items.length>50){out.innerHTML='<div class="notice">Слишком много позиций: максимум 50 за один запрос.</div>';return;}
  btn.disabled=true;btn.textContent="Обрабатываем…";
  try{
    const res=await fetch("/api/bulk-search",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({query_type:document.getElementById("bulkKind").value,items,...vehicleData()})});
    if(!res.ok)throw new Error("server");
    renderResults(await res.json());loadHistory();
  }catch(e){out.innerHTML='<div class="notice">Не удалось обработать список. Попробуйте ещё раз.</div>';}
  finally{btn.disabled=false;btn.textContent="Подобрать список";}
}
function renderResults(data){
  const out=document.getElementById("results");out.innerHTML="";
  const note=document.createElement("div");note.className="notice";note.textContent=data.notice;out.appendChild(note);
  (data.results||[]).forEach((item,i)=>{
    const card=document.createElement("article");card.className="result";
    const h=document.createElement("h3");h.textContent=(i+1)+". "+item.name;card.appendChild(h);
    const meta=document.createElement("div");meta.className="meta";
    meta.textContent=`Запрос: ${item.searched_for} · Артикул: ${item.article} · Производитель: ${item.brand} · Цена: не предоставляется · Наличие: ${item.availability}`;
    card.appendChild(meta);
    const tag=document.createElement("span");tag.className="tag";tag.textContent=item.status+" · "+item.fitment;card.appendChild(tag);
    out.appendChild(card);
  });
}
async function loadHistory(){
  const el=document.getElementById("historyList");
  try{
    const res=await fetch("/api/history");const data=await res.json();
    if(!data.items.length){el.textContent="Пока нет запросов.";return;}
    el.innerHTML="";
    data.items.forEach(x=>{
      const d=document.createElement("div");d.className="history-item";
      d.textContent=`${new Date(x.created_at).toLocaleString("ru-RU")} · ${x.query_type.toUpperCase()} · ${x.query} · записей: ${x.result_count}`;
      el.appendChild(d);
    });
  }catch(e){el.textContent="История временно недоступна.";}
}
document.getElementById("bulkItems").addEventListener("input",()=>{
  const n=document.getElementById("bulkItems").value.split(/\n|,|;/).map(x=>x.trim()).filter(Boolean).length;
  document.getElementById("bulkCount").textContent=n;
  document.getElementById("bulkCount").style.color=n>50?"#ff8c8c":"";
});
loadHistory();
