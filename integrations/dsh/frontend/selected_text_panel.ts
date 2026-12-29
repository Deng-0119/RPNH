/** Source for the original authenticated RPNH bound-client extension. No new HTTP path. */
export const SELECTED_TEXT_PANEL_SOURCE = String.raw`
      function installSelectedTextPanel() {
        if (window.__RPNH_SELECTED_TEXT_AGENT__ !== true) return ()=>{};
        let selected = [], frozen = null, busy = false, disposed = false;
        let retainedIdentity = '', queryIdentity = '', queryState = '', storageProblem = false;
        const validIdentity = value=>typeof value==='string' && /^[A-Za-z0-9._:-]{1,160}$/.test(value);
        const currentBound = ()=>!disposed && window.__RPNH_BOUND_SESSION__===id;
        const storageKey = 'rpnh.selected-text.request.v1:'+id;
        function storedHint() {
          try { const v=window.sessionStorage.getItem(storageKey); return validIdentity(v)?v:'' }
          catch { storageProblem=true; return '' }
        }
        function retainIdentity(value) {
          retainedIdentity=value; requestInput.value=value;
          try { window.sessionStorage.setItem(storageKey,value); storageProblem=false }
          catch { storageProblem=true }
        }
        function storageNote() {
          return storageProblem?' Browser session storage unavailable; select/copy the current request ID manually. No automatic recovery is guaranteed.':'';
        }
        const launch=document.createElement('button'); launch.type='button';
        launch.textContent='New Agent · selected text files';
        Object.assign(launch.style,{position:'fixed',right:'1rem',bottom:'1rem',zIndex:'900',padding:'0.65rem 1rem',borderRadius:'0.65rem',background:'#0f6c82',color:'white',border:'1px solid #0c5163'});
        const dialog=document.createElement('dialog');
        Object.assign(dialog.style,{maxWidth:'min(92vw,58rem)',width:'42rem',padding:'1.3rem',borderRadius:'0.75rem',background:'Canvas',color:'CanvasText'});
        const title=document.createElement('h2');title.textContent='Independent Agent — selected UTF-8 files';dialog.append(title);
        const hint=document.createElement('p');hint.textContent='Choose only the text files for this new task. The retained original bytes become registered independent inputs. The currently selected RPNH model/effort applies. No raw text is added to the main composer.';dialog.append(hint);
        const identityLabel=document.createElement('label');identityLabel.textContent='Original request ID — copy before reopening, or enter a retained ID';identityLabel.style.display='block';
        const requestInput=document.createElement('input');requestInput.type='text';requestInput.maxLength=160;requestInput.autocomplete='off';requestInput.setAttribute('aria-label','Original selected text request ID');requestInput.style.width='100%';identityLabel.append(requestInput);dialog.append(identityLabel);
        const picker=document.createElement('input');picker.type='file';picker.multiple=true;picker.accept='text/*,.md,.csv,.tsv,.json,.jsonl,.yaml,.yml,.txt,.log,.xml';picker.setAttribute('aria-label','Choose text files');dialog.append(picker);
        const list=document.createElement('ul');list.setAttribute('aria-label','Retained selected text files');dialog.append(list);
        const label=document.createElement('label');label.textContent='Task goal';label.style.display='block';
        const prompt=document.createElement('textarea');prompt.rows=5;prompt.style.width='100%';prompt.setAttribute('aria-label','Independent Agent task goal');label.append(prompt);dialog.append(label);
        const status=document.createElement('pre');status.setAttribute('role','status');Object.assign(status.style,{whiteSpace:'pre-wrap',overflowWrap:'anywhere',padding:'0.65rem',background:'Canvas',border:'1px solid #8c9dab'});dialog.append(status);
        const controls=document.createElement('div');Object.assign(controls.style,{display:'flex',gap:'0.65rem',flexWrap:'wrap'});
        function button(text,action) {
          const b=document.createElement('button');b.type='button';b.textContent=text;b.addEventListener('click',action);controls.append(b);return b;
        }
        const copy=button('Select / copy request ID',()=>{
          requestInput.focus();requestInput.select();
          try{window.navigator?.clipboard?.writeText(requestInput.value)?.catch(()=>{})}catch{}
        });
        const find=button('Find original request (read only)',()=>void observe());
        const submit=button('Submit new Agent',()=>void begin(false));
        const retry=button('Retry exact same request',()=>void dispatch());
        const recover=button('Continue original ID with reselected files',()=>void begin(true));
        const reset=button('New distinct task',()=>{
          if(busy||!currentBound())return;
          if((frozen||retainedIdentity) && !reset.dataset.resolved) {
            status.textContent='The previous submission may have executed. Locate the exact request or retain its ID before discarding this local snapshot. A new ID is intentionally different work.'+storageNote();
            reset.dataset.confirmed='yes';sync();return;
          }
          clearLocal();
        });
        const abandon=button('Discard unresolved local snapshot',()=>{
          if(busy||!currentBound()||reset.dataset.confirmed!=='yes')return;
          clearLocal();
        });
        const close=button('Close',()=>{if(dialog.open)dialog.close()});
        dialog.append(controls);
        function usableRecovery() {
          return !frozen && validIdentity(retainedIdentity) &&
            queryIdentity===retainedIdentity && queryState==='unavailable_or_unknown';
        }
        function sync() {
          const locked=busy||!currentBound();
          const enough=selected.length>0&&!!prompt.value.trim();
          requestInput.readOnly=locked||!!retainedIdentity||frozen!==null;
          picker.disabled=locked||frozen!==null;prompt.disabled=locked||frozen!==null;
          submit.disabled=locked||frozen!==null||!!retainedIdentity||!!requestInput.value.trim()||!enough;
          retry.disabled=locked||frozen===null;
          recover.disabled=locked||!usableRecovery()||!enough;
          find.disabled=locked||!validIdentity(requestInput.value.trim());
          copy.disabled=locked||!validIdentity(requestInput.value.trim());
          reset.disabled=locked;abandon.disabled=locked||reset.dataset.confirmed!=='yes';
          list.replaceChildren();
          for(let i=0;i<selected.length;i++){
            const f=selected[i], li=document.createElement('li');
            const value=document.createElement('span');value.textContent=f.name+' ('+String(f.size)+' original source bytes) ';li.append(value);
            const remove=document.createElement('button');remove.type='button';remove.textContent='Remove '+f.name;remove.disabled=locked||frozen!==null;
            remove.addEventListener('click',()=>{if(!busy&&!frozen&&currentBound()){selected.splice(i,1);sync()}});li.append(remove);list.append(li);
          }
        }
        function clearLocal() {
          selected=[];frozen=null;retainedIdentity='';queryIdentity='';queryState='';
          picker.value='';prompt.value='';requestInput.value='';
          delete reset.dataset.resolved;delete reset.dataset.confirmed;
          try{window.sessionStorage.removeItem(storageKey);storageProblem=false}catch{storageProblem=true}
          status.textContent='No submission in this local panel; choose current files.'+storageNote();sync()
        }
        requestInput.addEventListener('input',()=>{
          if(busy||retainedIdentity||frozen||!currentBound())return;
          queryIdentity='';queryState='';delete reset.dataset.resolved;delete reset.dataset.confirmed;
          if(requestInput.value.trim())status.textContent='Locate the original request before deliberately continuing. This ID is not proof of acceptance.';
          sync();
        });
        picker.addEventListener('change',()=>{
          if(busy||frozen||!currentBound())return;
          for(const file of Array.from(picker.files??[])){
            if(selected.some(x=>x.name===file.name)){status.textContent='Duplicate file label; remove the prior selection before replacing it.';continue}
            selected.push(file)
          }
          picker.value='';sync()
        });
        prompt.addEventListener('input',sync);
        function encode(buffer) {
          const view=new Uint8Array(buffer);let text='';
          for(let off=0;off<view.length;off+=16384)text+=String.fromCharCode(...view.subarray(off,off+16384));
          return btoa(text);
        }
        async function observe() {
          const identity=requestInput.value.trim();
          if(busy||!currentBound()||!validIdentity(identity))return;
          if(retainedIdentity&&retainedIdentity!==identity)return;
          retainIdentity(identity);busy=true;sync();
          status.textContent='Request '+identity+' — locating original registration only; no task submission.'+storageNote();
          let report;
          try {
            const value=await ctx.remote.commands.execute(id,'rpnh-agent-text-receipt '+identity,[]);
            const result=value?.ok?value.value?.result:undefined;
            if(result&&typeof result.text==='string')report=JSON.parse(result.text);
          } catch {}
          finally {
            if(!currentBound())return;
            queryIdentity=identity;
            if(report?.requestId===identity && report.observation==='launch_registered_not_terminal'
                && report.native_reply?.kind==='single_agent' && report.native_reply?.status==='launch_registered_not_terminal'
                && /^task-[0-9a-f]{12}$/.test(report.native_reply?.task_id??'')){
              queryState='registered';reset.dataset.resolved='yes';delete reset.dataset.confirmed;
              status.textContent='Request '+identity+' — original registration found (not terminal). Task '+report.native_reply.task_id+'. Inspect /rpnh-task '+report.native_reply.task_id+' status or result. No files were resent.'+storageNote();
            }else{
              queryState='unavailable_or_unknown';delete reset.dataset.resolved;delete reset.dataset.confirmed;
              status.textContent='Request '+identity+' — no exact current receipt available. This does not prove the original never executed. Observe the original task if known. Continue under the same ID only if genuinely needed and you have explicitly selected the original files, goal and configuration; a new ID is different work.'+storageNote();
            }
            busy=false;sync();
          }
        }
        async function begin(recovering) {
          if(busy||frozen||!currentBound()||!selected.length||!prompt.value.trim())return;
          if(recovering?!usableRecovery():(retainedIdentity||requestInput.value.trim()))return;
          const retained=selected.slice(), goal=prompt.value;
          if(retained.reduce((n,x)=>n+x.size,0)>16*1024*1024){status.textContent='Selection exceeds the existing text input limit.';return}
          busy=true;sync();status.textContent='Preparing only the retained local selection; not submitted.';
          try{
            const selectedFiles=[];
            for(const f of retained) {
              const buffer=await f.arrayBuffer();
              if(buffer.byteLength!==f.size)throw new Error('selected file snapshot differs');
              selectedFiles.push({label:f.name,data:encode(buffer)})
            }
            if(!currentBound())return;
            const requestId=recovering?retainedIdentity:crypto.randomUUID();
            frozen={requestId,prompt:goal,selectedFiles};
            retainIdentity(requestId);
          }catch{
            status.textContent='The retained local selection could not be read exactly. No new request was submitted.'+storageNote();
            busy=false;sync();return;
          }
          busy=false;delete reset.dataset.resolved;delete reset.dataset.confirmed;sync();
          await dispatch()
        }
        async function dispatch() {
          if(busy||!frozen||!currentBound())return;
          const snapshot=frozen;
          busy=true;sync();status.textContent='Request '+snapshot.requestId+' — submitting / observing; not a task result yet.'+storageNote();
          try{
            const value=await ctx.remote.commands.execute(id,'rpnh-agent-text-files '+JSON.stringify(snapshot),[]);
            if(!currentBound())return;
            const result=value?.ok?value.value?.result:undefined;
            if(!result||typeof result.text!=='string')throw new Error('no exact receipt');
            let report;try{report=JSON.parse(result.text)}catch{throw new Error('no exact receipt')}
            if(report.requestId!==snapshot.requestId)throw new Error('different request receipt');
            if(report.observation==='launch_registered_not_terminal'&&typeof report.native_reply?.task_id==='string'){
              queryIdentity=snapshot.requestId;queryState='registered';reset.dataset.resolved='yes';
              status.textContent='Request '+snapshot.requestId+' — registered (not terminal). Task '+report.native_reply.task_id+'. Inspect /rpnh-task '+report.native_reply.task_id+' status or result; registered does not prove materials were read. Refresh '+String(report.refresh??'unknown')+'.'+storageNote();
            }else if(report.observation==='rejected_before_dispatch'){
              queryIdentity='';queryState='';delete reset.dataset.resolved;
              status.textContent='Request '+snapshot.requestId+' — this attempt was rejected before dispatch: '+String(report.code??'unknown')+'. This is not an observation that earlier work under this identity never accepted. If input changes, explicitly start a distinct task.'+storageNote();
            }else{
              delete reset.dataset.resolved;
              status.textContent='Request '+snapshot.requestId+' — native outcome unknown. Find the original request or explicitly retry this same frozen request with the original selected configuration. Do not submit a new ID for the same work.'+storageNote();
            }
          }catch{
            if(currentBound()){delete reset.dataset.resolved;
              status.textContent='Request '+snapshot.requestId+' — outcome unknown; the original may already have executed. Find the original request or retry this same frozen selection with the original selected configuration.'+storageNote();}
          }finally{if(currentBound()){busy=false;sync()}}
        }
        launch.addEventListener('click',()=>{if(currentBound()&&!dialog.open){try{dialog.showModal()}catch{dialog.open=true}}});
        dialog.addEventListener('cancel',e=>{e.preventDefault();dialog.close()});
        document.body.append(launch,dialog);
        if(currentBound()){
          retainedIdentity=storedHint();requestInput.value=retainedIdentity;
          status.textContent=retainedIdentity?'Retained request '+retainedIdentity+' — unverified local hint. Find the original request; no files will be sent by this lookup.': 'No retained request in this tab; choose files for new work or enter a retained ID from the original request.';
          status.textContent+=storageNote();
        }
        sync();
        return()=>{disposed=true;launch.remove();dialog.remove();selected=[];frozen=null}
      }
      const removeSelectedTextPanel=installSelectedTextPanel();
`
