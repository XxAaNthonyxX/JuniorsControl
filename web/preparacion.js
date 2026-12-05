"use strict";
// Vista específica del área; el servidor filtra de nuevo y autoriza cada transición.
(() => {
 let selectedArea="";
 function card(r){
  const controls=r.cancel_pending?'<span class="badge amber">Cancelación pendiente · en pausa</span>':r.status!=="Entregado"?button("Marcar como entregado",()=>deliver(r),"primary"):'<span class="badge green">Entregado</span>';
  return `<article class="prep-card"><div><strong>${h(r.code)} · Detalle ${r.detail_no} · ${h(r.name)}</strong><small class="sub">${h(r.day)} · ${r.delivery_driver?"Motorizado "+h(r.delivery_driver):`Piso ${r.table_number?Number(r.table_number)>10?2:1:"?"} · Mesa ${h(r.table_number||"-")}`} · ${h(r.qty)} unidades</small></div><div class="prep-status">${badge(r.status)} ${badge(orderMode(r))} <span class="muted">${h(r.area)}</span></div><div class="muted">Enviado: ${h(r.sent_at||"-")}${r.started_at?" · Iniciado: "+h(r.started_at):""}${r.ready_at?" · Listo: "+h(r.ready_at):""} · Entregado: ${h(r.delivered_at||"-")}</div>${controls}</article>`;
 }
 async function deliver(r){
  await run("pedidos.prep",{id:r.order_id,product_id:r.product_id,detail_no:r.detail_no,revision:r.revision,step:"entregar"},"Producto marcado como entregado");
 }
 pages.preparacion=()=>{
  const isAdmin=S.user.role==="admin";
  const areas=S.preparation_areas||[];
  const area=isAdmin?(areas.includes(selectedArea)?selectedArea:""):S.user.area;
  const jobs=(S.preparation||[]).filter(r=>r.day===S.today&&(!isAdmin||!area||r.area===area));
  const active=jobs.filter(r=>r.status!=="Entregado");
  const filters=isAdmin?`<div class="prep-filters" role="group" aria-label="Área de preparación">${["",...areas].map(option=>
    `<button type="button" class="btn ${option===area?"primary":"secondary"}" aria-pressed="${option===area}" ${bind(()=>{
      selectedArea=option;
      render();
      document.querySelector('.prep-filters [aria-pressed="true"]')?.focus();
    })}>${h(option||"Todas")}</button>`).join("")}</div>`:"";
  return filters+`<div class="metrics"><div class="metric"><span>Detalles enviados</span><b class="value">${jobs.length}</b></div><div class="metric"><span>Por atender</span><b class="value">${active.length}</b></div></div>`+
    panel("Cola de " +(area||"todas las áreas"),
      `<div class="prep-grid">${jobs.length?jobs.map(card).join(""):`<div class="empty-state">${area?"No hay pedidos enviados a esta área.":"No hay pedidos enviados a preparación."}</div>`}</div>`);
 };
})();
