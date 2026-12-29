/** Prepare native Loader entries for the official browser plugins, without booting a session. */
import { access, copyFile, mkdir, readFile, writeFile } from 'node:fs/promises'
import { constants } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { projectionStyle } from './projection_frames.ts'
import { SELECTED_TEXT_PANEL_SOURCE } from './selected_text_panel.ts'

export const FRONTEND_DIR = dirname(fileURLToPath(import.meta.url))
export const DESCRIPTOR_PACKAGES = ['dsh-api-session-controller', 'dsh-api-workspace-controller',
  'dsh-api-settings-controller', 'dsh-commands', 'dsh-subagent', 'dsh-api-remote-access']
export const REQUIRED_CLIENTS = ['dsh-client-ui-commands', 'dsh-client-ui-model-selection']
export const COMPATIBILITY = JSON.parse(await readFile(resolve(FRONTEND_DIR, 'web-packages.json'), 'utf8'))
export async function officialPackages() {
  const { packages } = JSON.parse(await readFile(resolve(FRONTEND_DIR, 'web-packages.json'), 'utf8'))
  return await Promise.all((packages as string[]).map(async name => {
    const directory = resolve(FRONTEND_DIR, 'node_modules', name)
    return { name, directory, metadata: JSON.parse(await readFile(resolve(directory, 'package.json'), 'utf8')) }
  }))
}
export async function checkOfficialAssets(): Promise<void> {
  if (projectionStyle(COMPATIBILITY.version) === undefined) throw new Error('Unsupported official DSH frontend version')
  const packages = await officialPackages()
  const names = new Set(packages.map(pkg => pkg.name))
  for (const pkg of packages) {
    for (const dependency of pkg.metadata.dsh?.client?.inject ?? []) {
      if (!names.has(dependency)) throw new Error(`Missing official client dependency: ${pkg.name} requires ${dependency}`)
    }
  }
  for (const name of [...REQUIRED_CLIENTS, ...DESCRIPTOR_PACKAGES]) {
    if (!packages.some(pkg => pkg.name === '@deepseek-ai/' + name)) throw new Error(`Missing official frontend package: @deepseek-ai/${name}`)
  }
  const expectedEntries: Array<{ id: string; name: string }> = []
  for (const pkg of packages) {
    if (pkg.metadata.name !== pkg.name || pkg.metadata.version !== COMPATIBILITY.version) throw new Error(`Unexpected official package/version: ${pkg.name}`)
    if (pkg.metadata.dsh?.client) {
      const entry = pkg.metadata.exports['./client']
      await access(resolve(pkg.directory, typeof entry === 'string' ? entry : entry.browser ?? entry.default), constants.R_OK)
      const host = resolve(pkg.directory, 'rpnh-host.ts')
      await access(host, constants.R_OK)
      expectedEntries.push({ id: `client-${expectedEntries.length}`, name: host })
    }
    if (DESCRIPTOR_PACKAGES.some(name => pkg.name === '@deepseek-ai/' + name)) {
      const entry = pkg.metadata.exports['./typert']
      await access(resolve(pkg.directory, typeof entry === 'string' ? entry : entry.default), constants.R_OK)
      await access(resolve(FRONTEND_DIR, 'generated', pkg.name.split('/')[1] + '.ts'), constants.R_OK)
    }
  }
  const bridge = resolve(FRONTEND_DIR, 'generated/bound-client')
  for (const file of ['host.ts', 'client.js', 'package.json']) {
    await access(resolve(bridge, file), constants.R_OK)
  }
  expectedEntries.push({ id: 'bound-session', name: resolve(bridge, 'host.ts') })
  const entries: unknown = JSON.parse(await readFile(resolve(FRONTEND_DIR, 'official.json'), 'utf8'))
  if (!Array.isArray(entries) || entries.length !== expectedEntries.length || entries.some((entry, index) =>
    !entry || typeof entry !== 'object' || Object.keys(entry).length !== 2 ||
    entry.id !== expectedEntries[index].id || entry.name !== expectedEntries[index].name)) {
    throw new Error('Prepared DSH host entries do not match this source; run rpnh frontend setup dsh --install')
  }
  await access(resolve(FRONTEND_DIR, 'node_modules/@deepseek-ai/dsh-web-frontend/dist/index.html'), constants.R_OK)
  await access(resolve(FRONTEND_DIR, 'tsconfig.json'), constants.R_OK)
}
export async function prepareOfficialHost(): Promise<void> {
  const packages = await officialPackages()
  const entries: Array<{ id: string; name: string }> = []
  await mkdir(resolve(FRONTEND_DIR, 'generated'), { recursive: true })
  for (const pkg of packages) {
    if (pkg.metadata.dsh?.client) {
      const path = resolve(pkg.directory, 'rpnh-host.ts')
      await writeFile(path, 'export function apply() {}\n')
      entries.push({ id: `client-${entries.length}`, name: path })
    }
    if (DESCRIPTOR_PACKAGES.some(name => pkg.name === '@deepseek-ai/' + name)) {
      const exp = pkg.metadata.exports['./typert']
      // TSX source resolution deliberately excludes node_modules. This exact
      // generated descriptor copy shares the prepared upstream's source runtime.
      await copyFile(resolve(pkg.directory, typeof exp === 'string' ? exp : exp.default),
        resolve(FRONTEND_DIR, 'generated', pkg.name.split('/')[1] + '.ts'))
    }
  }
  const bridge = resolve(FRONTEND_DIR, 'generated/bound-client')
  await mkdir(bridge, { recursive: true })
  await writeFile(resolve(bridge, 'package.json'), JSON.stringify({ name: '@rpnh/dsh-bound-session', version: '1.0.0',
    type: 'module', exports: { '.': './host.ts', './client': './client.js', './package.json': './package.json' },
    dsh: { client: { platform: 'web', inject: ['@deepseek-ai/dsh-client-ui-workspace', '@deepseek-ai/dsh-client-ui-commands'] } } }))
  await writeFile(resolve(bridge, 'host.ts'), 'export function apply() {}\n')
  await writeFile(resolve(bridge, 'client.js'), `window.__ModuleLoader__.load({id:'@rpnh/dsh-bound-session',factory(){return {
    inject:['uiWorkspace','sessions','workspaces','remote','remote.commands','conversation','commandUi'],apply(ctx){ctx.effect(()=>{
      let opened=false;const id=window.__RPNH_BOUND_SESSION__;
${SELECTED_TEXT_PANEL_SOURCE}
      let privateReceipt;
      const removeReceipt=()=>{if(privateReceipt){privateReceipt.remove();privateReceipt=undefined}};
      // The official command UI emits this event only in the requesting
      // browser after its direct Remote result; never use session journal.
      const selectedReceipt=ctx.on('command/executed',(sessionId,name,result)=>{
        if(sessionId!==id||typeof result?.text!=='string')return;
        let value;if(name==='rpnh-task'){try{value=JSON.parse(result.text)}catch{}}
        if(name!=='rpnh-task'||value?.format!=='rpnh/selected-message-direct-result/v1'){
          if(window.__RPNH_SELECTED_TEXT_AGENT__!==true||(name!=='rpnh-tasks'&&name!=='rpnh-task'))return;
          removeReceipt();
          const dialog=document.createElement('dialog');privateReceipt=dialog;
          Object.assign(dialog.style,{maxWidth:'min(90vw, 56rem)',padding:'1.25rem',borderRadius:'0.75rem',color:'CanvasText',background:'Canvas'});
          const title=document.createElement('h3');title.textContent='Current /'+name+' command receipt';dialog.append(title);
          const label=document.createElement('p');label.textContent=String(result.kind??'UNKNOWN')+' — a command response is not necessarily a completed task.';dialog.append(label);
          const body=document.createElement('pre');body.textContent=result.text;
          Object.assign(body.style,{whiteSpace:'pre-wrap',overflowWrap:'anywhere'});dialog.append(body);
          const close=document.createElement('button');close.type='button';close.textContent='Close';close.addEventListener('click',removeReceipt);dialog.append(close);
          dialog.addEventListener('cancel',event=>{event.preventDefault();removeReceipt()});document.body.append(dialog);
          try{dialog.showModal()}catch{dialog.open=true}
          return
        }
        removeReceipt();
        const dialog=document.createElement('dialog');privateReceipt=dialog;
        Object.assign(dialog.style,{maxWidth:'min(90vw, 56rem)',padding:'1.25rem',borderRadius:'0.75rem',color:'CanvasText',background:'Canvas'});
        const title=document.createElement('h3');title.textContent='Private selected-message receipt';dialog.append(title);
        const label=document.createElement('p');label.textContent=String(value.status??'UNKNOWN')+' — an observed command receipt is not proof of delivery.';dialog.append(label);
        const addText=(caption,text)=>{
          if(typeof text!=='string')return;
          const heading=document.createElement('label');heading.textContent=caption;heading.style.display='block';dialog.append(heading);
          const area=document.createElement('textarea');area.readOnly=true;area.value=text;area.rows=5;area.setAttribute('aria-label',caption);
          Object.assign(area.style,{width:'min(80vw, 50rem)',display:'block',fontFamily:'monospace'});heading.append(area);
          const copy=document.createElement('button');copy.type='button';copy.textContent='Select / copy';
          copy.addEventListener('click',()=>{area.focus();area.select();try{navigator.clipboard?.writeText(area.value)?.catch(()=>{})}catch{}});dialog.append(copy);
        };
        addText('Prepared reference — copy and retain it before closing',value.messageReferenceText);
        addText('Exact native reply',value.nativeReplyText);
        addText('Observation',JSON.stringify({observation:value.observation,code:value.code,refresh:value.refresh,presentation:value.presentation},null,2));
        const close=document.createElement('button');close.type='button';close.textContent='Close';
        close.addEventListener('click',removeReceipt);dialog.append(close);
        dialog.addEventListener('cancel',event=>{event.preventDefault();removeReceipt()});
        document.body.append(dialog);
        try{dialog.showModal()}catch{dialog.open=true}
      });
      const notice=ctx.remote.$on('api-session/error',(sessionId,message)=>{
        if(sessionId!==id)return;const scope=ctx.sessions.scope(id);
        if(scope)ctx.conversation.input.for(scope).notify('info',message);
      });
      const open=()=>{if(opened||ctx.sessions.list.getSnapshot().phase!=='ready'||ctx.workspaces.list.getSnapshot().phase!=='ready'||!ctx.sessions.list.getSnapshot().byId[id])return;
        opened=true;ctx.uiWorkspace.openSession(id)};
      const sessions=ctx.sessions.list.subscribe(open),workspaces=ctx.workspaces.list.subscribe(open);open();
      return()=>{sessions();workspaces();notice();selectedReceipt();removeReceipt();removeSelectedTextPanel()}
    })}
  }}});\n`)
  entries.push({ id: 'bound-session', name: resolve(bridge, 'host.ts') })
  await writeFile(resolve(FRONTEND_DIR, 'official.json'), JSON.stringify(entries, null, 2))
  await writeFile(resolve(FRONTEND_DIR, 'tsconfig.json'), JSON.stringify({ extends: '../tsconfig.base.json' }))
  await checkOfficialAssets()
}
if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  void prepareOfficialHost().catch(error => { console.error(String(error)); process.exitCode = 1 })
}
