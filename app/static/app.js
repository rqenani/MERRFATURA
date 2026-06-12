const $ = (id) => document.getElementById(id);
const TOKEN_KEY = 'qenani_fiscalhub_token_v6';
let token = localStorage.getItem(TOKEN_KEY) || '';
let profiles = [];
let selectedProfileId = localStorage.getItem('qenani_selected_profile_v6') || '';
let defaults = {};
let invoiceDirection = 'SALES';

const els = {
  loginScreen: $('loginScreen'), appShell: $('appShell'), companySwitch: $('companySwitch'), output: $('output'), links: $('resultLinks'), summary: $('resultSummary')
};

function esc(v){return String(v ?? '').replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));}
function fmt(n){ if(n===null||n===undefined||n==='') return '0'; const x=Number(n); return Number.isFinite(x)?x.toLocaleString('sq-AL',{maximumFractionDigits:2}):String(n); }
function money(n){ return `${fmt(n)} ALL`; }
function getHeaders(){ return token ? {Authorization:`Bearer ${token}`} : {}; }
async function readResponse(res){ const text=await res.text(); try{return text?JSON.parse(text):{};}catch(e){ const isHtml=/<!doctype|<html|Application failed|upstream|timeout/i.test(text); return {detail:isHtml?'Serveri ktheu HTML/timeout, jo JSON. Importi background XML-first është mënyra e sigurt; kontrollo kutinë e rezultatit.':'Përgjigje jo JSON', status:res.status, preview:text.slice(0,1200)} } }
async function api(url,opt={}){ const headers={...(opt.headers||{}),...getHeaders()}; const res=await fetch(url,{...opt,headers}); const data=await readResponse(res); if(res.status===401){logoutLocal(); showLogin(data.detail||'Duhet login.'); throw data;} if(!res.ok) throw data; return data; }
async function postForm(url, form){ return api(url,{method:'POST', body:form}); }
function toast(msg,type='ok'){ const d=document.createElement('div'); d.className=`toast ${type}`; d.textContent=msg; document.body.appendChild(d); setTimeout(()=>d.remove(),3300); }
function show(obj){ els.output.textContent = typeof obj === 'string' ? obj : JSON.stringify(obj,null,2); renderDownloads(obj); }
function selectedProfile(){ return profiles.find(p=>String(p.id)===String(selectedProfileId)) || null; }
function logoutLocal(){ token=''; localStorage.removeItem(TOKEN_KEY); }
function setToken(t){ token=t||''; if(token)localStorage.setItem(TOKEN_KEY,token); else localStorage.removeItem(TOKEN_KEY); }

function showLogin(msg=''){
  els.loginScreen.classList.remove('hidden'); els.appShell.classList.add('hidden');
  $('loginError').textContent = msg || '';
}
function showApp(user){
  els.loginScreen.classList.add('hidden'); els.appShell.classList.remove('hidden');
  if(user) $('currentUser').textContent = user.display_name || user.username || 'user';
}

function setView(viewId, navBtn){
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('active-view'));
  document.querySelectorAll('.nav').forEach(n=>n.classList.remove('active'));
  $(viewId)?.classList.add('active-view');
  if(navBtn) navBtn.classList.add('active');
  const titles = {
    dashboardView:['Pult','Pamje e shpejtë mbi ndërmarrjen aktive dhe raportet fiskale.'],
    invoicesView:[invoiceDirection==='SALES'?'Shitje / Invoices':'Blerje / Bills','Faturat e ruajtura nga importet XML/SelfCare.'],
    importsView:['Gjenero raport','SelfCare XML-first, XML/ZIP dhe parsing në background pa timeout.'],
    reportsView:['Shkarkimet','Excel kontabël, XML ZIP dhe rezultati i fundit.'],
    companiesView:['Ndërmarrjet','Multi-ndërmarrje me një certifikatë për çdo profil.'],
    certificateView:['Certifikata','Administrim i certifikatës për ndërmarrjen aktive.'],
    usersView:['User-at','Çdo user ka profile dhe ndërmarrje të izoluara.']
  }[viewId] || ['Fiscal Hub',''];
  $('pageTitle').textContent = titles[0]; $('pageSubtitle').textContent = titles[1];
  if(viewId==='invoicesView') loadInvoices().catch(e=>show(e));
  if(viewId==='dashboardView') loadDashboard().catch(e=>show(e));
}

