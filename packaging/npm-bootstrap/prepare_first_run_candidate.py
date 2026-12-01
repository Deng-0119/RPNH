"""Assemble an npm package from one actual wheel; never publish."""
import argparse,json,re,shutil,zipfile
from email.parser import Parser
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--convenience-source',type=Path,required=True);p.add_argument('--launcher-source',type=Path,required=True,help='Repository packaging/npm-bootstrap directory');p.add_argument('--wheel',type=Path,required=True);p.add_argument('--npm-version',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--license',type=Path,required=True)
public=p.add_mutually_exclusive_group()
public.add_argument('--public-preview', action='store_true',
                    help='assemble rpnh-bootstrap for the public next tag, without publishing')
public.add_argument('--public-stable', action='store_true',
                    help='assemble rpnh-bootstrap X.Y.Z for the public latest tag, without publishing')
public.add_argument('--public-cli', action='store_true',
                    help='assemble the official rpnh CLI for public latest, without publishing')
a=p.parse_args()
if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?',a.npm_version):p.error('use a concrete npm semantic version')
if a.output.exists() or a.output.is_symlink():p.error('output must be new; do not overwrite another candidate')
if not a.wheel.is_file() or a.wheel.suffix!='.whl':p.error('use an actual built RPNH wheel')
with zipfile.ZipFile(a.wheel) as z:
 metas=[n for n in z.namelist() if n.endswith('.dist-info/METADATA')]
 if len(metas)!=1:raise ValueError('one wheel distribution required')
 m=Parser().parsestr(z.read(metas[0]).decode())
 if m['Name']!='rpnh-harness':raise ValueError('not the RPNH core wheel')
 if 'cpn/rpnh/bootstrap_entry.py' not in z.namelist():raise ValueError('wheel lacks original bootstrap')
 bootstrap=z.read('cpn/rpnh/bootstrap_entry.py')
 if b'def default_root(' not in bootstrap or b'def first_run_setup(' not in bootstrap or b'"--first-run"' not in bootstrap:
  raise ValueError('wheel lacks reviewed first-run behavior; build candidate before staging')
 if not any(n.endswith('.dist-info/WHEEL') for n in z.namelist()):raise ValueError('WHEEL metadata missing')
version=m['Version']; source=a.launcher_source.resolve(strict=True)
if a.public_stable:
 stable=re.fullmatch(r'(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)',version or '')
 if not stable or a.npm_version!=version:
  p.error('stable wheel and npm version must agree exactly as X.Y.Z')
 if a.wheel.name!=f'rpnh_harness-{version}-py3-none-any.whl':
  p.error('stable controller filename must match the exact release wheel')
else:
 expected=re.fullmatch(r'(\d+\.\d+\.\d+)rc([1-9]\d*)',version or '')
 if not expected or a.npm_version!=expected.group(1)+'-rc.'+expected.group(2):
  p.error('wheel and npm version must agree as X.Y.ZrcN and X.Y.Z-rc.N')
 if expected.group(1)=='0.1.0' and int(expected.group(2))<=8:
  p.error('do not reuse a historical version for a first-run candidate')
if not all((source/name).is_file() for name in ('launch.mjs','first-run.mjs')):p.error('launcher-source must contain original launch.mjs and candidate first-run.mjs')
if not (a.convenience_source/'convenience.mjs').is_file() or not a.license.is_file():p.error('convenience source or license missing')
first=(source/'first-run.mjs').read_text(encoding='utf-8')
if first.count('./release-bootstrap.mjs')!=1:raise ValueError('expected one explicit legacy binding in short command')
a.output.mkdir(parents=True);(a.output/'controller').mkdir()
shutil.copyfile(a.wheel,a.output/'controller'/a.wheel.name)
shutil.copyfile(a.convenience_source/'convenience.mjs',a.output/'convenience.mjs');shutil.copyfile(source/'launch.mjs',a.output/'launch.mjs');shutil.copyfile(a.license,a.output/'LICENSE')
(a.output/'first-run.mjs').write_text(first.replace('./release-bootstrap.mjs','./entry.mjs'),encoding='utf-8')
(a.output/'first-run.mjs').chmod(0o755)
package={'name':'rpnh-bootstrap','version':a.npm_version,'private':True,'description':'RPNH bootstrap transport with exact bundled controller','type':'module','license':'MIT','repository':{'type':'git','url':'git+https://github.com/Deng-0119/RPNH.git','directory':'packaging/npm-bootstrap'},'engines':{'node':'>=20'},'bin':{'rpnh-bootstrap':'entry.mjs','rpnh':'first-run.mjs'},'files':['entry.mjs','first-run.mjs','launch.mjs','convenience.mjs','controller/','README.md','LICENSE']}
if a.public_preview or a.public_stable or a.public_cli:
 package.pop('private')
 package['publishConfig']={'access':'public','tag':'latest' if a.public_cli or a.public_stable else 'next'}
