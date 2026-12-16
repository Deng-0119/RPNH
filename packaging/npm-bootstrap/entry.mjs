#!/usr/bin/env node
import {fileURLToPath} from 'node:url';
import {realpathSync} from 'node:fs';
import {launch} from './launch.mjs';
import {convenientArguments} from './convenience.mjs';
const bundled=fileURLToPath(new URL("./controller/rpnh_harness-0.3.0-py3-none-any.whl",import.meta.url));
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
