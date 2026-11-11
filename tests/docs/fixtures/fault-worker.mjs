import {parentPort, workerData} from 'node:worker_threads';
parentPort.postMessage({type: 'ready'});
parentPort.on('message', () => {
  process.stdout.write('SECRET_WORKER_STDOUT_CANARY');
  process.stderr.write('SECRET_WORKER_STDERR_CANARY');
  if (workerData.scenario === 'crash') process.exit(2);
  // Deliberately block this worker's event loop. The main thread must still
  // serve static/health requests and enforce its processing deadline.
  while (true) { /* fault injection is confined to the test worker */ }
});