document.querySelectorAll('.nav').forEach(btn=>btn.addEventListener('click',()=>{
  invoiceDirection = btn.dataset.direction || invoiceDirection;
  if(btn.dataset.direction){ $('invoiceTitle').textContent = invoiceDirection==='SALES'?'Shitje / Invoices':'Blerje / Bills'; $('invoiceKicker').textContent = invoiceDirection==='SALES'?'Invoices':'Bills'; }
  setView(btn.dataset.view, btn);
}));
document.querySelectorAll('[data-goto]').forEach(btn=>btn.addEventListener('click',()=>setView(btn.dataset.goto, document.querySelector(`.nav[data-view="${btn.dataset.goto}"]`))));

async function loadDefaults(){ defaults = await api('/api/defaults'); applyEnvDefaults(); }
function applyEnvDefaults(){ const env=$('environment')?.value || 'prod'; const d=defaults[env]||{}; if($('wsdl_url')) $('wsdl_url').value=d.wsdl_url||''; if($('service_url')) $('service_url').value=d.service_url||''; }
$('environment')?.addEventListener('change', applyEnvDefaults);

function renderProfiles(){
  if(!profiles.length){ els.companySwitch.innerHTML='<option value="">Nuk ka ndërmarrje</option>'; selectedProfileId=''; localStorage.removeItem('qenani_selected_profile_v6'); }
  else{
    if(!profiles.some(p=>String(p.id)===String(selectedProfileId))) selectedProfileId=String(profiles[0].id);
    els.companySwitch.innerHTML = profiles.map(p=>`<option value="${p.id}">${esc(p.company_name)} · ${esc(p.nipt)}</option>`).join('');
    els.companySwitch.value = selectedProfileId;
    localStorage.setItem('qenani_selected_profile_v6', selectedProfileId);
  }
  renderCompanyInfo();
  renderCompanyCards();
}
function renderCompanyInfo(){
  const p=selectedProfile();
  $('heroCompany').textContent = p ? p.company_name : 'Shto ose zgjidh një ndërmarrje';
  $('heroMeta').textContent = p ? `${p.nipt} · ${String(p.environment||'').toUpperCase()} · ${p.has_saved_password?'certifikatë me password të ruajtur':'certifikatë kërkon password'}` : '1 ndërmarrje = 1 profil + 1 certifikatë + raporte të veta.';
  $('certStatus').textContent = p ? (p.has_saved_password?'Certifikata është aktive me password të ruajtur':'Certifikata është aktive, por kërkon password') : 'Asnjë ndërmarrje aktive';
  $('activeCertName').textContent = p ? (p.certificate_filename || 'Certifikatë e ruajtur') : 'Zgjidh ndërmarrje nga switch-i.';
}
function renderCompanyCards(){
  const box=$('companiesList');
  if(!box) return;
  if(!profiles.length){ box.innerHTML='<span class="muted">Nuk ka profile.</span>'; return; }
  box.innerHTML = profiles.map(p=>`<div class="company-card ${String(p.id)===String(selectedProfileId)?'active':''}"><div><b>${esc(p.company_name)}</b><small>${esc(p.nipt)} · ${esc(String(p.environment||'').toUpperCase())}</small></div><button class="btn light" data-select-company="${p.id}">Zgjidh</button></div>`).join('');
  box.querySelectorAll('[data-select-company]').forEach(b=>b.addEventListener('click',()=>{ selectedProfileId=String(b.dataset.selectCompany); localStorage.setItem('qenani_selected_profile_v6',selectedProfileId); renderProfiles(); loadDashboard().catch(show); }));
}
async function loadProfiles(){ profiles = await api('/api/profiles'); renderProfiles(); }

async function loadDashboard(){
  const p=selectedProfile();
  const data = await api(`/api/dashboard${p?`?profile_id=${p.id}`:''}`);
  $('mProfiles').textContent = fmt(data.profiles);
  $('mSalesCount').textContent = fmt(data.sales_count);
  $('mSalesTotal').textContent = money(data.sales_total);
  $('mPurchaseCount').textContent = fmt(data.purchase_count);
  $('mPurchaseTotal').textContent = money(data.purchase_total);
  $('mCurrency').textContent = fmt(data.currency_count);
  $('mService').textContent = fmt(data.service_count);
  $('mCorrective').textContent = fmt(data.corrective_count);
  // V6.2: nuk e mbushim më UI-në me historik importesh. Dashboard-i mbetet i pastër për raportet.
}
function importItem(r){ return `<div class="list-item"><div><b>${esc(r.direction)} · ${esc(r.source)}</b><small>${esc(r.company_name||'')} · ${esc(r.date_from||'')} - ${esc(r.date_to||'')} · ${esc(r.message||'')}</small></div><span class="badge ${r.status==='error'?'red':'blue'}">${esc(r.status)} · ${fmt(r.rows_count)}</span></div>`; }
async function loadImports(){ return; }

