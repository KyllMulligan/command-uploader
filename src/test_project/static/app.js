document.getElementById('send').addEventListener('click', async function(){
  const token = document.getElementById('token').value;
  const filename = document.getElementById('filename').value;
  const content = document.getElementById('content').value;
  const out = document.getElementById('out');
  out.textContent = 'Sending...';
  try{
    const res = await fetch('/', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({action:'enqueue_command', token, filename, content})
      });
    const j = await res.json();
    out.textContent = JSON.stringify(j, null, 2);
  }catch(e){
    out.textContent = 'Error: '+e;
  }
});

// set static background labels for Token, Filename, Content
(function setStaticBackgroundLabels(){
  try{
    const tb = document.getElementById('tokenBackground'); if(tb) tb.textContent = 'Token';
    const fb = document.getElementById('filenameBackground'); if(fb) fb.textContent = 'Filename';
    const cb = document.getElementById('contentBackground'); if(cb) cb.textContent = 'Content';
  }catch(e){}
})();

async function fetchStatus(){
  try{
    const res = await fetch('/status');
    const j = await res.json();
    if(!j.ok){
      document.getElementById('status').textContent = JSON.stringify(j);
      return;
    }

    // build commands list with load buttons
    const cl = document.getElementById('commandsList');
    cl.innerHTML = '';
    if(j.commands && j.commands.length){
      for(const c of j.commands){
        const row = document.createElement('div');
        row.style.display = 'flex';
        row.style.justifyContent = 'space-between';
        row.style.alignItems = 'center';
        row.style.padding = '4px 0';
        const title = document.createElement('div');
        title.textContent = (c.processed? '✓ ' : '  ') + c.filename;
        title.style.flex = '1';
        const btn = document.createElement('button');
        btn.textContent = 'Load';
        btn.style.marginLeft = '8px';
        btn.addEventListener('click', ()=> loadCommand(c.filename));
        row.appendChild(title);
        row.appendChild(btn);
        cl.appendChild(row);
      }
    } else {
      cl.textContent = '(none)';
    }

    // update queue metric
    try{
      const qm = document.getElementById('queueMetric');
      if(qm){
        qm.textContent = 'Queue: ' + (j.queue_size || 0);
        // color hint
        if((j.queue_size||0) > 10) qm.className = 'badge bg-danger text-light';
        else if((j.queue_size||0) > 0) qm.className = 'badge bg-warning text-dark';
        else qm.className = 'badge bg-success text-dark';
      }
    }catch(e){ }

    // show recent logs
    const s = document.getElementById('status');
    let html = '';
    if(j.log && j.log.length){
      for(const L of j.log) html += L + '\n';
    } else html += '(no log)\n';
    s.textContent = html;
  }catch(e){
    const s = document.getElementById('status');
    s.textContent = 'status error: '+e;
  }
}

async function loadCommand(filename){
  const token = document.getElementById('token').value;
  try{
    const res = await fetch('/', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({action:'read_file', token, path: 'commands/' + filename})
    });
    const j = await res.json();
    if(j.ok && j.content !== undefined){
      document.getElementById('filename').value = filename;
      document.getElementById('content').value = j.content;
      document.getElementById('out').textContent = 'Loaded ' + filename;
    } else {
      document.getElementById('out').textContent = JSON.stringify(j);
    }
  }catch(e){
    document.getElementById('out').textContent = 'Error: '+e;
  }
}

// initial fetch + polling
fetchStatus();
setInterval(fetchStatus, 3000);

document.getElementById('archiveBtn').addEventListener('click', async function(){
  const token = document.getElementById('token').value;
  const out = document.getElementById('out');
  out.textContent = 'Archiving...';
  try{
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action:'archive_commands', token})});
    const j = await res.json();
    out.textContent = JSON.stringify(j, null, 2);
    fetchStatus();
  }catch(e){ out.textContent = 'Error: '+e }
});

document.getElementById('rotateSecBtn').addEventListener('click', async function(){
  const token = document.getElementById('token').value;
  const out = document.getElementById('out');
  out.textContent = 'Rotating security log...';
  try{
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action:'rotate_security_log', token})});
    const j = await res.json();
    out.textContent = JSON.stringify(j, null, 2);
  }catch(e){ out.textContent = 'Error: '+e }
});

