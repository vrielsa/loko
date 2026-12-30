import { createServer } from 'vite';

const host = `${process.env.LOKO_PROJECT_NAME}.loko.test`;
const port = 5173;
const websocket = { protocol: 'wss', host, port, clientPort: 443, path: '' };
const server = await createServer({
    base: '/_loko/vite/',
    server: {
        host: '0.0.0.0',
        port,
        strictPort: true,
        https: false,
        origin: `https://${host}`,
        allowedHosts: [host],
        hmr: websocket,
        ws: websocket,
    },
});

await server.listen();
console.log(`Vite dev server via https://${host}/_loko/vite/`);