function invoiceTableHeaders(){
  return ['Data','Nr','Palë','NIPT','Totali ALL','Monedha','Periudha','FIC','Status'];
}
function invoiceRow(r){
  const status = r.is_corrective ? '<span class="badge red">Korrigjuese</span>' : (r.has_service_period?'<span class="badge amber">Periudhë</span>':'<span class="badge">OK</span>');
  const cur = r.has_currency ? `<span class="badge blue">${esc(r.currency)} @ ${fmt(r.exchange_rate)}</span>` : '<span class="muted">ALL</span>';
  const period = r.has_service_period ? `${esc(r.service_start)} → ${esc(r.service_end)}` : '<span class="muted">—</span>';
  return `<tr data-invoice-id="${r.id}"><td>${esc(r.invoice_date||'')}</td><td><b>${esc(r.invoice_no||'')}</b></td><td>${esc(r.party_name||'')}</td><td>${esc(r.party_nipt||'')}</td><td class="amount">${fmt(r.total_all)}</td><td>${cur}</td><td>${period}</td><td>${esc(r.fic||'')}</td><td>${status}</td></tr>`;
}
async function loadInvoices(){
  const p=selectedProfile();
  const q=encodeURIComponent($('invoiceSearch').value||'');
  const url = `/api/invoices?direction=${invoiceDirection}&limit=300${p?`&profile_id=${p.id}`:''}${q?`&q=${q}`:''}`;
  const data=await api(url);
  $('invoiceTitle').textContent = invoiceDirection==='SALES'?'Shitje / Invoices':'Blerje / Bills';
  $('invoiceKicker').textContent = invoiceDirection==='SALES'?'Invoices':'Bills';
  const table=$('invoiceTable');
  table.querySelector('thead').innerHTML = `<tr>${invoiceTableHeaders().map(h=>`<th>${h}</th>`).join('')}</tr>`;
  table.querySelector('tbody').innerHTML = (data.rows||[]).length ? data.rows.map(invoiceRow).join('') : `<tr><td colspan="9" class="muted">Nuk ka ende fatura të ruajtura. Bëj import nga SelfCare/XML.</td></tr>`;
  table.querySelectorAll('[data-invoice-id]').forEach(tr=>tr.addEventListener('click',()=>openInvoice(tr.dataset.invoiceId)));
}
async function openInvoice(id){
  const data=await api(`/api/invoices/${id}`); const r=data.invoice;
  $('drawerBody').innerHTML = `<div class="invoice-view"><p class="kicker">${r.direction==='SALES'?'Invoice':'Bill'}</p><h2>${esc(r.invoice_no||'Faturë')}</h2><div class="invoice-total">${fmt(r.total_all)} ALL</div><div class="invoice-box"><div class="invoice-meta"><div><span>Datë fature</span>${esc(r.invoice_date||'')}</div><div><span>Monedha</span>${esc(r.currency||'ALL')} @ ${fmt(r.exchange_rate)}</div><div><span>Shitësi</span>${esc(r.seller_name)}<br><small>${esc(r.seller_nipt)}</small></div><div><span>Blerësi</span>${esc(r.buyer_name)}<br><small>${esc(r.buyer_nipt)}</small></div><div><span>Periudha shërbimit</span>${r.has_service_period?`${esc(r.service_start)} - ${esc(r.service_end)}`:'—'}</div><div><span>FIC</span>${esc(r.fic||'')}</div></div></div><details><summary>Raw fields</summary><pre class="raw-json">${esc(JSON.stringify(r.raw||{},null,2))}</pre></details></div>`;
  $('drawer').classList.remove('hidden');
}
$('closeDrawer').onclick=()=>$('drawer').classList.add('hidden');
$('drawer').addEventListener('click',e=>{ if(e.target.id==='drawer') $('drawer').classList.add('hidden'); });