if a.public_cli:
 package['name']='rpnh'
 package['description']='RPNH CLI with its exact bundled installation controller'
 package['bin']={'rpnh':'first-run.mjs'}
(a.output/'package.json').write_text(json.dumps(package,indent=2)+'\n')
(a.output/'entry.mjs').write_text('''#!/usr/bin/env node
import {fileURLToPath} from 'node:url';
import {realpathSync} from 'node:fs';
import {launch} from './launch.mjs';
import {convenientArguments} from './convenience.mjs';
const bundled=fileURLToPath(new URL('''+json.dumps('./controller/'+a.wheel.name)+''',import.meta.url));
export function bundledArguments(argv) {
 const split=argv.indexOf('--');
 const controller=split<0?argv:argv.slice(0,split);
 if(controller.includes('--controller-wheel')) throw new Error('This package uses its exact bundled controller; use the original launcher for another wheel');
 return ['--controller-wheel',bundled,...argv];
}
if(process.argv[1] && fileURLToPath(import.meta.url)===realpathSync(process.argv[1])) {
 try {process.exitCode=await launch(bundledArguments(convenientArguments(process.argv.slice(2))));}
 catch(e){console.error('rpnh bootstrap: '+e.message);process.exitCode=2;}
}
''')
(a.output/'entry.mjs').chmod(0o755)
(a.output/'README.md').write_text(f"""# Unpublished RPNH Linux first-run candidate

Embedded core: `{a.wheel.name}` ({version}). Node20+, uv, and a persistent Python3.11+ must be installed. No Python/uv download or npm install hook is added.

After an actual matching public release and npm publication exist, run `rpnh-bootstrap` to use the bundled core's exact release, observed Linux platform, discovered persistent Python, and XDG user data root. Explicit original arguments remain supported. The original installer confirms the selected installation and owns prepare/probe/current; no second state mechanism is added.

The shorter command is explicit: use `npm exec --package=/absolute/path/this-candidate.tgz -- rpnh`. A bare npm exec/npx by the package name selects the legacy bin.\n\nThis candidate is private and is NOT publicly installable yet. Local tarball installation/help tests do not certify full installation. Existing roots are not overwritten, optional extras/frontend recipes retain explicit requirements, unknown emulation is not native qualification. No PATH edits or automatic global application-command registration occur.
""")
if a.public_preview or a.public_stable:
 title='RPNH Linux bootstrap' if a.public_stable else 'RPNH Linux bootstrap (release candidate)'
 requirements=('For the release’s documented platform and Python scope, with Node.js 20+, uv, and persistent CPython with venv installed, launch from a terminal:'
               if a.public_stable else 'For Linux x86_64 in the documented candidate scope, with Node.js 20+, uv, and persistent CPython 3.12.13 installed, launch from a terminal:')
 (a.output/'README.md').write_text(f"""# {title}

{requirements}

```sh
npm exec --package=rpnh-bootstrap@{a.npm_version} -- rpnh
```

This public command requires both the published npm version and the matching GitHub Release assets. It uses the short CLI entry point, asks before installation, and opens the existing setup after successful activation. The setup does not log in or make model requests on its own. An existing managed installation is not overwritten. The legacy entry point `rpnh-bootstrap` installs without opening setup.

See the [RPNH repository](https://github.com/Deng-0119/RPNH) for support scope, installation, and application examples.
""",encoding='utf-8')
if a.public_cli:
 (a.output/'README.md').write_text(f"""# RPNH CLI

Install locally and run from a terminal.

```sh
npm install rpnh
npm exec -- rpnh
```

Or install the command globally.

```sh
npm install -g rpnh
rpnh
```

Requires Node.js 20+, uv, and persistent CPython 3.12.13. Verified on WSL2 Linux x86_64 with the Basic installation.

On first use, run `rpnh` without arguments in an interactive terminal. RPNH asks for installation confirmation, then opens setup after successful installation. Setup guides you through account and model configuration.

Later invocations pass application arguments to your managed installation. Application data lives under `$XDG_DATA_HOME/rpnh`, or `~/.local/share/rpnh` by default. Use `rpnh --help` for launcher help.

See the [RPNH repository](https://github.com/Deng-0119/RPNH) for installation, updates and application examples.
""",encoding='utf-8')
print(json.dumps({'output':str(a.output),'core_version':version,'npm_version':a.npm_version,'published':False,'private':not (a.public_preview or a.public_stable or a.public_cli)}))