document.getElementById('refInfoBtn').addEventListener('click', async function(){
  const token = document.getElementById('token').value;
  const out = document.getElementById('out');
  out.textContent = 'Fetching reference info...';
  try{
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action:'get_reference_info', token})});
    const j = await res.json();
    if(j.ok){
      let txt = 'Archive members:\n' + (j.members||[]).slice(0,200).join('\n') + '\n\nPreviews:\n';
      for(const k of Object.keys(j.previews||{})){
        txt += '--- ' + k + ' ---\n' + j.previews[k].slice(0,2000) + '\n\n';
      }
      out.textContent = txt;
    } else {
      out.textContent = JSON.stringify(j, null, 2);
    }
  }catch(e){ out.textContent = 'Error: '+e }
});

document.getElementById('shutdownBtn').addEventListener('click', async function(){
  if(!confirm('Shut down the server now? This will stop serving the UI.')) return;
  const token = document.getElementById('token').value;
  const out = document.getElementById('out');
  out.textContent = 'Sending shutdown...';
  try{
    const res = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action:'shutdown', token})});
    const j = await res.json();
    out.textContent = JSON.stringify(j, null, 2);
  }catch(e){ out.textContent = 'Error: '+e }
});

// Queue modal logic
const queueModalEl = document.getElementById('queueModal');
const queueModal = new bootstrap.Modal(queueModalEl);
document.getElementById('queueDrop').addEventListener('click', async function(){
  await populateQueueModal();
  queueModal.show();
});

async function populateQueueModal(){
  const out = document.getElementById('out');
  try{
    const [qres, sres] = await Promise.all([
      fetch('/queue').then(r=>r.json()).catch(()=>({ok:false,queue:[]})),
      fetch('/status').then(r=>r.json()).catch(()=>({ok:false}))
    ]);
    const total = (qres && qres.queue_size!=null)? qres.queue_size : (sres && sres.queue_size!=null? sres.queue_size:0);
    document.getElementById('qm_total').textContent = total;
    const qlist = document.getElementById('qm_list');
    qlist.innerHTML = '';
    if(qres && qres.queue && qres.queue.length){
      for(const f of qres.queue){
        const li = document.createElement('li');
        li.className = 'list-group-item bg-transparent text-light';
        li.textContent = f || '(unknown)';
        qlist.appendChild(li);
      }
    } else {
      const li = document.createElement('li'); li.className='list-group-item bg-transparent text-muted'; li.textContent='(no queued items)'; qlist.appendChild(li);
    }

    // completed: use sres.commands filtered by processed true and sort by processed_at desc
    const comp = document.getElementById('qm_completed');
    comp.innerHTML = '';
    if(sres && sres.commands){
      const done = sres.commands.filter(c=>c.processed).sort((a,b)=> (b.processed_at||'').localeCompare(a.processed_at||''));
      const last = done.slice(0,10);
      for(const c of last){
        const row = document.createElement('div');
        row.className = 'd-flex align-items-start justify-content-between mb-2';
        const left = document.createElement('div'); left.style.flex='1';
        left.innerHTML = `<div class="fw-semibold">${c.filename}</div><div class="text-muted small">${c.processed_at||''}</div>`;
        const actions = document.createElement('div');
        const loadBtn = document.createElement('button'); loadBtn.className='btn btn-sm btn-outline-light me-2 cmd-load-btn'; loadBtn.textContent='Load';
        loadBtn.addEventListener('click', ()=>{ loadCommand(c.filename); queueModal.hide(); });
        const repushBtn = document.createElement('button'); repushBtn.className='btn btn-sm btn-warning text-dark me-2'; repushBtn.textContent='Repush';
        repushBtn.addEventListener('click', async ()=>{
          // fetch file content and re-enqueue
          try{
            const r = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action:'read_file', token: document.getElementById('token').value, path: 'commands/' + c.filename})});
            const jr = await r.json();
            if(jr.ok){
              const en = await fetch('/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action:'enqueue_command', token: document.getElementById('token').value, filename: c.filename, content: jr.content})});
              const je = await en.json();
              out.textContent = JSON.stringify(je, null, 2);
              fetchStatus();
            } else {
              out.textContent = JSON.stringify(jr, null, 2);
            }
          }catch(e){ out.textContent = 'Error: '+e }
        });
        actions.appendChild(loadBtn); actions.appendChild(repushBtn);
        row.appendChild(left); row.appendChild(actions);
        comp.appendChild(row);
      }
      if(last.length===0){ comp.innerHTML='<div class="text-muted">(no completed items)</div>'; }
    } else {
      comp.innerHTML = '<div class="text-muted">(no completed items)</div>';
    }
  }catch(e){ out.textContent = 'Queue modal error: '+e }
}

// Help button -> show info modal
document.getElementById('helpBtn').addEventListener('click', function(){
  const infoEl = document.getElementById('infoModal');
  if(infoEl){ const m = new bootstrap.Modal(infoEl); m.show(); }
});