function flattenResults(obj){
  const out=[];
  function walk(o){ if(!o||typeof o!=='object') return; if(o.exports) out.push(o); if(Array.isArray(o.results)) o.results.forEach(walk); if(o.partial_result) walk(o.partial_result); if(o.result) walk(o.result); }
  walk(obj); return out;
}
function renderDownloads(data){
  const items=flattenResults(data); const links=[]; let rows=0, itemsCount=0;
  items.forEach(x=>{ rows += Number(x.rows||x.invoice_count||0); itemsCount += Number(x.item_rows||0); const ex=x.exports||{}; Object.entries(ex).forEach(([k,v])=>{ if(v) links.push(`<a class="download" href="/api/export?path=${encodeURIComponent(v)}&token=${encodeURIComponent(token)}" target="_blank">${esc(k)}</a>`); }); if(x.raw_xml_zip) links.push(`<a class="download" href="/api/export?path=${encodeURIComponent(x.raw_xml_zip)}&token=${encodeURIComponent(token)}" target="_blank">raw_xml_zip</a>`); if(x.detail_xml_zip) links.push(`<a class="download" href="/api/export?path=${encodeURIComponent(x.detail_xml_zip)}&token=${encodeURIComponent(token)}" target="_blank">detail_xml_zip</a>`); });
  els.links.innerHTML = links.length ? links.join('') : '<span class="muted">Nuk ka file për shkarkim.</span>';
  els.summary.innerHTML = items.length ? `<div class="chip"><span>Fatura</span><b>${fmt(rows)}</b></div><div class="chip"><span>Artikuj</span><b>${fmt(itemsCount)}</b></div><div class="chip"><span>File</span><b>${links.length}</b></div>` : '';
}
async function pollJob(jobId){
  for(let i=0;i<720;i++){
    await new Promise(r=>setTimeout(r,i<10?1500:3000));
    const job=await api(`/api/jobs/${jobId}`);
    show(job);
    if(job.status==='done') return job.result;
    if(job.status==='error') throw job;
  }
  throw {detail:'Job po zgjat shumë. Lëre të përfundojë në background dhe provo rifreskim më vonë.'};
}
async function downloadSelected(forceDetails=false){
  const p=selectedProfile(); if(!p){toast('Zgjidh ose shto një ndërmarrje.','err'); return;}
  const f=new FormData();
  f.append('password',$('certPassword').value||''); f.append('date_from',$('dateFrom').value); f.append('date_to',$('dateTo').value); f.append('direction',$('direction').value);
  f.append('dry_run',$('dryRun').checked?'true':'false'); f.append('fetch_details',(forceDetails||$('modeDetails').checked)?'true':'false'); f.append('max_details',$('maxDetails').value||'0'); f.append('max_pages',$('maxPages').value||'0');
  try{ toast('Raporti nisi në background.'); const job=await postForm(`/api/profiles/${p.id}/download-invoices-job`,f); show(job); const res=await pollJob(job.job_id); show(res); await loadDashboard(); setView('reportsView', document.querySelector('.nav[data-view="reportsView"]')); }
  catch(e){ show(e); toast(e.detail||'Gabim gjatë importit.','err'); }
}

function setDefaultDates(){ const t=new Date(); const first=new Date(t.getFullYear(),t.getMonth(),1); $('dateFrom').value=first.toISOString().slice(0,10); $('dateTo').value=t.toISOString().slice(0,10); }

