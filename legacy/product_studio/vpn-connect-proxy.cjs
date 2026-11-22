// Dedicated UAP CONNECT adapter. Only DeepSeek:443, through this namespace's tun0.
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const fs = require('node:fs');
const crypto = require('node:crypto');
const secret = fs.readFileSync('/uap-private/proxy-auth.txt', 'utf8').trim();
const expected = Buffer.from('Basic ' + Buffer.from(secret).toString('base64'));
let active = 0;
const server = http.createServer((req, res) => { res.writeHead(405); res.end(); });
server.on('connect', (req, downstream, head) => {
  const supplied = Buffer.from(req.headers['proxy-authorization'] || '');
  if (supplied.length !== expected.length || !crypto.timingSafeEqual(supplied, expected)) {
    downstream.end('HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="UAP"\r\n\r\n'); return;
  }
  if (req.url !== 'api.deepseek.com:443') { downstream.end('HTTP/1.1 403 Forbidden\r\n\r\n'); return; }
  const tunnel = (os.networkInterfaces().tun0 || []).find(x => x.family === 'IPv4');
  if (!tunnel || active >= 4) { downstream.end('HTTP/1.1 503 Tunnel Unavailable\r\n\r\n'); return; }
  active++;
  let released = false;
  const release = () => { if (!released) { active--; released = true; } };
  const upstream = net.createConnection({ host: 'api.deepseek.com', port: 443, family: 4, localAddress: tunnel.address });
  upstream.setTimeout(240000);
  const connectTimer = setTimeout(() => upstream.destroy(new Error('TUNNEL_CONNECT_TIMEOUT')), 12000);
  upstream.once('connect', () => {
    clearTimeout(connectTimer);
    downstream.write('HTTP/1.1 200 Connection Established\r\n\r\n');
    if (head.length) upstream.write(head);
    downstream.pipe(upstream); upstream.pipe(downstream);
  });
  upstream.on('error', () => { clearTimeout(connectTimer); downstream.destroy(); release(); });
  upstream.on('timeout', () => upstream.destroy());
  upstream.on('close', () => { clearTimeout(connectTimer); downstream.destroy(); release(); });
  downstream.on('error', () => { upstream.destroy(); release(); });
  downstream.on('close', () => { upstream.destroy(); release(); });
});
server.headersTimeout = 15000;
server.listen(18888, '0.0.0.0', () => console.log('UAP_VPN_CONNECT_PROXY_READY target=api.deepseek.com:443'));
