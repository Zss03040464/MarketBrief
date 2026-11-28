const $=id=>document.getElementById(id);
const key='marketbrief-editor-v2',oldKey='marketbrief-editor-v1';
const ids=['title','body','source','facts','quotes','language'];
const tabs=['discovery','sectors','disclosures','events','calendar','editor','health'];
function show(k,update=true){
  if(!tabs.includes(k))k='discovery';
  document.querySelectorAll('main section').forEach(s=>s.hidden=s.id!=='panel-'+k);
  document.querySelectorAll('[data-tab]').forEach(b=>{
    b.classList.toggle('active',b.dataset.tab===k);b.setAttribute('aria-selected',String(b.dataset.tab===k));
  });
  if(update&&location.hash!=='#'+k)history.replaceState(null,'','#'+k);
}
document.querySelectorAll('[data-tab]').forEach(b=>b.addEventListener('click',()=>show(b.dataset.tab)));
show(location.hash.slice(1),false);
window.addEventListener('hashchange',()=>show(location.hash.slice(1),false));

let exactSymbol='',exactEvent=new URLSearchParams(location.search).get('event')||'';
function filterEvents(){
  const q=$('event-search').value.trim().toLowerCase(), min=Number($('event-min').value);
  const cards=Array.from(document.querySelectorAll('.event-card'));
  cards.sort((a,b)=>$('event-sort').value==='time'?Number(b.dataset.ts)-Number(a.dataset.ts):Number(b.dataset.score)-Number(a.dataset.score)||Number(b.dataset.ts)-Number(a.dataset.ts));
  let count=0;
  cards.forEach(c=>{
    const match=Number(c.dataset.score)>=min&&(!exactEvent||c.dataset.id===exactEvent)&&(exactSymbol?c.dataset.symbols.split(' ').includes(exactSymbol):!q||(c.textContent+' '+c.dataset.symbols+' '+c.dataset.topic).toLowerCase().includes(q));
    c.hidden=!match;if(match)count++;$('event-list').append(c);
  });
  $('event-count').textContent='符合条件 '+count+' / '+cards.length+' 条'+(exactSymbol?' · 精确标的 '+exactSymbol:'')+(exactEvent?' · 指定事件':'')+(count?'':' · 暂无匹配，可清除筛选');
}
$('event-search').addEventListener('input',()=>{exactSymbol='';exactEvent='';filterEvents();});
$('event-min').addEventListener('change',filterEvents);$('event-sort').addEventListener('change',filterEvents);
$('event-clear').onclick=()=>{exactSymbol='';exactEvent='';$('event-search').value='';$('event-min').value='0';filterEvents();};
document.querySelectorAll('.symbol-find').forEach(b=>b.onclick=()=>{
  exactEvent='';exactSymbol=b.dataset.symbol;$('event-search').value=exactSymbol;$('event-min').value='0';filterEvents();show('events');
});
filterEvents();
let disclosureLimit=30;
function filterDisclosures(){
  const q=$('disclosure-search').value.trim().toLowerCase(), kind=$('disclosure-kind').value, watch=$('disclosure-watch').checked;
  let total=0,visible=0;
  document.querySelectorAll('.disclosure-card').forEach(c=>{
    const match=(!q||c.dataset.search.includes(q))&&(!kind||c.dataset.kind===kind)&&(!watch||c.dataset.watch==='1');
    if(match)total++;
    c.hidden=!match||total>disclosureLimit;
    if(!c.hidden)visible++;
  });
  $('disclosure-count').textContent='显示 '+visible+' / '+total+' 条'+(total?'':' · 暂无匹配');
  $('disclosure-more').hidden=total<=visible;
}
['disclosure-search','disclosure-kind','disclosure-watch'].forEach(id=>$(id).addEventListener('input',()=>{disclosureLimit=30;filterDisclosures();}));
$('disclosure-more').onclick=()=>{disclosureLimit+=30;filterDisclosures();};filterDisclosures();

