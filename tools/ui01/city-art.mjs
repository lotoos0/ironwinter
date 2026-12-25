// Backward-compatible entry for the private sprite exporter.
import {spawnSync} from 'node:child_process';
const result=spawnSync(process.env.PYTHON || 'python',['tools/ui01/city_art.py',...process.argv.slice(2)],{stdio:'inherit'});
if(result.error)throw result.error;
process.exitCode=result.status ?? 1;