$('loginForm').addEventListener('submit',async e=>{ e.preventDefault(); try{ const res=await fetch('/api/auth/login',{method:'POST',body:new FormData(e.currentTarget)}); const data=await readResponse(res); if(!res.ok) throw data; setToken(data.token); showApp(data.user); await bootAuthed(); toast('Mirë se erdhe.'); }catch(err){ $('loginError').textContent=err.detail||JSON.stringify(err,null,2); } });
$('logoutBtn').onclick=async()=>{ try{await api('/api/auth/logout',{method:'POST'});}catch(e){} logoutLocal(); showLogin('Dole nga programi.'); };
els.companySwitch.onchange=async()=>{ selectedProfileId=els.companySwitch.value; localStorage.setItem('qenani_selected_profile_v6',selectedProfileId); renderProfiles(); await loadDashboard(); };
$('refreshDashboardBtn').onclick=()=>loadDashboard().catch(show);
$('refreshBtn').onclick=()=>loadProfiles().then(loadDashboard).catch(show);
$('healthBtn').onclick=async()=>{try{show(await api('/api/health')); toast('Serveri OK.');}catch(e){show(e);toast('Server gabim.','err')}};
$('loadInvoicesBtn').onclick=()=>loadInvoices().catch(show);
$('invoiceSearch').addEventListener('keydown',e=>{ if(e.key==='Enter') loadInvoices().catch(show); });
$('downloadForm').addEventListener('submit',e=>{ e.preventDefault(); downloadSelected(false); });
$('downloadWithItemsBtn').onclick=()=>downloadSelected(true);
$('clearResultBtn').onclick=()=>{ els.output.textContent='Gati.'; els.links.innerHTML='<span class="muted">Nuk ka ende file për shkarkim.</span>'; els.summary.innerHTML=''; };
if($('loadImportsBtn')) $('loadImportsBtn').onclick=()=>loadImports().catch(show);
$('testCertBtn').onclick=()=>testCert().catch(show); $('testCertBtn2').onclick=()=>testCert().catch(show);
async function testCert(){ const p=selectedProfile(); if(!p){toast('Zgjidh ndërmarrje.','err');return;} const f=new FormData(); f.append('password',$('certPassword')?.value||''); const res=await postForm(`/api/profiles/${p.id}/test-cert`,f); show(res); toast('Testi përfundoi.'); }
$('profileForm').addEventListener('submit',async e=>{ e.preventDefault(); try{ const res=await postForm('/api/profiles',new FormData(e.currentTarget)); show(res); toast('Ndërmarrja u ruajt.'); e.currentTarget.reset(); $('environment').value='prod'; applyEnvDefaults(); selectedProfileId=String(res.id||''); await loadProfiles(); await loadDashboard(); }catch(err){show(err); toast(err.detail||'Nuk u ruajt.','err');} });
$('deleteCompanyBtn').onclick=async()=>{ const p=selectedProfile(); if(!p){toast('Nuk ka profil aktiv.','err');return;} if(!confirm(`Ta fshij profilin ${p.company_name}?`)) return; try{show(await api(`/api/profiles/${p.id}`,{method:'DELETE'})); selectedProfileId=''; await loadProfiles(); await loadDashboard(); toast('Profili u fshi.');}catch(e){show(e);toast('Nuk u fshi.','err')}};
$('parseXmlForm').addEventListener('submit',async e=>{ e.preventDefault(); const p=selectedProfile(); const f=new FormData(e.currentTarget); if(p) f.append('profile_id',p.id); try{toast('Duke parse-uar XML/ZIP.'); const res=await postForm('/api/parse-xml',f); show(res); await loadDashboard(); setView('reportsView', document.querySelector('.nav[data-view="reportsView"]')); toast('Raporti nga XML u krijua.');}catch(err){show(err);toast(err.detail||'XML gabim.','err');} });
$('loadUsersBtn').onclick=loadUsers;
async function loadUsers(){ const data=await api('/api/users'); $('usersList').innerHTML=(data||[]).map(u=>`<div class="list-item"><div><b>${esc(u.display_name||u.username)}</b><small>${esc(u.username)} · ${esc(u.role)} · ${u.last_login_at||'pa hyrje'}</small></div><span class="badge">${u.is_active?'Aktiv':'Off'}</span></div>`).join('') || '<span class="muted">Nuk ka user.</span>'; }
$('userForm').addEventListener('submit',async e=>{ e.preventDefault(); try{show(await postForm('/api/users',new FormData(e.currentTarget))); toast('User u ruajt.'); e.currentTarget.reset(); await loadUsers();}catch(err){show(err);toast('Nuk u ruajt user.','err');} });
document.querySelectorAll('input[name="workMode"]').forEach(el=>el.addEventListener('change',()=>{document.querySelectorAll('.pill').forEach(p=>p.classList.remove('selected')); el.closest('.pill')?.classList.add('selected');}));

async function bootAuthed(){ setDefaultDates(); await loadDefaults(); await loadProfiles(); await loadDashboard(); }
async function boot(){
  if(!token){ showLogin(); return; }
  try{ const me=await api('/api/auth/me'); showApp(me.user); await bootAuthed(); }
  catch(e){ showLogin(e.detail||'Seanca ka skaduar.'); }
}
boot();
