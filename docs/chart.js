document.querySelectorAll('.chartbox').forEach(box=>{
  const d=DATA[box.dataset.chart],group=box.previousElementSibling,buttons=[...group.querySelectorAll('button')],out=box.querySelector('.chart')
  function show(button){
    buttons.forEach(b=>b.setAttribute('aria-pressed',String(button===b)))
    const g=d.groups[buttons.indexOf(button)]
    out.innerHTML=d.metrics.map((m,i)=>'<div><b>'+m.title+'</b>'+g.rows.map(r=>
      '<div class="row"><span>'+r.label+'</span><strong>'+r.v[i].toLocaleString('en-US',{minimumFractionDigits:m.dp,maximumFractionDigits:m.dp})+m.unit+'</strong></div>'+
      '<div class="track"><i style="width:'+Math.min(100,100*r.v[i]/g.scale[i])+'%"></i></div>').join('')+'</div>').join('')
  }
  buttons.forEach(b=>b.onclick=()=>show(b))
  show(buttons[0])
})