const empty=()=>({title:'',body:'',source:'',facts:false,quotes:false,language:false});
let state={active:'',drafts:{}};
function validDraft(d){return d&&typeof d==='object'&&typeof d.title==='string';}
try{
  const raw=localStorage.getItem(key);
  if(raw){
    const parsed=JSON.parse(raw);
    if(parsed&&parsed.drafts&&typeof parsed.drafts==='object')state=parsed;
  }else{
    const old=JSON.parse(localStorage.getItem(oldKey)||'null');
    if(validDraft(old)&&(old.title||old.body||old.source)){state={active:'legacy',drafts:{legacy:{...empty(),...old,updated:new Date().toISOString()}}};}
  }
}catch(e){}
function newId(){return globalThis.crypto?.randomUUID?.()||('manual-'+Date.now()+'-'+Math.random().toString(36).slice(2));}
function data(){return Object.fromEntries(ids.map(k=>[k,$(k).type==='checkbox'?$(k).checked:$(k).value]));}
function restore(d){ids.forEach(k=>{if($(k).type==='checkbox')$(k).checked=Boolean(d[k]);else $(k).value=d[k]||'';});}
function renderDrafts(){
  const select=$('draft-select');select.replaceChildren();
  const list=Object.entries(state.drafts).filter(([,d])=>validDraft(d)).sort((a,b)=>(b[1].updated||'').localeCompare(a[1].updated||''));
  if(!list.length){const option=new Option('暂无已保存草稿','');select.add(option);}
  list.forEach(([id,d])=>select.add(new Option((d.facts&&d.quotes&&d.language?'已核对 · ':'待核对 · ')+(d.title||'未命名草稿').slice(0,70),id)));
  select.value=state.active||'';
  $('draft-count').textContent=list.length+' 份草稿 · '+list.filter(([,d])=>d.facts&&d.quotes&&d.language).length+' 份完成自查';
}
function persist(message='草稿已保存在此浏览器'){
  try{localStorage.setItem(key,JSON.stringify(state));$('status').textContent=message;}
  catch(e){$('status').textContent='本地保存不可用，请导出备份';}
  renderDrafts();
}
function save(){
  const d=data();if(!state.active)state.active=newId();
  state.drafts[state.active]={...state.drafts[state.active],...d,updated:new Date().toISOString()};
  persist();
}
function openDraft(id){state.active=id;restore(state.drafts[id]||empty());persist('已打开草稿');}
if(state.active&&validDraft(state.drafts[state.active]))restore(state.drafts[state.active]);else restore(empty());
renderDrafts();
ids.forEach(k=>$(k).addEventListener('input',save));
$('save').onclick=save;
$('draft-select').onchange=()=>{if($('draft-select').value)openDraft($('draft-select').value);};
$('draft-new').onclick=()=>{state.active='';restore(empty());renderDrafts();$('status').textContent='新草稿，开始输入后自动保存';};
$('reset').onclick=()=>{
  if(!state.active||!confirm('删除当前草稿？其他草稿不会受到影响。'))return;
  delete state.drafts[state.active];state.active='';restore(empty());persist('已删除当前草稿');
};
$('export').onclick=()=>{
  const d=data(),nl=String.fromCharCode(10);
  const text=['# '+(d.title||'未命名草稿'),'',d.body,'','## 来源与核验',d.source,'','## 人工核对清单',...['facts','quotes','language'].map((k,i)=>'- ['+(d[k]?'x':' ')+'] '+['核对事实','核对行情','核对措辞'][i])].join(nl);
  const url=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download='marketbrief-draft.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
document.querySelectorAll('.event-pick').forEach(b=>b.onclick=()=>{
  const id='event-'+b.dataset.eventId;
  if(validDraft(state.drafts[id])){openDraft(id);show('editor');return;}
  const card=b.closest('article'),nl=String.fromCharCode(10);
  const evidence=Array.from(card.querySelectorAll('.source-evidence li')).map(x=>x.textContent+' '+(x.querySelector('a')?.href||''));
  const market=card.querySelector('.market-evidence')?.innerText||'';
  state.active=id;
  restore({...empty(),title:b.dataset.eventTitle,body:b.dataset.eventSummary,source:[...evidence,'',market,'',b.dataset.eventChecks||''].join(nl)});
  save();show('editor');
});
