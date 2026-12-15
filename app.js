async function runSearch(){
  const btn=document.getElementById('searchBtn');
  const query=document.getElementById('query').value.trim();
  const query_type=document.getElementById('kind').value;
  const make=document.getElementById('make').value;
  const out=document.getElementById('results');
  if(query.length<2){out.innerHTML='<div class="notice">Введите минимум два символа.</div>';return;}
  btn.disabled=true;btn.textContent='Ищем…';
  try{
    const res=await fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query_type,query,make:make||null})});
    if(!res.ok) throw new Error('Ошибка сервера');
    const data=await res.json();
    out.innerHTML='';
    const note=document.createElement('div');note.className='notice';note.textContent=data.notice;out.appendChild(note);
    data.results.forEach(item=>{
      const card=document.createElement('article');card.className='result';
      const h=document.createElement('h3');h.textContent=item.name;card.appendChild(h);
      const meta=document.createElement('div');meta.className='meta';
      meta.textContent=`Артикул: ${item.article} · Производитель: ${item.brand} · Цена: не предоставляется · Наличие: ${item.availability}`;
      card.appendChild(meta);
      const tag=document.createElement('span');tag.className='tag';tag.textContent=item.fitment;card.appendChild(tag);
      out.appendChild(card);
    });
    loadHistory();
  }catch(e){out.innerHTML='<div class="notice">Не удалось выполнить поиск. Проверьте соединение и повторите.</div>';}
  finally{btn.disabled=false;btn.textContent='Найти запчасти';}
}
async function loadHistory(){
  const el=document.getElementById('historyList');
  try{
    const data=await (await fetch('/api/history')).json();
    if(!data.items.length){el.textContent='Пока нет запросов.';return;}
    el.innerHTML='';
    data.items.forEach(x=>{
      const d=document.createElement('div');d.className='history-item';
      d.textContent=`${new Date(x.created_at).toLocaleString('ru-RU')} · ${x.query_type.toUpperCase()} · ${x.query} · результатов: ${x.result_count}`;
      el.appendChild(d);
    });
  }catch(e){el.textContent='История временно недоступна.';}
}
loadHistory();
